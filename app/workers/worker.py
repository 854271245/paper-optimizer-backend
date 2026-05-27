import asyncio
import logging
from uuid import UUID

from app.core.database import AsyncSessionLocal, init_db
from app.services.redis_queue import RedisQueue
from app.services.task_processor import TaskProcessor


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("paper-worker")


async def run_worker() -> None:
    """Continuously consume Redis queue jobs."""

    await init_db()
    queue = RedisQueue()
    logger.info("Worker started.")

    try:
        while True:
            payload = await queue.dequeue_task(timeout=5)
            if payload is None:
                continue

            raw_task_id = payload.get("task_id")
            if not raw_task_id:
                logger.warning("Skipping malformed queue payload: %s", payload)
                continue

            try:
                task_id = UUID(raw_task_id)
            except ValueError:
                logger.warning("Skipping invalid task id: %s", raw_task_id)
                continue

            logger.info("Processing task %s", task_id)
            async with AsyncSessionLocal() as session:
                processor = TaskProcessor(session=session, redis_queue=queue)
                await processor.process(task_id)
    finally:
        await queue.close()


def main() -> None:
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Worker stopped.")


if __name__ == "__main__":
    main()
