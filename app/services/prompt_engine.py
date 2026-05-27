from dataclasses import dataclass, field
import re
from typing import Literal

from app.models.paper_task import OptimizationMode


LanguageCode = Literal["auto", "zh", "en"]
ResolvedLanguage = Literal["zh", "en"]


@dataclass(frozen=True)
class FewShotExample:
    """A compact example used by a prompt template."""

    original: str
    optimized: str


@dataclass(frozen=True)
class PromptTemplate:
    """Mode-specific prompt configuration.

    New modes can be added by registering another template with a unique
    `(mode, language)` pair. Runtime code does not need mode-specific branches.
    """

    mode: OptimizationMode
    language: ResolvedLanguage
    name: str
    system_prompt: str
    rewrite_strategy: str
    risk_analyze_strategy: str
    few_shots: list[FewShotExample] = field(default_factory=list)

    def build_rewrite_messages(
        self,
        *,
        chunk: str,
        chunk_index: int,
        total_chunks: int,
        title: str | None = None,
        previous_tail: str | None = None,
        summary_memory: str | None = None,
        max_examples: int = 1,
    ) -> list[dict[str, str]]:
        """Build concise rewrite messages for one chunk."""

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": self.rewrite_strategy},
        ]

        for example in self.few_shots[:max_examples]:
            messages.append({"role": "user", "content": self._label("example_original", example.original)})
            messages.append({"role": "assistant", "content": example.optimized})

        messages.append(
            {
                "role": "user",
                "content": self._build_chunk_instruction(
                    chunk=chunk,
                    chunk_index=chunk_index,
                    total_chunks=total_chunks,
                    title=title,
                    previous_tail=previous_tail,
                    summary_memory=summary_memory,
                ),
            }
        )
        return messages

    def build_risk_messages(
        self,
        *,
        original: str,
        optimized: str | None = None,
        title: str | None = None,
    ) -> list[dict[str, str]]:
        """Build messages for optional LLM-based risk review."""

        if self.language == "zh":
            output_rule = (
                "请输出 JSON，字段为 ai_style_risk、repetition_risk、reasons、suggestions。"
                "风险等级只能是 low、medium、high。"
            )
            body = f"论文题目：{title or '未提供'}\n原文：\n{original}"
            if optimized:
                body += f"\n\n优化后文本：\n{optimized}"
        else:
            output_rule = (
                "Return JSON with ai_style_risk, repetition_risk, reasons, and suggestions. "
                "Risk levels must be low, medium, or high."
            )
            body = f"Title: {title or 'Not provided'}\nOriginal text:\n{original}"
            if optimized:
                body += f"\n\nRevised text:\n{optimized}"

        return [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": f"{self.risk_analyze_strategy}\n{output_rule}"},
            {"role": "user", "content": body},
        ]

    def _build_chunk_instruction(
        self,
        *,
        chunk: str,
        chunk_index: int,
        total_chunks: int,
        title: str | None,
        previous_tail: str | None,
        summary_memory: str | None,
    ) -> str:
        if self.language == "zh":
            parts = [
                f"当前模式：{self.name}",
                f"当前分段：{chunk_index + 1}/{total_chunks}",
            ]
            if title:
                parts.append(f"论文题目：{title}")
            if summary_memory:
                parts.append(f"前文摘要记忆，仅用于上下文衔接，不要重复输出：\n{summary_memory}")
            if previous_tail:
                parts.append(f"上一分段末尾，仅用于衔接，不要重复输出：\n{previous_tail}")
            parts.append(f"请只输出当前分段优化后的正文：\n{chunk}")
            return "\n\n".join(parts)

        parts = [
            f"Mode: {self.name}",
            f"Current chunk: {chunk_index + 1}/{total_chunks}",
        ]
        if title:
            parts.append(f"Paper title: {title}")
        if summary_memory:
            parts.append(f"Context summary memory, for continuity only. Do not repeat it:\n{summary_memory}")
        if previous_tail:
            parts.append(f"Previous chunk ending, for continuity only. Do not repeat it:\n{previous_tail}")
        parts.append(f"Output only the revised text for the current chunk:\n{chunk}")
        return "\n\n".join(parts)

    def _label(self, key: str, value: str) -> str:
        labels = {
            "zh": {"example_original": "示例原文"},
            "en": {"example_original": "Example original"},
        }
        return f"{labels[self.language][key]}:\n{value}"


@dataclass
class ChunkSummaryMemory:
    """Small local memory object carried across chunks."""

    language: ResolvedLanguage
    max_chars: int = 700
    summaries: list[str] = field(default_factory=list)

    def add(self, *, original_chunk: str, optimized_chunk: str) -> None:
        summary = self._summarize(original_chunk=original_chunk, optimized_chunk=optimized_chunk)
        if summary:
            self.summaries.append(summary)
        self._compact()

    def render(self) -> str:
        return "\n".join(self.summaries)[-self.max_chars :]

    def _summarize(self, *, original_chunk: str, optimized_chunk: str) -> str:
        source = optimized_chunk or original_chunk
        source = re.sub(r"\s+", " ", source).strip()
        if not source:
            return ""

        sentences = self._split_sentences(source)
        selected = sentences[:1]
        if len(sentences) > 2:
            selected.append(sentences[-1])
        summary = " ".join(selected)
        return summary[:260]

    def _split_sentences(self, text: str) -> list[str]:
        if self.language == "zh":
            pieces = re.split(r"(?<=[。！？；])", text)
        else:
            pieces = re.split(r"(?<=[.!?;])\s+", text)
        return [piece.strip() for piece in pieces if piece.strip()]

    def _compact(self) -> None:
        rendered = "\n".join(self.summaries)
        while len(rendered) > self.max_chars and len(self.summaries) > 1:
            self.summaries.pop(0)
            rendered = "\n".join(self.summaries)


class PromptBuilder:
    """Builds rewrite, risk, and memory prompts with mode/language templates."""

    def __init__(
        self,
        templates: list[PromptTemplate] | None = None,
        *,
        max_context_chars: int = 700,
        max_tail_chars: int = 220,
        max_examples: int = 1,
    ) -> None:
        if templates is None:
            from app.prompts.modes import get_prompt_templates

            templates = get_prompt_templates()

        self.templates = {
            (template.mode, template.language): template for template in templates
        }
        self.max_context_chars = max_context_chars
        self.max_tail_chars = max_tail_chars
        self.max_examples = max_examples

    def build_rewrite_messages(
        self,
        *,
        mode: OptimizationMode,
        chunk: str,
        chunk_index: int,
        total_chunks: int,
        language: LanguageCode = "auto",
        title: str | None = None,
        previous_tail: str | None = None,
        summary_memory: str | None = None,
    ) -> list[dict[str, str]]:
        resolved_language = self.resolve_language(language, chunk)
        template = self.get_template(mode, resolved_language)
        return template.build_rewrite_messages(
            chunk=chunk,
            chunk_index=chunk_index,
            total_chunks=total_chunks,
            title=self._trim(title, 160),
            previous_tail=self._trim(previous_tail, self.max_tail_chars),
            summary_memory=self._trim(summary_memory, self.max_context_chars),
            max_examples=self.max_examples,
        )

    def build_risk_messages(
        self,
        *,
        mode: OptimizationMode,
        original: str,
        optimized: str | None = None,
        language: LanguageCode = "auto",
        title: str | None = None,
    ) -> list[dict[str, str]]:
        sample = optimized or original
        resolved_language = self.resolve_language(language, sample)
        template = self.get_template(mode, resolved_language)
        return template.build_risk_messages(
            original=self._trim_middle(original, 2500),
            optimized=self._trim_middle(optimized, 2500),
            title=self._trim(title, 160),
        )

    def create_memory(self, language: LanguageCode, sample_text: str) -> ChunkSummaryMemory:
        resolved_language = self.resolve_language(language, sample_text)
        return ChunkSummaryMemory(language=resolved_language, max_chars=self.max_context_chars)

    def get_template(self, mode: OptimizationMode, language: ResolvedLanguage) -> PromptTemplate:
        try:
            return self.templates[(mode, language)]
        except KeyError as exc:
            raise ValueError(f"No prompt template registered for mode={mode} language={language}") from exc

    def resolve_language(self, language: LanguageCode, sample_text: str) -> ResolvedLanguage:
        if language in {"zh", "en"}:
            return language
        return self.detect_language(sample_text)

    def detect_language(self, text: str) -> ResolvedLanguage:
        chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
        ascii_letters = len(re.findall(r"[A-Za-z]", text))
        return "zh" if chinese_chars >= max(3, ascii_letters // 3) else "en"

    def _trim(self, value: str | None, max_chars: int) -> str | None:
        if not value:
            return None
        value = value.strip()
        if len(value) <= max_chars:
            return value
        return value[-max_chars:]

    def _trim_middle(self, value: str | None, max_chars: int) -> str | None:
        if not value:
            return None
        value = value.strip()
        if len(value) <= max_chars:
            return value
        half = max_chars // 2
        return f"{value[:half]}\n...\n{value[-half:]}"


# Backward-compatible alias for code that imported PromptEngine in phase one.
PromptEngine = PromptBuilder
