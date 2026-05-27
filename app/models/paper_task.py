import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, Integer, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class OptimizationMode(str, enum.Enum):
    """Supported writing optimization modes."""

    academic_polish = "academic_polish"
    conservative_rewrite = "conservative_rewrite"
    deep_rewrite = "deep_rewrite"


class TaskStatus(str, enum.Enum):
    """Lifecycle states for a paper optimization task."""

    queued = "queued"
    processing = "processing"
    streaming = "streaming"
    completed = "completed"
    failed = "failed"


class PaperTask(Base):
    """A submitted paper optimization job."""

    __tablename__ = "paper_tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    mode: Mapped[OptimizationMode] = mapped_column(
        Enum(OptimizationMode, native_enum=False),
        nullable=False,
    )
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, native_enum=False),
        default=TaskStatus.queued,
        nullable=False,
        index=True,
    )
    original_content: Mapped[str] = mapped_column(Text, nullable=False)
    optimized_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    risk_report: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
