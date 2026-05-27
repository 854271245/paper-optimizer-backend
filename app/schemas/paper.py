from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.paper_task import OptimizationMode, TaskStatus


RiskLevel = Literal["low", "medium", "high"]
LanguageCode = Literal["auto", "zh", "en"]


class RiskReport(BaseModel):
    """Human-readable risk hints. This is not a detector bypass score."""

    ai_style_risk: RiskLevel = "medium"
    repetition_risk: RiskLevel = "medium"
    reasons: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class PaperTaskCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    content: str = Field(min_length=1)
    mode: OptimizationMode
    language: LanguageCode = "auto"
    stream: bool = False


class PaperTaskQueued(BaseModel):
    task_id: UUID
    status: TaskStatus


class PaperTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str | None
    language: str
    mode: OptimizationMode
    status: TaskStatus
    original_content: str
    optimized_content: str
    risk_report: dict
    progress: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class PaperTaskResult(BaseModel):
    task_id: UUID
    status: TaskStatus
    progress: int
    original: str
    optimized: str
    risk: RiskReport


class RiskAnalyzeRequest(BaseModel):
    content: str = Field(min_length=1)
    mode: OptimizationMode = OptimizationMode.academic_polish
    language: LanguageCode = "auto"


class RiskAnalyzeResponse(RiskReport):
    pass
