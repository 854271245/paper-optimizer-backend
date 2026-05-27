from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="Paper Optimizer Backend", alias="APP_NAME")
    env: str = Field(default="development", alias="ENV")
    api_prefix: str = Field(default="/api", alias="API_PREFIX")

    database_url: str = Field(
        default="postgresql+asyncpg://paper:paper@localhost:5432/paper_optimizer",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4.1-mini", alias="OPENAI_MODEL")
    openai_temperature: float = Field(default=0.35, alias="OPENAI_TEMPERATURE")

    max_chars_per_chunk: int = Field(default=1800, alias="MAX_CHARS_PER_CHUNK")
    chunk_overlap_chars: int = Field(default=120, alias="CHUNK_OVERLAP_CHARS")
    redis_queue_name: str = Field(default="paper:tasks", alias="REDIS_QUEUE_NAME")
    sse_event_ttl_seconds: int = Field(default=3600, alias="SSE_EVENT_TTL_SECONDS")

    @property
    def is_development(self) -> bool:
        return self.env.lower() in {"dev", "development", "local"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
