import json
from collections.abc import AsyncGenerator
from typing import Any
from uuid import UUID

import redis.asyncio as redis

from app.core.config import Settings, get_settings


class RedisQueue:
    """Redis-backed queue plus Pub/Sub task event transport."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.redis = redis.from_url(
            self.settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )

    async def close(self) -> None:
        await self.redis.aclose()

    async def enqueue_task(self, task_id: UUID) -> None:
        payload = {"task_id": str(task_id)}
        await self.redis.lpush(self.settings.redis_queue_name, json.dumps(payload))

    async def dequeue_task(self, timeout: int = 5) -> dict[str, Any] | None:
        item = await self.redis.brpop(self.settings.redis_queue_name, timeout=timeout)
        if item is None:
            return None
        _, payload = item
        return json.loads(payload)

    async def publish_event(self, task_id: UUID | str, event: dict[str, Any]) -> None:
        channel = self._channel(task_id)
        await self.redis.publish(channel, json.dumps(event, ensure_ascii=False))

    async def subscribe_events(self, task_id: UUID | str) -> AsyncGenerator[dict[str, Any], None]:
        channel = self._channel(task_id)
        pubsub = self.redis.pubsub()
        await pubsub.subscribe(channel)
        try:
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                yield json.loads(message["data"])
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()

    def _channel(self, task_id: UUID | str) -> str:
        return f"paper:task:{task_id}:events"
