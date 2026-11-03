"""Local subtitle quality adapters."""

from __future__ import annotations

from dataclasses import dataclass
import re

from jp_learning_platform.domain import (
    Document,
    DocumentValidator,
    Subtitle,
    TimeRange,
)
from jp_learning_platform.infrastructure.pipeline_config import (
    DEFAULT_READABILITY_CONFIG,
    DEFAULT_SENTENCE_BOUNDARY_CONFIG,
    DEFAULT_SUBTITLE_MERGE_CONFIG,
)
from jp_learning_platform.workflow.readability_optimizer_stage import (
    ReadabilityOptimization,
    ReadabilityOptimizationRequest,
)
from jp_learning_platform.workflow.subtitle_merger_stage import (
    SubtitleMerge,
    SubtitleMergeRequest,
)
from jp_learning_platform.workflow.subtitle_validator_stage import (
    SubtitleValidation,
    SubtitleValidationRequest,
)

from jp_learning_platform.domain.subtitle_source import is_presentation_punctuation

DEFAULT_MERGE_GAP_SECONDS = DEFAULT_SUBTITLE_MERGE_CONFIG.max_gap_seconds
DEFAULT_MERGE_MAX_CHARS = DEFAULT_SUBTITLE_MERGE_CONFIG.max_chars
DEFAULT_MERGE_MAX_DURATION_SECONDS = (
    DEFAULT_SUBTITLE_MERGE_CONFIG.max_duration_seconds
)
JAPANESE_TERMINAL_MARKS = DEFAULT_SUBTITLE_MERGE_CONFIG.terminal_marks
JAPANESE_SENTENCE_FINAL_SUFFIXES = (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG.sentence_final_suffixes
)


@dataclass(frozen=True, slots=True)
class ConservativeSubtitleMerger:
    """Merge only short adjacent subtitles that look like one cue."""

    max_gap_seconds: float = DEFAULT_MERGE_GAP_SECONDS
    max_chars: int = DEFAULT_MERGE_MAX_CHARS
    max_duration_seconds: float = DEFAULT_MERGE_MAX_DURATION_SECONDS

    def merge(self, request: SubtitleMergeRequest) -> SubtitleMerge:
        if not isinstance(request, SubtitleMergeRequest):
            raise TypeError("request must be a SubtitleMergeRequest.")

        merged: list[Subtitle] = []
        sentences = tuple(sentence for segment in request.segments for sentence in segment.sentences)
        protected_by_sentence: dict[int, set[int]] = {}
        index = 0
        while index < len(request.subtitles):
            current = request.subtitles[index]
            if index + 1 >= len(request.subtitles):
                merged.append(current)
                break

            nxt = request.subtitles[index + 1]
            if (self._should_merge(current, nxt)
                    and not _selected_clause_boundary(current, nxt, sentences, protected_by_sentence)):
                merged.append(self._merge_pair(current, nxt))
                index += 2
                continue

            merged.append(current)
            index += 1

        return SubtitleMerge(
            source_path=request.source_path,
            subtitles=_reindex(merged),
        )

    def _should_merge(self, current: Subtitle, nxt: Subtitle) -> bool:
        gap = nxt.time_range.start_seconds - current.time_range.end_seconds
        combined_text = current.text + nxt.text
        combined_duration = (
            nxt.time_range.end_seconds - current.time_range.start_seconds
        )
        return (
            current.source_sentence_index is not None
            and current.source_sentence_index == nxt.source_sentence_index
            and _source_ranges_adjacent(current, nxt)
            and
            0 <= gap <= self.max_gap_seconds
            and len(combined_text) <= self.max_chars
            and combined_duration <= self.max_duration_seconds
            and not current.text.endswith(JAPANESE_TERMINAL_MARKS)
            and not current.text.endswith(JAPANESE_SENTENCE_FINAL_SUFFIXES)
        )

    def _merge_pair(self, current: Subtitle, nxt: Subtitle) -> Subtitle:
        return Subtitle(
            index=current.index,
            text=current.text + nxt.text,
            time_range=TimeRange(
                current.time_range.start_seconds,
                nxt.time_range.end_seconds,
            ),
            source_sentence_index=current.source_sentence_index,
            start_char=current.start_char,
            end_char=nxt.end_char,
        )


@dataclass(frozen=True, slots=True)
class LocalReadabilityOptimizer:
    """Normalize punctuation and spacing for Japanese subtitle text."""

    def optimize(
        self,
        request: ReadabilityOptimizationRequest,
    ) -> ReadabilityOptimization:
        if not isinstance(request, ReadabilityOptimizationRequest):
            raise TypeError("request must be a ReadabilityOptimizationRequest.")

        comma = DEFAULT_READABILITY_CONFIG.japanese_comma
        period = DEFAULT_READABILITY_CONFIG.japanese_period
        subtitles = tuple(
            Subtitle(
                index=subtitle.index,
                text=self._normalize_text(subtitle.text, comma, period),
                time_range=subtitle.time_range,
                source_sentence_index=subtitle.source_sentence_index,
                start_char=subtitle.start_char,
                end_char=subtitle.end_char,
            )
            for subtitle in request.subtitles
        )
        return ReadabilityOptimization(
            source_path=request.source_path,
            subtitles=subtitles,
        )

    def _normalize_text(self, text: str, comma: str, period: str) -> str:
        normalized = text.strip()
        replacements = {",": comma, "，": comma, ".": period, "．": period}
        normalized = "".join(
            replacements.get(character, character)
            if is_presentation_punctuation(normalized, index) else character
            for index, character in enumerate(normalized)
        )
        normalized = re.sub(r"\s+", " ", normalized)
        normalized = re.sub(
            r"(?<=[\u3040-\u30ff\u3400-\u9fff]) "
            r"(?=[\u3040-\u30ff\u3400-\u9fff])",
            "",
            normalized,
        )
        normalized = _restore_sentence_initial_discourse_comma(
            normalized,
            comma=comma,
        )
        normalized = re.sub(rf"{re.escape(period)}{{2,}}", period, normalized)
        normalized = re.sub(rf"{re.escape(comma)}{{2,}}", comma, normalized)
        normalized = re.sub(r"？{2,}", "？", normalized)
        normalized = re.sub(r"！{2,}", "！", normalized)
        return normalized


def _restore_sentence_initial_discourse_comma(
    text: str,
    *,
    comma: str,
) -> str:
    config = DEFAULT_READABILITY_CONFIG
    if text.startswith(config.non_discourse_prefixes):
        return text

    for marker in sorted(
        config.sentence_initial_discourse_markers,
        key=len,
        reverse=True,
    ):
        if not text.startswith(marker):
            continue
        remainder = text[len(marker) :]
        if not remainder or remainder.startswith(comma):
            return text
        return f"{marker}{comma}{remainder}"

    return text


@dataclass(frozen=True, slots=True)
class DomainSubtitleValidator:
    """Validate final subtitles with the domain document validator."""

    validator: DocumentValidator = DocumentValidator()

    def validate(self, request: SubtitleValidationRequest) -> SubtitleValidation:
        if not isinstance(request, SubtitleValidationRequest):
            raise TypeError("request must be a SubtitleValidationRequest.")

        result = self.validator.validate(
            Document(
                source_path=request.source_path,
                segments=request.segments,
                subtitles=request.subtitles,
            )
        )
        return SubtitleValidation(
            source_path=request.source_path,
            result=result,
        )


def _selected_clause_boundary(current, nxt, sentences, protected_by_sentence):
    """Preserve strong clause cuts selected by the display planner."""
    index = current.source_sentence_index
    if (index is None or index >= len(sentences) or current.end_char is None
            or nxt.time_range.duration_seconds < .65):
        return False
    sentence = sentences[index]
    if not sentence.learning_words:
        return False
    if index not in protected_by_sentence:
        from jp_learning_platform.infrastructure.word_subtitle_builder import (
            _display_boundary_priorities, _timed_boundaries,
        )
        boundaries = _timed_boundaries(sentence)
        priorities = _display_boundary_priorities(sentence, boundaries, None) if boundaries else {}
        protected_by_sentence[index] = {offset for i, (offset, _) in enumerate(boundaries)
                                       if priorities.get(i, 0.) >= 24.}
    return current.end_char in protected_by_sentence[index]


def _source_ranges_adjacent(current: Subtitle, nxt: Subtitle) -> bool:
    """Only cues that touch in the source sentence can become one cue."""
    if current.start_char is None and nxt.start_char is None:
        return True
    if current.start_char is None or nxt.start_char is None:
        return False
    return current.end_char == nxt.start_char


def _reindex(subtitles: list[Subtitle]) -> tuple[Subtitle, ...]:
    return tuple(
        Subtitle(
            index=index,
            text=subtitle.text,
            time_range=subtitle.time_range,
            source_sentence_index=subtitle.source_sentence_index,
            start_char=subtitle.start_char,
            end_char=subtitle.end_char,
        )
        for index, subtitle in enumerate(subtitles, start=1)
    )


__all__ = [
    "ConservativeSubtitleMerger",
    "DEFAULT_MERGE_GAP_SECONDS",
    "DEFAULT_MERGE_MAX_CHARS",
    "DEFAULT_MERGE_MAX_DURATION_SECONDS",
    "DomainSubtitleValidator",
    "LocalReadabilityOptimizer",
]
