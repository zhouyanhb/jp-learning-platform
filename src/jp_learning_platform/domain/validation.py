"""Domain validation services for subtitle pipeline documents."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import unicodedata

from jp_learning_platform.domain.models import Document, LearningWord, Segment, Subtitle
from jp_learning_platform.domain.subtitle_source import (
    matches_source_slice,
    source_sentence_texts,
    subtitle_source_slice,
)

FIRST_SEGMENT_POSITION = 0
FIRST_SUBTITLE_INDEX = 1


class ValidationCode(Enum):
    DUPLICATE_SEGMENT_POSITION = "duplicate_segment_position"
    GAP_IN_SEGMENT_POSITIONS = "gap_in_segment_positions"
    OVERLAPPING_SEGMENTS = "overlapping_segments"
    DUPLICATE_SUBTITLE_INDEX = "duplicate_subtitle_index"
    GAP_IN_SUBTITLE_INDEXES = "gap_in_subtitle_indexes"
    OVERLAPPING_SUBTITLES = "overlapping_subtitles"
    INVALID_LEARNING_WORD_COVERAGE = "invalid_learning_word_coverage"
    MISSING_SUBTITLE_SOURCE_RANGE = "missing_subtitle_source_range"
    SUBTITLE_SOURCE_OUT_OF_BOUNDS = "subtitle_source_out_of_bounds"
    SUBTITLE_SOURCE_TEXT_MISMATCH = "subtitle_source_text_mismatch"
    SUBTITLE_SOURCE_COVERAGE = "subtitle_source_coverage"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: ValidationCode
    message: str
    location: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, ValidationCode):
            raise TypeError("code must be a ValidationCode.")

        if not isinstance(self.message, str):
            raise TypeError("message must be a string.")

        if not self.message.strip():
            raise ValueError("message must not be empty.")

        if not isinstance(self.location, str):
            raise TypeError("location must be a string.")

        if not self.location.strip():
            raise ValueError("location must not be empty.")


class DomainValidationError(ValueError):
    """Raised when domain validation issues are promoted to an exception."""

    def __init__(self, issues: tuple[ValidationIssue, ...]) -> None:
        if not issues:
            raise ValueError("issues must not be empty.")

        self.issues = issues
        super().__init__("Domain validation failed.")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    issues: tuple[ValidationIssue, ...] = ()

    def __post_init__(self) -> None:
        issues = tuple(self.issues)
        for issue in issues:
            if not isinstance(issue, ValidationIssue):
                raise TypeError("issues must contain ValidationIssue values.")

        object.__setattr__(self, "issues", issues)

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_for_errors(self) -> None:
        if self.issues:
            raise DomainValidationError(self.issues)


@dataclass(frozen=True, slots=True)
class DocumentValidator:
    """Validate cross-model document consistency."""

    require_source_ranges: bool = True

    def validate(self, document: Document) -> ValidationResult:
        if not isinstance(document, Document):
            raise TypeError("document must be a Document.")

        issues = (
            *_validate_segments(document.segments),
            *_validate_subtitles(document.subtitles),
            *_validate_subtitle_sources(
                document.segments, document.subtitles,
                require_source_ranges=self.require_source_ranges,
            ),
        )
        return ValidationResult(issues=issues)


def _validate_segments(segments: tuple[Segment, ...]) -> tuple[ValidationIssue, ...]:
    issues: list[ValidationIssue] = []
    positions = [segment.position for segment in segments]
    duplicate_positions = _duplicates(positions)

    for position in duplicate_positions:
        issues.append(
            ValidationIssue(
                code=ValidationCode.DUPLICATE_SEGMENT_POSITION,
                message=f"Segment position {position} appears more than once.",
                location="document.segments",
            )
        )

    expected_positions = tuple(range(FIRST_SEGMENT_POSITION, len(segments)))
    if tuple(sorted(positions)) != expected_positions:
        issues.append(
            ValidationIssue(
                code=ValidationCode.GAP_IN_SEGMENT_POSITIONS,
                message="Segment positions must be contiguous from 0.",
                location="document.segments",
            )
        )

    for previous, current in zip(segments, segments[1:]):
        if current.time_range.start_seconds < previous.time_range.end_seconds:
            issues.append(
                ValidationIssue(
                    code=ValidationCode.OVERLAPPING_SEGMENTS,
                    message="Segment time ranges must not overlap.",
                    location=f"document.segments[{current.position}]",
                )
            )

    for segment in segments:
        for sentence_index, sentence in enumerate(segment.sentences):
            learning_words = sentence.learning_words
            if not learning_words:
                continue
            compact_text = "".join(
                character for character in sentence.text if not character.isspace()
            )
            if not _learning_words_cover_lexical_text(compact_text, learning_words):
                issues.append(
                    ValidationIssue(
                        code=ValidationCode.INVALID_LEARNING_WORD_COVERAGE,
                        message=(
                            "Learning words must continuously and exactly cover "
                            "the sentence text."
                        ),
                        location=(
                            f"document.segments[{segment.position}]"
                            f".sentences[{sentence_index}].learning_words"
                        ),
                    )
                )

    return tuple(issues)


def _learning_words_cover_lexical_text(
    text: str,
    learning_words: tuple[LearningWord, ...],
) -> bool:
    cursor = 0
    for item in learning_words:
        if (
            item.start_char < cursor
            or item.end_char > len(text)
            or item.end_char - item.start_char != len(item.text)
            or text[item.start_char : item.end_char] != item.text
            or not _is_punctuation_only(text[cursor : item.start_char])
        ):
            return False
        cursor = item.end_char
    return _is_punctuation_only(text[cursor:])


def _is_punctuation_only(text: str) -> bool:
    return all(unicodedata.category(character).startswith("P") for character in text)


def _validate_subtitles(
    subtitles: tuple[Subtitle, ...],
) -> tuple[ValidationIssue, ...]:
    issues: list[ValidationIssue] = []
    indexes = [subtitle.index for subtitle in subtitles]
    duplicate_indexes = _duplicates(indexes)

    for index in duplicate_indexes:
        issues.append(
            ValidationIssue(
                code=ValidationCode.DUPLICATE_SUBTITLE_INDEX,
                message=f"Subtitle index {index} appears more than once.",
                location="document.subtitles",
            )
        )

    expected_indexes = tuple(
        range(FIRST_SUBTITLE_INDEX, FIRST_SUBTITLE_INDEX + len(subtitles))
    )
    if tuple(sorted(indexes)) != expected_indexes:
        issues.append(
            ValidationIssue(
                code=ValidationCode.GAP_IN_SUBTITLE_INDEXES,
                message="Subtitle indexes must be contiguous from 1.",
                location="document.subtitles",
            )
        )

    for previous, current in zip(subtitles, subtitles[1:]):
        if current.time_range.start_seconds < previous.time_range.end_seconds:
            issues.append(
                ValidationIssue(
                    code=ValidationCode.OVERLAPPING_SUBTITLES,
                    message="Subtitle time ranges must not overlap.",
                    location=f"document.subtitles[{current.index}]",
                )
            )

    return tuple(issues)


def _validate_subtitle_sources(
    segments: tuple[Segment, ...],
    subtitles: tuple[Subtitle, ...],
    *,
    require_source_ranges: bool,
) -> tuple[ValidationIssue, ...]:
    """Check the concatenation invariant between sentences and their cues.

    New pipeline output requires ranges even when every range (or cue) has
    been lost. Only explicit legacy mode permits wholly untracked output.
    Mixed tracked/untracked data is rejected in either mode.
    """
    if not require_source_ranges and not any(subtitle.has_source_range for subtitle in subtitles):
        return ()

    issues: list[ValidationIssue] = []
    sentence_texts = source_sentence_texts(segments)
    cues_by_sentence: dict[int, list[Subtitle]] = {}
    appearance_order: list[int] = []
    # Sentences already reported as out of bounds: their root cause is known,
    # so tiling them again would only add misleading follow-up issues.
    unusable_sentences: set[int] = set()

    for subtitle in subtitles:
        location = f"document.subtitles[{subtitle.index}]"
        if not subtitle.has_source_range:
            issues.append(
                ValidationIssue(
                    code=ValidationCode.MISSING_SUBTITLE_SOURCE_RANGE,
                    message=(
                        "Subtitle has no source range although other subtitles "
                        "in the document do."
                    ),
                    location=location,
                )
            )
            continue

        sentence_index = subtitle.source_sentence_index
        source_slice = subtitle_source_slice(subtitle, sentence_texts)
        if source_slice is None:
            unusable_sentences.add(sentence_index)
            issues.append(
                ValidationIssue(
                    code=ValidationCode.SUBTITLE_SOURCE_OUT_OF_BOUNDS,
                    message=(
                        f"Subtitle range [{subtitle.start_char}, "
                        f"{subtitle.end_char}) does not fit source sentence "
                        f"{sentence_index}."
                    ),
                    location=location,
                )
            )
            continue

        if not matches_source_slice(subtitle.text, source_slice):
            issues.append(
                ValidationIssue(
                    code=ValidationCode.SUBTITLE_SOURCE_TEXT_MISMATCH,
                    message=(
                        "Subtitle text differs from its source slice beyond "
                        "whitespace and punctuation."
                    ),
                    location=location,
                )
            )

        cues_by_sentence.setdefault(sentence_index, []).append(subtitle)
        if not appearance_order or appearance_order[-1] != sentence_index:
            appearance_order.append(sentence_index)

    if appearance_order != sorted(set(appearance_order)):
        issues.append(
            ValidationIssue(
                code=ValidationCode.SUBTITLE_SOURCE_COVERAGE,
                message="Subtitles must follow the order of their source sentences.",
                location="document.subtitles",
            )
        )

    for sentence_index, sentence_text in enumerate(sentence_texts):
        if sentence_index in unusable_sentences:
            continue
        cues = cues_by_sentence.get(sentence_index)
        location = f"document.sentences[{sentence_index}]"
        if not cues:
            issues.append(
                ValidationIssue(
                    code=ValidationCode.SUBTITLE_SOURCE_COVERAGE,
                    message="Sentence has no subtitles.",
                    location=location,
                )
            )
            continue

        cursor = 0
        for cue in cues:
            if cue.start_char != cursor:
                issues.append(
                    ValidationIssue(
                        code=ValidationCode.SUBTITLE_SOURCE_COVERAGE,
                        message=(
                            f"Subtitles must tile the sentence without gaps or "
                            f"overlaps: expected a cue starting at {cursor}, "
                            f"found {cue.start_char}."
                        ),
                        location=f"document.subtitles[{cue.index}]",
                    )
                )
                break
            cursor = cue.end_char
        else:
            if cursor != len(sentence_text):
                issues.append(
                    ValidationIssue(
                        code=ValidationCode.SUBTITLE_SOURCE_COVERAGE,
                        message=(
                            f"Subtitles end at {cursor} but the sentence has "
                            f"{len(sentence_text)} characters."
                        ),
                        location=location,
                    )
                )

    return tuple(issues)


def _duplicates(values: list[int]) -> tuple[int, ...]:
    seen: set[int] = set()
    duplicates: set[int] = set()

    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)

    return tuple(sorted(duplicates))


__all__ = [
    "DocumentValidator",
    "DomainValidationError",
    "ValidationCode",
    "ValidationIssue",
    "ValidationResult",
]
