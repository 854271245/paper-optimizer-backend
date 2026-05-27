import json
from collections.abc import AsyncGenerator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.database import AsyncSessionLocal, get_session
from app.models.paper_task import PaperTask, TaskStatus
from app.schemas.paper import (
    PaperTaskCreate,
    PaperTaskQueued,
    PaperTaskRead,
    PaperTaskResult,
    RiskAnalyzeRequest,
    RiskAnalyzeResponse,
    RiskReport,
)
from app.services.redis_queue import RedisQueue
from app.services.risk_analyzer import RiskAnalyzer


router = APIRouter(prefix="/papers", tags=["papers"])


@router.post(
    "/tasks",
    response_model=PaperTaskQueued,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_task(
    payload: PaperTaskCreate,
    session: AsyncSession = Depends(get_session),
) -> PaperTaskQueued:
    """Create a paper optimization task and enqueue it for async processing."""

    task = PaperTask(
        title=payload.title,
        language=payload.language,
        mode=payload.mode,
        original_content=payload.content,
        status=TaskStatus.queued,
        progress=0,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

    queue = RedisQueue()
    try:
        await queue.enqueue_task(task.id)
    finally:
        await queue.close()

    return PaperTaskQueued(task_id=task.id, status=task.status)


@router.get("/tasks/{task_id}", response_model=PaperTaskRead)
async def get_task(
    task_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> PaperTask:
    """Return the current database snapshot for a task."""

    task = await _get_task_or_404(session, task_id)
    return task


@router.get("/tasks/{task_id}/result", response_model=PaperTaskResult)
async def get_task_result(
    task_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> PaperTaskResult:
    """Return a compact result object for frontends."""

    task = await _get_task_or_404(session, task_id)
    return _to_result(task)


@router.get("/tasks/{task_id}/stream")
async def stream_task(
    task_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> EventSourceResponse:
    """Stream task progress and generated tokens with Server-Sent Events."""

    await _get_task_or_404(session, task_id)
    return EventSourceResponse(_task_event_generator(task_id), ping=15)


@router.post("/risk", response_model=RiskAnalyzeResponse)
async def analyze_risk(payload: RiskAnalyzeRequest) -> RiskAnalyzeResponse:
    """Analyze writing-quality risks without calling external detectors."""

    report = RiskAnalyzer().analyze(
        original=payload.content,
        mode=payload.mode,
        language=payload.language,
    )
    return RiskAnalyzeResponse(**report.model_dump())


async def _task_event_generator(task_id: UUID) -> AsyncGenerator[dict[str, str], None]:
    async with AsyncSessionLocal() as session:
        task = await _get_task_or_404(session, task_id)
        snapshot = _to_result(task).model_dump(mode="json")
        yield {
            "event": "snapshot",
            "data": json.dumps(snapshot, ensure_ascii=False),
        }
        if task.status in {TaskStatus.completed, TaskStatus.failed}:
            return

    queue = RedisQueue()
    try:
        async for event in queue.subscribe_events(task_id):
            yield {
                "event": event.get("type", "message"),
                "data": json.dumps(event, ensure_ascii=False),
            }
            if event.get("type") in {"completed", "error"}:
                return
    finally:
        await queue.close()


async def _get_task_or_404(session: AsyncSession, task_id: UUID) -> PaperTask:
    result = await session.execute(select(PaperTask).where(PaperTask.id == task_id))
    task = result.scalar_one_or_none()
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found.",
        )
    return task


def _to_result(task: PaperTask) -> PaperTaskResult:
    risk_data = task.risk_report or {}
    risk = RiskReport(**risk_data) if risk_data else RiskReport()
    return PaperTaskResult(
        task_id=task.id,
        status=task.status,
        progress=task.progress,
        original=task.original_content,
        optimized=task.optimized_content,
        risk=risk,
    )
