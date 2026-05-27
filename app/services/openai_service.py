from collections.abc import AsyncGenerator

from openai import AsyncOpenAI

from app.core.config import Settings, get_settings


class OpenAIService:
    """Thin async wrapper around the OpenAI Chat Completions API."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.openai_api_key:
            self.client: AsyncOpenAI | None = None
        else:
            self.client = AsyncOpenAI(api_key=self.settings.openai_api_key)

    async def stream_chat(self, messages: list[dict[str, str]]) -> AsyncGenerator[str, None]:
        if self.client is None:
            raise RuntimeError("OPENAI_API_KEY is not configured.")

        stream = await self.client.chat.completions.create(
            model=self.settings.openai_model,
            messages=messages,
            temperature=self.settings.openai_temperature,
            stream=True,
        )

        async for event in stream:
            delta = event.choices[0].delta.content
            if delta:
                yield delta

    async def complete_chat(self, messages: list[dict[str, str]]) -> str:
        parts: list[str] = []
        async for token in self.stream_chat(messages):
            parts.append(token)
        return "".join(parts)
