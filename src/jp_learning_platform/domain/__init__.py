"""Domain layer for subtitle pipeline business rules."""

from jp_learning_platform.domain.factory import DomainModelFactory
from jp_learning_platform.domain.models import (
    Document,
    LearningMorpheme,
    LearningWord,
    PipelineContext,
    Segment,
    Sentence,
    Subtitle,
    TimeRange,
    Word,
)
from jp_learning_platform.domain.repositories import DocumentRepository
from jp_learning_platform.domain.subtitle_source import (
    lexical_text,
    matches_source_slice,
    source_sentence_texts,
    subtitle_source_slice,
)
from jp_learning_platform.domain.validation import (
    DocumentValidator,
    DomainValidationError,
    ValidationCode,
    ValidationIssue,
    ValidationResult,
)

__all__ = [
    "Document",
    "LearningMorpheme",
    "LearningWord",
    "DocumentRepository",
    "DocumentValidator",
    "DomainModelFactory",
    "DomainValidationError",
    "PipelineContext",
    "Segment",
    "Sentence",
    "Subtitle",
    "TimeRange",
    "ValidationCode",
    "ValidationIssue",
    "ValidationResult",
    "Word",
    "lexical_text",
    "matches_source_slice",
    "source_sentence_texts",
    "subtitle_source_slice",
]
