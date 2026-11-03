"""Structured JSON writer for intensive listening artifacts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import json
from pathlib import Path

from jp_learning_platform.domain import (
    LearningWord,
    Segment,
    Sentence,
    Subtitle,
    TimeRange,
    Word,
)
from jp_learning_platform.domain.learning_word_mapping import (
    SubtitleLearningWords,
    learning_word_source_range,
    subtitle_learning_words,
)
from jp_learning_platform.workflow.subtitle_writer_stage import (
    SubtitleWrite,
    SubtitleWriteRequest,
    SubtitleWriter,
)

LISTENING_JSON_SCHEMA_VERSION = "1.8"
DEFAULT_LISTENING_JSON_EXTENSION = ".json"
# ``start_char``/``end_char`` on subtitles count Unicode code points (Python
# ``str`` indexes). JavaScript clients must not index UTF-16 code units
# directly; ``Array.from(text)`` yields the matching units.
CHAR_OFFSET_UNIT = "unicode_code_point"


def _time_range_payload(time_range: TimeRange) -> Mapping[str, float]:
    return {
        "start_seconds": time_range.start_seconds,
        "end_seconds": time_range.end_seconds,
        "duration_seconds": time_range.duration_seconds,
    }


def _word_payload(word: Word) -> Mapping[str, object]:
    return {
        "text": word.text,
        "confidence": word.confidence,
        **_time_range_payload(word.time_range),
    }


def _learning_word_payload(
    word: LearningWord,
    source_range: tuple[int, int] | None = None,
) -> Mapping[str, object]:
    return {
        "text": word.text,
        "start_char": word.start_char,
        "end_char": word.end_char,
        "source_start_char": None if source_range is None else source_range[0],
        "source_end_char": None if source_range is None else source_range[1],
        "aligned_word_indexes": list(word.aligned_word_indexes),
        "timing_estimated": word.timing_estimated,
        "reading": word.reading,
        "part_of_speech": list(word.part_of_speech),
        "lemma_candidates": list(word.lemma_candidates),
        "morphemes": [
            {
                "surface": item.surface,
                "start_char": item.start_char,
                "end_char": item.end_char,
                "part_of_speech": list(item.part_of_speech),
                "lemma": item.lemma,
                "reading": item.reading,
            }
            for item in word.morphemes
        ],
        **({"is_structure": True} if word.is_structure else {}),
        **_time_range_payload(word.time_range),
    }


def _sentence_payload(
    sentence: Sentence,
    index: int | None = None,
) -> Mapping[str, object]:
    return {
        **({"index": index} if index is not None else {}),
        "text": sentence.text,
        "is_question": sentence.is_question,
        "asr_boundary_word_indexes": list(sentence.asr_boundary_word_indexes),
        "anomaly_kinds": list(sentence.anomaly_kinds),
        "excluded_from_language_evaluation": (
            sentence.excluded_from_language_evaluation
        ),
        "learning_words_suppressed": sentence.learning_words_suppressed,
        **_time_range_payload(sentence.time_range),
        "words": [_word_payload(word) for word in sentence.words],
        "learning_words": [
            _learning_word_payload(
                word, learning_word_source_range(sentence.text, word)
            )
            for word in sentence.learning_words
        ],
    }


def _segment_payload(
    segment: Segment,
    first_sentence_index: int | None = None,
) -> Mapping[str, object]:
    return {
        "position": segment.position,
        "text": segment.text,
        **_time_range_payload(segment.time_range),
        "sentences": [
            _sentence_payload(
                sentence,
                None if first_sentence_index is None else first_sentence_index + offset,
            )
            for offset, sentence in enumerate(segment.sentences or (
                Sentence(text=segment.text, time_range=segment.time_range),
            ))
        ],
    }


def _segments_payload(segments: Iterable[Segment]) -> list[Mapping[str, object]]:
    """Serialize segments, numbering sentences across the whole document.

    The numbering is the one ``subtitles[].source_sentence_index`` refers to. A
    segment without sentences is exported with its synthetic source sentence,
    so every consumed number is represented in the JSON.
    """
    payloads: list[Mapping[str, object]] = []
    next_sentence_index = 0
    for segment in segments:
        payloads.append(_segment_payload(segment, next_sentence_index))
        next_sentence_index += len(segment.sentences) or 1
    return payloads


def _sentences_by_index(segments: Iterable[Segment]) -> tuple[Sentence | None, ...]:
    """Sentences in ``source_sentence_index`` order; ``None`` for a synthetic one."""
    sentences: list[Sentence | None] = []
    for segment in segments:
        if segment.sentences:
            sentences.extend(segment.sentences)
        else:
            sentences.append(None)
    return tuple(sentences)


def _subtitle_payload(
    subtitle: Subtitle,
    sentences: tuple[Sentence | None, ...] = (),
) -> Mapping[str, object]:
    index = subtitle.source_sentence_index
    sentence = (
        sentences[index]
        if index is not None and 0 <= index < len(sentences)
        else None
    )
    shown = (
        subtitle_learning_words(subtitle, sentence.text, sentence.learning_words)
        if sentence is not None
        else SubtitleLearningWords()
    )
    return {
        "index": subtitle.index,
        "text": subtitle.text,
        **_time_range_payload(subtitle.time_range),
        "source_sentence_index": subtitle.source_sentence_index,
        "start_char": subtitle.start_char,
        "end_char": subtitle.end_char,
        "learning_word_indexes": list(shown.indexes),
        "partial_learning_word_indexes": list(shown.partial),
        "clickable_learning_word_indexes": list(shown.clickable),
    }


def _validate_writer(writer: SubtitleWriter, field_name: str) -> None:
    if not callable(getattr(writer, "write", None)):
        raise TypeError(f"{field_name} must define a callable write method.")


def _tuple_of_writers(
    writers: Iterable[SubtitleWriter],
    field_name: str,
) -> tuple[SubtitleWriter, ...]:
    try:
        tuple_writers = tuple(writers)
    except TypeError as error:
        raise TypeError(f"{field_name} must be iterable.") from error

    for writer in tuple_writers:
        _validate_writer(writer, field_name)

    return tuple_writers


@dataclass(frozen=True, slots=True)
class ListeningJsonWriter:
    """Write transcript segments and subtitle cues to structured JSON."""

    output_directory: Path = Path("output")

    def __post_init__(self) -> None:
        object.__setattr__(self, "output_directory", Path(self.output_directory))

    def write(self, request: SubtitleWriteRequest) -> SubtitleWrite:
        if not isinstance(request, SubtitleWriteRequest):
            raise TypeError("request must be a SubtitleWriteRequest.")

        output_path = self.output_path_for(request.source_path)
        payload = self._payload(request, output_path)
        self._write_json(output_path, payload)

        return SubtitleWrite(
            source_path=request.source_path,
            output_path=output_path,
        )

    def output_path_for(self, source_path: Path) -> Path:
        return self.output_directory / (
            f"{Path(source_path).stem}{DEFAULT_LISTENING_JSON_EXTENSION}"
        )

    def _payload(
        self,
        request: SubtitleWriteRequest,
        output_path: Path,
    ) -> Mapping[str, object]:
        sentences = _sentences_by_index(request.segments)
        return {
            "schema_version": LISTENING_JSON_SCHEMA_VERSION,
            "source_path": str(request.source_path),
            "output_path": str(output_path),
            "run_id": request.run_id,
            "char_offset_unit": CHAR_OFFSET_UNIT,
            "segments": _segments_payload(request.segments),
            "subtitles": [
                _subtitle_payload(subtitle, sentences)
                for subtitle in request.subtitles
            ],
        }

    def _write_json(self, path: Path, payload: Mapping[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f"{path.name}.tmp")
        encoded = json.dumps(payload, ensure_ascii=False, indent=2)
        temporary_path.write_text(f"{encoded}\n", encoding="utf-8")
        temporary_path.replace(path)


@dataclass(frozen=True, slots=True)
class CompositeSubtitleWriter:
    """Write one primary subtitle artifact and optional export artifacts."""

    primary_writer: SubtitleWriter
    export_writers: tuple[SubtitleWriter, ...] = ()

    def __post_init__(self) -> None:
        _validate_writer(self.primary_writer, "primary_writer")
        object.__setattr__(
            self,
            "export_writers",
            _tuple_of_writers(self.export_writers, "export_writers"),
        )

    def write(self, request: SubtitleWriteRequest) -> SubtitleWrite:
        if not isinstance(request, SubtitleWriteRequest):
            raise TypeError("request must be a SubtitleWriteRequest.")

        primary_write = self.primary_writer.write(request)
        if not isinstance(primary_write, SubtitleWrite):
            raise TypeError("primary_writer must return a SubtitleWrite.")

        if primary_write.source_path != request.source_path:
            raise ValueError("primary_writer source path must match the request.")

        for export_writer in self.export_writers:
            export_write = export_writer.write(request)
            if not isinstance(export_write, SubtitleWrite):
                raise TypeError("export_writers must return SubtitleWrite values.")

            if export_write.source_path != request.source_path:
                raise ValueError("export_writer source path must match the request.")

        return primary_write


__all__ = [
    "CHAR_OFFSET_UNIT",
    "CompositeSubtitleWriter",
    "DEFAULT_LISTENING_JSON_EXTENSION",
    "LISTENING_JSON_SCHEMA_VERSION",
    "ListeningJsonWriter",
]
