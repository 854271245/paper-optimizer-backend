from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.paper_task import PaperTask, TaskStatus
from app.services.chunker import TextChunker
from app.services.openai_service import OpenAIService
from app.services.prompt_engine import PromptBuilder
from app.services.redis_queue import RedisQueue
from app.services.risk_analyzer import RiskAnalyzer


class TaskProcessor:
    """Consumes one queued task and streams model output into Redis events."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        redis_queue: RedisQueue,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.redis_queue = redis_queue
        self.settings = settings or get_settings()
        self.chunker = TextChunker(
            max_chars=self.settings.max_chars_per_chunk,
            overlap_chars=self.settings.chunk_overlap_chars,
        )
        self.prompt_builder = PromptBuilder()
        self.openai_service = OpenAIService(self.settings)
        self.risk_analyzer = RiskAnalyzer()

    async def process(self, task_id: UUID) -> None:
        task = await self._get_task(task_id)
        if task is None:
            await self.redis_queue.publish_event(
                task_id,
                {"type": "error", "message": "Task not found."},
            )
            return

        try:
            await self._mark_started(task)
            chunks = self.chunker.split(task.original_content)
            optimized_chunks: list[str] = []
            memory = self.prompt_builder.create_memory(task.language, task.original_content)

            for chunk in chunks:
                await self._publish_progress(
                    task,
                    progress=self._progress(chunk.index, len(chunks), completed=False),
                    status=TaskStatus.streaming,
                    message=f"Processing chunk {chunk.index + 1}/{len(chunks)}",
                )

                messages = self.prompt_builder.build_rewrite_messages(
                    mode=task.mode,
                    title=task.title,
                    language=task.language,
                    chunk=chunk.content,
                    chunk_index=chunk.index,
                    total_chunks=len(chunks),
                    previous_tail=chunk.previous_tail,
                    summary_memory=memory.render(),
                )

                chunk_parts: list[str] = []
                async for token in self.openai_service.stream_chat(messages):
                    chunk_parts.append(token)
                    await self.redis_queue.publish_event(
                        task.id,
                        {
                            "type": "token",
                            "chunk_index": chunk.index,
                            "content": token,
                        },
                    )

                optimized_chunk = "".join(chunk_parts).strip()
                optimized_chunks.append(optimized_chunk)
                memory.add(original_chunk=chunk.content, optimized_chunk=optimized_chunk)
                task.optimized_content = "\n\n".join(optimized_chunks)
                task.progress = self._progress(chunk.index, len(chunks), completed=True)
                await self.session.commit()

                await self.redis_queue.publish_event(
                    task.id,
                    {
                        "type": "chunk_done",
                        "chunk_index": chunk.index,
                        "content": optimized_chunk,
                        "progress": task.progress,
                    },
                )

            risk = self.risk_analyzer.analyze(
                original=task.original_content,
                optimized=task.optimized_content,
                mode=task.mode,
                language=task.language,
            )
            task.risk_report = risk.model_dump()
            task.status = TaskStatus.completed
            task.progress = 100
            task.completed_at = datetime.now(UTC)
            await self.session.commit()
            await self.session.refresh(task)

            await self.redis_queue.publish_event(
                task.id,
                {
                    "type": "completed",
                    "task_id": str(task.id),
                    "progress": task.progress,
                    "optimized": task.optimized_content,
                    "risk": task.risk_report,
                },
            )
        except Exception as exc:
            await self.session.rollback()
            task.status = TaskStatus.failed
            task.error_message = str(exc)
            await self.session.commit()
            await self.redis_queue.publish_event(
                task.id,
                {
                    "type": "error",
                    "task_id": str(task.id),
                    "message": str(exc),
                },
            )

    async def _get_task(self, task_id: UUID) -> PaperTask | None:
        result = await self.session.execute(select(PaperTask).where(PaperTask.id == task_id))
        return result.scalar_one_or_none()

    async def _mark_started(self, task: PaperTask) -> None:
        task.status = TaskStatus.processing
        task.progress = 1
        await self.session.commit()
        await self.redis_queue.publish_event(
            task.id,
            {
                "type": "status",
                "task_id": str(task.id),
                "status": task.status.value,
                "progress": task.progress,
            },
        )

    async def _publish_progress(
        self,
        task: PaperTask,
        *,
        progress: int,
        status: TaskStatus,
        message: str,
    ) -> None:
        task.status = status
        task.progress = progress
        await self.session.commit()
        await self.redis_queue.publish_event(
            task.id,
            {
                "type": "progress",
                "task_id": str(task.id),
                "status": status.value,
                "progress": progress,
                "message": message,
            },
        )

    def _progress(self, chunk_index: int, total_chunks: int, *, completed: bool) -> int:
        if total_chunks <= 0:
            return 100
        base = (chunk_index + (1 if completed else 0)) / total_chunks
        return min(99, max(1, int(base * 95)))
