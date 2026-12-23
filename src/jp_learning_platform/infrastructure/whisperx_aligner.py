"""WhisperX alignment adapters."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import InitVar, dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.analysis_environment import sudachi_environment_identity
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseMorphologicalAnalyzer,
    SudachiMorphologicalAnalyzer,
    WordNormalizerDependencyError,
)
from jp_learning_platform.infrastructure.pipeline_config import (
    DEFAULT_WHISPERX_ALIGNMENT_CONFIG,
)
from jp_learning_platform.workflow.whisperx_alignment_stage import (
    WhisperXAlignment,
    WhisperXAlignmentRequest,
)

DEFAULT_WHISPERX_LANGUAGE = DEFAULT_WHISPERX_ALIGNMENT_CONFIG.language_code
_ALIGNMENT_WINDOW_CONTEXT_SECONDS = .5
_MIN_ALIGNMENT_SPLIT_GAP_SECONDS = 1.5
# Two frames at the 20 ms hop of the Japanese alignment model.
_MAX_LEXICAL_RETRY_GAP_SECONDS = .04


class WhisperXDependencyError(RuntimeError):
    """Raised when WhisperX is not installed."""

    def __init__(self) -> None:
        super().__init__(
            "whisperx is required for forced alignment. "
            "Install it with: python -m pip install -e '.[align]'"
        )


@dataclass(frozen=True, slots=True)
class PassthroughWhisperXAligner:
    """Keep existing segment timings while still running the alignment stage."""

    @property
    def requires_normalized_audio(self) -> bool:
        """The pass-through adapter never decodes the source audio."""
        return False

    def align(self, request: WhisperXAlignmentRequest) -> WhisperXAlignment:
        if not isinstance(request, WhisperXAlignmentRequest):
            raise TypeError("request must be a WhisperXAlignmentRequest.")

        return WhisperXAlignment(
            source_path=request.source_path,
            segments=request.segments,
        )


@dataclass(slots=True)
class WhisperXAlignerAdapter:
    """Align transcribed Japanese segments with WhisperX."""

    device: str
    language_code: str = DEFAULT_WHISPERX_LANGUAGE
    edge_retry: bool = field(default=False, kw_only=True)
    boundary_safety: bool = field(default=False, kw_only=True)
    diagnostics: InitVar[list | None] = field(default=None, kw_only=True)
    _events: list | None = field(default=None, init=False, repr=False, compare=False)
    _align_model: Any | None = field(default=None, init=False, repr=False)
    _metadata: Any | None = field(default=None, init=False, repr=False)

    def __post_init__(self, diagnostics: list | None) -> None:
        self._events = diagnostics

    @property
    def requires_normalized_audio(self) -> bool:
        """WhisperX performs its own supported-media decoding."""
        return False

    def cache_fingerprint_identity(self) -> str:
        implementation = sha256(Path(__file__).read_bytes()).hexdigest()
        if self.edge_retry:
            from .analysis_environment import ginza_environment_identity
            for name in ("alignment_edge.py", "japanese_display_syntax.py"):
                implementation += ":" + sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            implementation += ":" + ginza_environment_identity()
            if self.boundary_safety:
                import numpy
                root = Path(__file__).parent
                for source in (root / "alignment_safety.py",
                               root.parent / "workflow/phonetic_subtitle_tail_stage.py"):
                    implementation += ":" + sha256(source.read_bytes()).hexdigest()
                implementation += ":" + numpy.__version__
        return f"{implementation}:{sudachi_environment_identity()}"

    def align(self, request: WhisperXAlignmentRequest) -> WhisperXAlignment:
        if not isinstance(request, WhisperXAlignmentRequest):
            raise TypeError("request must be a WhisperXAlignmentRequest.")

        whisperx = self._load_dependency()
        align_model, metadata = self._load_model(whisperx)
        audio = whisperx.load_audio(str(request.source_path))
        groups = self._alignment_span_groups(request.segments)

        def align_spans(spans: list[dict[str, object]]) -> tuple[Segment, ...]:
            aligned = whisperx.align(spans, align_model, metadata, audio, self.device)
            return self._to_domain_segments(aligned.get("segments", ()))

        segments = align_spans([span for group in groups for span in group])
        if segments and self.language_code == "ja":
            segments = self._retry_split_words(request.segments, groups, segments, align_spans, audio=audio)
        return WhisperXAlignment(
            source_path=request.source_path,
            segments=segments or request.segments,
        )

    def _retry_split_words(
        self,
        source: tuple[Segment, ...],
        groups: list[list[dict[str, object]]],
        aligned: tuple[Segment, ...],
        align_spans: Callable[[list[dict[str, object]]], tuple[Segment, ...]],
        *, audio: Any = None,
    ) -> tuple[Segment, ...]:
        # Anchor returned chunks to source spans by exact character offsets.
        # A model that omits or rewrites text cannot establish this mapping.
        planned = [span for group in groups for span in group]
        if _compact("".join(str(span["text"]) for span in planned)) != _compact(
            "".join(segment.text for segment in aligned)
        ):
            return aligned
        source_edges = {0: 0}
        offset = 0
        for index, segment in enumerate(aligned, 1):
            offset += len(_compact(segment.text))
            source_edges[offset] = index

        analyzer = None
        replacements = []
        proposals = []

        def record(index, reason):
            if self._events is not None:
                self._events.append((index, reason))

        offset = 0
        for original, spans in zip(source, groups, strict=True):
            edges = [offset]
            for span in spans:
                edges.append(edges[-1] + len(_compact(str(span["text"]))))
            offset = edges[-1]
            for index in range(1, len(spans)):
                first, cut, stop = (source_edges.get(edge) for edge in edges[index - 1:index + 2])
                if first is None or cut != first + 1 or stop != first + 2:
                    continue
                left, right = aligned[first:stop]
                if self.edge_retry and not _unsupported_alignment(left) and not _unsupported_alignment(right):
                    try:
                        from .alignment_edge import review, has_signal
                        proposal, reason = review(
                            original, spans[index - 1:index + 1], (left, right),
                            aligned[first - 1].time_range.end_seconds if first else 0.,
                            aligned[stop].time_range.start_seconds if stop < len(aligned) else float("inf"),
                            align_spans, _MAX_LEXICAL_RETRY_GAP_SECONDS, _text_boundary_word_indexes,
                            lambda r: has_signal(audio, r),
                        )
                        if proposal and self.boundary_safety:
                            from .alignment_safety import assess
                            veto = assess(audio, proposal)
                            if veto:
                                record(first, veto)
                                continue
                    except Exception as error:
                        record(first, "exception: " + type(error).__name__)
                        # Optional parser/model failures must not invalidate first-pass speech.
                        continue
                    if proposal:
                        proposals.append((first, proposal))
                    else:
                        record(first, reason)
                    continue
                if not _unsupported_alignment(left) or _unsupported_alignment(right):
                    continue
                left_text = str(spans[index - 1]["text"])
                right_text = str(spans[index]["text"])
                if left_text[-1:].isspace() or right_text[:1].isspace():
                    continue
                if analyzer is None:
                    try:
                        analyzer = SudachiMorphologicalAnalyzer()
                    except WordNormalizerDependencyError:
                        return aligned

                text = left_text + right_text
                boundary = len(_compact(left_text))
                lexical_range = _split_morpheme_range(text, boundary, analyzer)
                if lexical_range is None or lexical_range[0] != 0:
                    continue

                # Retry only the adjacent pair, clipped to the ASR parent and
                # the surrounding aligned speech. Other spans stay untouched.
                start = max(original.time_range.start_seconds, float(spans[index - 1]["start"]))
                end = min(original.time_range.end_seconds, float(spans[index]["end"]))
                if first:
                    start = max(start, aligned[first - 1].time_range.end_seconds)
                if stop < len(aligned):
                    end = min(end, aligned[stop].time_range.start_seconds)
                if end <= start:
                    continue
                retry = align_spans([dict(start=start, end=end, text=text)])
                if len(retry) != 1:
                    continue
                repaired = retry[0]
                if (_compact(repaired.text) != _compact(text)
                        or not TimeRange(start, end).contains(repaired.time_range)
                        or not _recovered_morpheme(repaired, lexical_range, boundary, right)):
                    continue
                replacements.append((first, stop, repaired))

        if not replacements and not proposals:
            return aligned
        result = list(aligned)
        # Existing lexical repairs take precedence. Discard both alternatives
        # if two proposals compete for the same window.
        occupied = {i for start, end, _ in replacements for i in range(start, end)}
        starts = {i for i, _ in proposals}
        for i, pair in proposals:
            if not ({i, i + 1} & occupied or {i - 1, i + 1} & starts):
                result[i:i + 2] = pair
                record(i, "accepted")
            else:
                record(i, "neighbor conflict")
        for first, stop, repaired in reversed(replacements):
            result[first:stop] = [repaired]
        return tuple(replace(segment, position=index) for index, segment in enumerate(result))

    def _load_dependency(self) -> Any:
        try:
            import whisperx
        except ImportError as error:
            raise WhisperXDependencyError() from error

        return whisperx

    def _load_model(self, whisperx: Any) -> tuple[Any, Any]:
        if self._align_model is None or self._metadata is None:
            self._align_model, self._metadata = whisperx.load_align_model(
                language_code=self.language_code,
                device=self.device,
            )

        return self._align_model, self._metadata

    def _alignment_span_groups(
        self, segments: Sequence[Segment],
    ) -> list[list[dict[str, object]]]:
        groups = []
        for index, segment in enumerate(segments):
            left = segments[index - 1].time_range.end_seconds if index else 0.0
            right = (segments[index + 1].time_range.start_seconds
                     if index + 1 < len(segments) else float("inf"))
            groups.append(_bounded_alignment_spans(segment, left, right))
        return groups

    def _to_domain_segments(self, external_segments: Any) -> tuple[Segment, ...]:
        segments: list[Segment] = []
        for external_segment in external_segments:
            text = str(_value(external_segment, "text", "")).strip()
            if not text:
                continue

            start_seconds = float(_value(external_segment, "start", 0.0))
            end_seconds = float(_value(external_segment, "end", start_seconds))
            words = tuple(
                word
                for word in (
                    self._to_domain_word(external_word)
                    for external_word in _value(external_segment, "words", ())
                )
                if word is not None
            )

            if words:
                start_seconds = min(start_seconds, words[0].time_range.start_seconds)
                end_seconds = max(end_seconds, words[-1].time_range.end_seconds)

            time_range = TimeRange(start_seconds, end_seconds)
            sentence = Sentence(
                text=text,
                time_range=time_range,
                words=words,
                asr_boundary_word_indexes=_text_boundary_word_indexes(text, words),
            )
            segments.append(
                Segment(
                    position=len(segments),
                    text=text,
                    time_range=time_range,
                    sentences=(sentence,),
                )
            )

        return tuple(segments)

    def _to_domain_word(self, external_word: Any) -> Word | None:
        text = str(_value(external_word, "word", "")).strip()
        start = _value(external_word, "start", None)
        end = _value(external_word, "end", None)
        if not text or start is None or end is None:
            return None

        confidence = _value(
            external_word,
            "score",
            _value(external_word, "probability", None),
        )
        return Word(
            text=text,
            time_range=TimeRange(float(start), float(end)),
            confidence=float(confidence) if confidence is not None else None,
        )


def _value(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)

    return getattr(source, key, default)


def _compact(text: str) -> str:
    return "".join(text.split())


def _unsupported_alignment(segment: Segment) -> bool:
    words = segment.sentences[0].words
    return not any(word.confidence is not None and word.confidence > 0 for word in words)


def _split_morpheme_range(
    text: str,
    boundary: int,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[int, int] | None:
    text = _compact(text)
    morphemes = analyzer.analyze(text)
    if "".join(item.surface for item in morphemes) != text:
        return None
    start = 0
    for item in morphemes:
        end = start + len(item.surface)
        if start < boundary < end and item.part_of_speech[:1] in {("名詞",), ("動詞",), ("形容詞",)}:
            return start, end
        start = end
    return None


def _recovered_morpheme(
    repaired: Segment, lexical_range: tuple[int, int], boundary: int, right: Segment,
) -> bool:
    words = repaired.sentences[0].words
    if not words or _compact("".join(word.text for word in words)) != _compact(repaired.text):
        return False
    start, end = lexical_range
    offset = 0
    lexical_words = []
    right_anchor = None
    for word in words:
        following = offset + len(_compact(word.text))
        if offset < end and following > start:
            lexical_words.append(word)
        if offset == boundary:
            right_anchor = word
        offset = following
    if not lexical_words or right_anchor is None or not all(
        word.confidence is not None and word.confidence > 0
        and word.time_range.duration_seconds > 0
        for word in lexical_words
    ):
        return False
    return (
        all(
            0 <= second.time_range.start_seconds - first.time_range.end_seconds <= _MAX_LEXICAL_RETRY_GAP_SECONDS
            for first, second in zip(lexical_words, lexical_words[1:])
        )
        and abs(right_anchor.time_range.start_seconds - right.time_range.start_seconds)
        <= _ALIGNMENT_WINDOW_CONTEXT_SECONDS
    )


def _bounded_alignment_spans(segment: Segment, left: float, right: float
                             ) -> list[dict[str, object]]:
    """Keep CTC from placing short speech on sounds in a long ASR gap.

    ASR times are approximate: include bounded onset context rather than
    clipping real speech at a late ASR onset. Only split when every source
    character is accounted for; reviewed text with stale/missing words stays
    on the existing whole-segment path.
    """
    fallback = [dict(start=segment.time_range.start_seconds,
                     end=segment.time_range.end_seconds, text=segment.text)]
    words = tuple(w for sentence in segment.sentences for w in sentence.words)
    if not words:
        return fallback
    cursor = 0
    offsets = []
    for word in words:
        while cursor < len(segment.text) and segment.text[cursor].isspace():
            cursor += 1
        if not word.text or not segment.text.startswith(word.text, cursor):
            return fallback
        offsets.append(cursor)
        cursor += len(word.text)
    if segment.text[cursor:].strip():
        return fallback
    cuts = [0] + [i for i in range(1, len(words))
                  if words[i].time_range.start_seconds
                  - words[i - 1].time_range.end_seconds >= _MIN_ALIGNMENT_SPLIT_GAP_SECONDS] + [len(words)]
    if len(cuts) == 2:
        return fallback
    result = []
    for first, stop in zip(cuts, cuts[1:]):
        lo = 0 if first == 0 else offsets[first]
        hi = len(segment.text) if stop == len(words) else offsets[stop]
        previous_end = words[first - 1].time_range.end_seconds if first else left
        next_start = words[stop].time_range.start_seconds if stop < len(words) else right
        start = max(0.0, previous_end, words[first].time_range.start_seconds - _ALIGNMENT_WINDOW_CONTEXT_SECONDS)
        end = min(next_start, words[stop - 1].time_range.end_seconds + 0.3)
        if end <= start:
            return fallback
        result.append(dict(start=start, end=end, text=segment.text[lo:hi]))
    return result


def _text_boundary_word_indexes(text: str, words: tuple[Word, ...]) -> tuple[int, ...]:
    boundary_offsets: set[int] = set()
    offset = 0
    for character in text:
        if character.isspace():
            if offset:
                boundary_offsets.add(offset)
        else:
            offset += 1

    indexes: list[int] = []
    word_offset = 0
    for index, word in enumerate(words[:-1], start=1):
        word_offset += len("".join(word.text.split()))
        if word_offset in boundary_offsets:
            indexes.append(index)
    return tuple(indexes)


__all__ = [
    "DEFAULT_WHISPERX_LANGUAGE",
    "PassthroughWhisperXAligner",
    "WhisperXAlignerAdapter",
    "WhisperXDependencyError",
]
