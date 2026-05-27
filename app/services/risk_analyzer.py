import re
from dataclasses import dataclass

from app.models.paper_task import OptimizationMode
from app.schemas.paper import RiskReport
from app.services.prompt_engine import LanguageCode, PromptBuilder, ResolvedLanguage


@dataclass(frozen=True)
class RiskStrategy:
    """Local heuristic strategy for one mode and language."""

    mode: OptimizationMode
    language: ResolvedLanguage
    ai_style_markers: tuple[str, ...]
    repetition_markers: tuple[str, ...]
    max_avg_sentence_length: int
    min_avg_sentence_length: int
    citation_required_after_chars: int
    guidance: tuple[str, ...]


class RiskAnalyzer:
    """Mode-aware writing-quality risk analyzer.

    This is not a third-party detector and does not estimate bypass success.
    It gives conservative revision hints for academic writing quality, citation
    support, repetitive phrasing, and readability.
    """

    def __init__(self, prompt_builder: PromptBuilder | None = None) -> None:
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.strategies = self._build_strategies()

    def analyze(
        self,
        original: str,
        optimized: str | None = None,
        *,
        mode: OptimizationMode = OptimizationMode.academic_polish,
        language: LanguageCode = "auto",
    ) -> RiskReport:
        target = optimized or original
        resolved_language = self.prompt_builder.resolve_language(language, target)
        strategy = self._get_strategy(mode, resolved_language)

        reasons: list[str] = []
        suggestions: list[str] = []

        ai_marker_count = self._count_markers(target, strategy.ai_style_markers)
        repetition_marker_count = self._count_markers(target, strategy.repetition_markers)
        repeated_sentence_count = self._count_repeated_sentences(target, resolved_language)
        citation_count = self._count_citations(target)
        avg_sentence_length = self._average_sentence_length(target, resolved_language)

        if ai_marker_count >= 3:
            reasons.append(self._message(resolved_language, "many_formulaic"))
            suggestions.append(self._message(resolved_language, "make_specific"))
        elif ai_marker_count > 0:
            reasons.append(self._message(resolved_language, "some_formulaic"))

        if repetition_marker_count >= 3 or repeated_sentence_count >= 2:
            reasons.append(self._message(resolved_language, "repetitive"))
            suggestions.append(self._message(resolved_language, "vary_argument"))
        elif repetition_marker_count > 0:
            reasons.append(self._message(resolved_language, "common_phrasing"))

        if avg_sentence_length > strategy.max_avg_sentence_length:
            reasons.append(self._message(resolved_language, "long_sentences"))
            suggestions.append(self._message(resolved_language, "split_sentences"))
        elif avg_sentence_length < strategy.min_avg_sentence_length and len(target) > 300:
            reasons.append(self._message(resolved_language, "short_sentences"))
            suggestions.append(self._message(resolved_language, "merge_sentences"))

        if len(target) > strategy.citation_required_after_chars and citation_count == 0:
            reasons.append(self._message(resolved_language, "missing_citation"))
            suggestions.append(self._message(resolved_language, "add_sources"))

        suggestions.extend(strategy.guidance)

        if not reasons:
            reasons.append(self._message(resolved_language, "no_major_issue"))
        if not suggestions:
            suggestions.append(self._message(resolved_language, "manual_review"))

        ai_risk = self._risk_from_score(ai_marker_count + repeated_sentence_count)
        repetition_risk = self._risk_from_score(repetition_marker_count + repeated_sentence_count)

        return RiskReport(
            ai_style_risk=ai_risk,
            repetition_risk=repetition_risk,
            reasons=self._dedupe(reasons),
            suggestions=self._dedupe(suggestions),
        )

    def _get_strategy(self, mode: OptimizationMode, language: ResolvedLanguage) -> RiskStrategy:
        try:
            return self.strategies[(mode, language)]
        except KeyError as exc:
            raise ValueError(f"No risk strategy registered for mode={mode} language={language}") from exc

    def _build_strategies(self) -> dict[tuple[OptimizationMode, ResolvedLanguage], RiskStrategy]:
        zh_ai = (
            "综上所述",
            "总而言之",
            "值得注意的是",
            "不可否认的是",
            "在当今社会",
            "随着时代的发展",
            "具有重要意义",
            "提供了有力支持",
        )
        zh_rep = (
            "具有重要作用",
            "产生深远影响",
            "在一定程度上",
            "相关研究表明",
            "促进高质量发展",
            "不断发展",
        )
        en_ai = (
            "in conclusion",
            "it is worth noting",
            "it is undeniable",
            "in today's society",
            "with the development of",
            "plays an important role",
            "provides strong support",
        )
        en_rep = (
            "has a significant impact",
            "to a certain extent",
            "studies have shown",
            "high-quality development",
            "continuous development",
            "important role",
        )

        return {
            (OptimizationMode.academic_polish, "zh"): RiskStrategy(
                mode=OptimizationMode.academic_polish,
                language="zh",
                ai_style_markers=zh_ai,
                repetition_markers=zh_rep,
                max_avg_sentence_length=90,
                min_avg_sentence_length=16,
                citation_required_after_chars=700,
                guidance=("人工复核润色后是否仍保留原文研究对象、术语和结论边界。",),
            ),
            (OptimizationMode.conservative_rewrite, "zh"): RiskStrategy(
                mode=OptimizationMode.conservative_rewrite,
                language="zh",
                ai_style_markers=zh_ai,
                repetition_markers=zh_rep + ("是指", "主要包括", "基本特征"),
                max_avg_sentence_length=85,
                min_avg_sentence_length=18,
                citation_required_after_chars=600,
                guidance=("定义性表述和理论概括建议保留或补充明确文献来源。",),
            ),
            (OptimizationMode.deep_rewrite, "zh"): RiskStrategy(
                mode=OptimizationMode.deep_rewrite,
                language="zh",
                ai_style_markers=zh_ai,
                repetition_markers=zh_rep + ("因此", "同时", "此外"),
                max_avg_sentence_length=80,
                min_avg_sentence_length=20,
                citation_required_after_chars=550,
                guidance=("深度重构后应重点检查段落逻辑、事实边界和引用位置是否仍准确。",),
            ),
            (OptimizationMode.academic_polish, "en"): RiskStrategy(
                mode=OptimizationMode.academic_polish,
                language="en",
                ai_style_markers=en_ai,
                repetition_markers=en_rep,
                max_avg_sentence_length=38,
                min_avg_sentence_length=10,
                citation_required_after_chars=900,
                guidance=("Manually verify that terminology, claims, and conclusion boundaries remain unchanged.",),
            ),
            (OptimizationMode.conservative_rewrite, "en"): RiskStrategy(
                mode=OptimizationMode.conservative_rewrite,
                language="en",
                ai_style_markers=en_ai,
                repetition_markers=en_rep + ("refers to", "mainly includes", "basic characteristics"),
                max_avg_sentence_length=34,
                min_avg_sentence_length=12,
                citation_required_after_chars=800,
                guidance=("Definition-like statements and theoretical claims should keep or add clear sources.",),
            ),
            (OptimizationMode.deep_rewrite, "en"): RiskStrategy(
                mode=OptimizationMode.deep_rewrite,
                language="en",
                ai_style_markers=en_ai,
                repetition_markers=en_rep + ("therefore", "moreover", "furthermore"),
                max_avg_sentence_length=32,
                min_avg_sentence_length=12,
                citation_required_after_chars=750,
                guidance=("After deep restructuring, review paragraph logic, factual boundaries, and citation placement.",),
            ),
        }

    def _count_markers(self, text: str, markers: tuple[str, ...]) -> int:
        lowered = text.lower()
        return sum(lowered.count(marker.lower()) for marker in markers)

    def _count_repeated_sentences(self, text: str, language: ResolvedLanguage) -> int:
        sentences = self._split_sentences(text, language)
        normalized = [re.sub(r"\s+", "", sentence.lower()) for sentence in sentences]
        seen: set[str] = set()
        repeated = 0
        for sentence in normalized:
            if len(sentence) < 12:
                continue
            fingerprint = sentence[:30]
            if fingerprint in seen:
                repeated += 1
            seen.add(fingerprint)
        return repeated

    def _count_citations(self, text: str) -> int:
        patterns = [
            r"\[[0-9,\-\s]+\]",
            r"（[^）]{1,40}\d{4}[^）]*）",
            r"\([^)]{1,40}\d{4}[^)]*\)",
        ]
        return sum(len(re.findall(pattern, text)) for pattern in patterns)

    def _average_sentence_length(self, text: str, language: ResolvedLanguage) -> float:
        sentences = self._split_sentences(text, language)
        if not sentences:
            return float(len(text))
        if language == "en":
            lengths = [len(re.findall(r"\b\w+\b", sentence)) for sentence in sentences]
        else:
            lengths = [len(sentence) for sentence in sentences]
        return sum(lengths) / len(lengths)

    def _split_sentences(self, text: str, language: ResolvedLanguage) -> list[str]:
        if language == "zh":
            pieces = re.split(r"(?<=[。！？；])", text)
        else:
            pieces = re.split(r"(?<=[.!?;])\s+", text)
        return [piece.strip() for piece in pieces if piece.strip()]

    def _risk_from_score(self, score: int) -> str:
        if score >= 4:
            return "high"
        if score >= 1:
            return "medium"
        return "low"

    def _dedupe(self, items: list[str]) -> list[str]:
        result: list[str] = []
        for item in items:
            if item not in result:
                result.append(item)
        return result

    def _message(self, language: ResolvedLanguage, key: str) -> str:
        messages = {
            "zh": {
                "many_formulaic": "文本包含较多模板化连接或总结性表达。",
                "some_formulaic": "文本中存在少量常见模板化表达。",
                "make_specific": "建议结合具体研究对象、变量或材料改写概括性连接句。",
                "repetitive": "部分句式或语义表达重复，可能影响段落层次。",
                "common_phrasing": "文本中存在一些较常见的学术表述。",
                "vary_argument": "建议通过明确对象、条件和论证关系增强表达差异。",
                "long_sentences": "平均句长偏长，可能影响可读性。",
                "split_sentences": "可适当拆分长句，明确主语、谓语和修饰范围。",
                "short_sentences": "句子整体偏短，论证可能显得碎片化。",
                "merge_sentences": "可合并关联句，增强段落内部连贯性。",
                "missing_citation": "较长文本中未发现明显引用标记。",
                "add_sources": "定义、理论、数据或前人研究相关内容建议补充来源。",
                "no_major_issue": "未发现明显机械化表达、重复句式或引用缺失问题。",
                "manual_review": "建议人工复核事实、引用和研究结论是否与原文一致。",
            },
            "en": {
                "many_formulaic": "The text contains several formulaic transitions or summary phrases.",
                "some_formulaic": "The text contains a small number of common formulaic phrases.",
                "make_specific": "Revise broad transitions with reference to the specific object, variable, or material.",
                "repetitive": "Some sentence patterns or semantic units appear repetitive.",
                "common_phrasing": "The text contains some common academic phrasing.",
                "vary_argument": "Clarify objects, conditions, and argumentative links to improve variation.",
                "long_sentences": "The average sentence length is high and may affect readability.",
                "split_sentences": "Consider splitting long sentences and clarifying subjects, verbs, and modifiers.",
                "short_sentences": "Sentences are generally short, which may make the argument feel fragmented.",
                "merge_sentences": "Merge closely related sentences to strengthen paragraph cohesion.",
                "missing_citation": "No clear citation marker was found in a relatively long text.",
                "add_sources": "Definitions, theories, data, or prior research claims should include sources.",
                "no_major_issue": "No obvious formulaic phrasing, repetitive sentence pattern, or citation issue was found.",
                "manual_review": "Manually review facts, citations, and conclusions against the source text.",
            },
        }
        return messages[language][key]
