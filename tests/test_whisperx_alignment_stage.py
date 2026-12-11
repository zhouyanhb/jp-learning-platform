from __future__ import annotations

from dataclasses import FrozenInstanceError, dataclass
from pathlib import Path

import pytest

from jp_learning_platform.domain import (
    Document,
    PipelineContext,
    Segment,
    Sentence,
    Subtitle,
    TimeRange,
    Word,
)
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from jp_learning_platform.workflow import (
    InvalidWhisperXAlignerError,
    InvalidWhisperXAlignmentError,
    MissingWhisperSegmentsError,
    StageResult,
    WhisperXAlignment,
    WhisperXAlignmentRequest,
    WhisperXAlignmentStage,
)


@dataclass(slots=True)
class FakeAligner:
    alignment: WhisperXAlignment
    requests: list[WhisperXAlignmentRequest]

    def align(self, request: WhisperXAlignmentRequest) -> WhisperXAlignment:
        self.requests.append(request)
        return self.alignment


@dataclass(frozen=True, slots=True)
class InvalidAlignmentAligner:
    def align(self, request: WhisperXAlignmentRequest) -> object:
        return request


def _raw_segment() -> Segment:
    return Segment(
        position=0,
        text="日本語です",
        time_range=TimeRange(start_seconds=0.0, end_seconds=2.0),
    )


def _aligned_segment() -> Segment:
    words = (
        Word(
            text="日本語",
            time_range=TimeRange(start_seconds=0.0, end_seconds=0.9),
            confidence=0.95,
        ),
        Word(
            text="です",
            time_range=TimeRange(start_seconds=1.0, end_seconds=1.8),
            confidence=0.92,
        ),
    )
    sentence = Sentence(
        text="日本語です",
        time_range=TimeRange(start_seconds=0.0, end_seconds=2.0),
        words=words,
    )
    return Segment(
        position=0,
        text="日本語です",
        time_range=TimeRange(start_seconds=0.0, end_seconds=2.0),
        sentences=(sentence,),
    )


def _context(source_path: Path, segments: tuple[Segment, ...]) -> PipelineContext:
    return PipelineContext(
        run_id="run-001",
        document=Document(source_path=source_path, segments=segments),
        working_directory=source_path.parent / "work",
    )


def test_whisperx_alignment_stage_aligns_existing_segments(tmp_path: Path) -> None:
    source_path = tmp_path / "input.wav"
    raw_segment = _raw_segment()
    aligned_segment = _aligned_segment()
    aligner = FakeAligner(
        alignment=WhisperXAlignment(
            source_path=source_path,
            segments=(aligned_segment,),
        ),
        requests=[],
    )

    result = WhisperXAlignmentStage(aligner=aligner).run(
        _context(source_path, (raw_segment,))
    )

    assert isinstance(result, StageResult)
    assert result.stage_name == "whisperx-alignment"
    assert aligner.requests == [
        WhisperXAlignmentRequest(
            source_path=source_path,
            working_directory=tmp_path / "work",
            run_id="run-001",
            segments=(raw_segment,),
        )
    ]
    assert result.context.document.source_path == source_path
    assert result.context.document.segments == (aligned_segment,)
    assert result.context.run_id == "run-001"
    assert result.context.working_directory == tmp_path / "work"


def test_whisperx_alignment_stage_preserves_subtitles(tmp_path: Path) -> None:
    source_path = tmp_path / "input.wav"
    subtitle = Subtitle(
        index=1,
        text="字幕",
        time_range=TimeRange(start_seconds=0.0, end_seconds=2.0),
    )
    context = PipelineContext(
        run_id="run-001",
        document=Document(
            source_path=source_path,
            segments=(_raw_segment(),),
            subtitles=(subtitle,),
        ),
        working_directory=tmp_path / "work",
    )
    aligner = FakeAligner(
        alignment=WhisperXAlignment(
            source_path=source_path,
            segments=(_aligned_segment(),),
        ),
        requests=[],
    )

    result = WhisperXAlignmentStage(aligner=aligner).run(context)

    assert result.context.document.subtitles == (subtitle,)


def test_whisperx_alignment_stage_accepts_custom_stage_name(tmp_path: Path) -> None:
    source_path = tmp_path / "input.wav"
    aligner = FakeAligner(
        alignment=WhisperXAlignment(
            source_path=source_path,
            segments=(_aligned_segment(),),
        ),
        requests=[],
    )
    stage = WhisperXAlignmentStage(aligner=aligner, name="  whisperx  ")

    result = stage.run(_context(source_path, (_raw_segment(),)))

    assert stage.name == "whisperx"
    assert result.stage_name == "whisperx"


def test_whisperx_alignment_stage_rejects_missing_segments(tmp_path: Path) -> None:
    source_path = tmp_path / "input.wav"
    aligner = FakeAligner(
        alignment=WhisperXAlignment(
            source_path=source_path,
            segments=(_aligned_segment(),),
        ),
        requests=[],
    )
    stage = WhisperXAlignmentStage(aligner=aligner)

    with pytest.raises(MissingWhisperSegmentsError):
        stage.run(_context(source_path, ()))

    assert aligner.requests == []


def test_whisperx_alignment_stage_rejects_invalid_aligner() -> None:
    with pytest.raises(InvalidWhisperXAlignerError):
        WhisperXAlignmentStage(aligner=object())


def test_whisperx_alignment_stage_rejects_invalid_alignment_return(
    tmp_path: Path,
) -> None:
    stage = WhisperXAlignmentStage(aligner=InvalidAlignmentAligner())

    with pytest.raises(InvalidWhisperXAlignmentError, match="WhisperXAlignment"):
        stage.run(_context(tmp_path / "input.wav", (_raw_segment(),)))


def test_whisperx_alignment_stage_rejects_mismatched_source_path(
    tmp_path: Path,
) -> None:
    aligner = FakeAligner(
        alignment=WhisperXAlignment(
            source_path=tmp_path / "other.wav",
            segments=(_aligned_segment(),),
        ),
        requests=[],
    )
    stage = WhisperXAlignmentStage(aligner=aligner)

    with pytest.raises(InvalidWhisperXAlignmentError, match="source path"):
        stage.run(_context(tmp_path / "input.wav", (_raw_segment(),)))


def test_whisperx_alignment_requires_segments() -> None:
    with pytest.raises(ValueError, match="segments"):
        WhisperXAlignment(source_path=Path("input.wav"), segments=())


def test_whisperx_alignment_is_immutable() -> None:
    alignment = WhisperXAlignment(
        source_path=Path("input.wav"),
        segments=(_aligned_segment(),),
    )

    with pytest.raises(FrozenInstanceError):
        alignment.segments = ()


def test_whisperx_adapter_ignores_external_speaker_labels() -> None:
    adapter = WhisperXAlignerAdapter(device="cpu")

    assert adapter.requires_normalized_audio is False

    segments = adapter._to_domain_segments(
        (
            {
                "text": "そう",
                "start": 0.0,
                "end": 0.4,
                "speaker": "speaker-1",
                "words": (
                    {
                        "word": "そう",
                        "start": 0.0,
                        "end": 0.4,
                        "speaker": "speaker-1",
                    },
                ),
            },
            {
                "text": "はい",
                "start": 0.5,
                "end": 0.9,
                "speaker": "speaker-2",
                "words": (
                    {
                        "word": "はい",
                        "start": 0.5,
                        "end": 0.9,
                        "speaker": "speaker-2",
                    },
                ),
            },
        )
    )

    assert tuple(segment.text for segment in segments) == ("そう", "はい")


def test_whisperx_adapter_records_text_boundaries_as_word_indexes() -> None:
    segments = WhisperXAlignerAdapter(device="cpu")._to_domain_segments(
        ({
            "text": "どうですか そうです",
            "start": 0.0,
            "end": 1.0,
            "words": tuple(
                {"word": text, "start": index / 5, "end": (index + 1) / 5}
                for index, text in enumerate(("どう", "です", "か", "そう", "です"))
            ),
        },)
    )

    assert segments[0].sentences[0].asr_boundary_word_indexes == (3,)


def test_alignment_bounds_isolate_speech_across_long_non_speech_gaps():
    from jp_learning_platform.infrastructure.whisperx_aligner import _bounded_alignment_spans
    words = (Word('うん', TimeRange(10.4, 10.8)),
             Word('次です', TimeRange(15.0, 16.0)))
    segment = Segment(0, 'うん 次です', TimeRange(10.4, 16.0),
                      (Sentence('うん 次です', TimeRange(10.4, 16.0), words=words),))
    spans = _bounded_alignment_spans(segment, 9.8, 17.0)
    assert ''.join(s['text'] for s in spans) == segment.text
    assert spans[0]['start'] == 9.9
    assert spans[0]['end'] == pytest.approx(11.1)
    assert spans[1]['start'] == 14.5
    assert spans[1]['end'] == pytest.approx(16.3)
    assert spans[0]['end'] < spans[1]['start']


def test_alignment_bounds_preserve_unknown_text_and_continuous_speech():
    from jp_learning_platform.infrastructure.whisperx_aligner import _bounded_alignment_spans
    from dataclasses import replace
    segment = _aligned_segment()
    assert len(_bounded_alignment_spans(segment, 0, 10)) == 1
    changed = replace(segment, text='修正済みの文章')
    assert _bounded_alignment_spans(changed, 0, 10) == [
        dict(start=0.0, end=2.0, text=changed.text)]


def test_alignment_bounds_do_not_cross_neighboring_speech():
    from jp_learning_platform.infrastructure.whisperx_aligner import _bounded_alignment_spans
    words = (Word('了解', TimeRange(10, 10.4)), Word('次', TimeRange(13, 13.4)))
    s = Segment(0, '了解次', TimeRange(10, 13.4),
                (Sentence('了解次', TimeRange(10, 13.4), words=words),))
    spans = _bounded_alignment_spans(s, 9.9, 13.5)
    assert spans[0]['start'] == 9.9
    assert spans[-1]['end'] == 13.5


@pytest.mark.parametrize(
    ("prefix", "suffix", "left_score", "retry_times", "expected_retry", "expected_join"),
    [
        ("試", "験", 0.0, (7.00, 7.18, 7.38), True, True),
        ("試", "験", 0.0, (2.05, 2.18, 7.38), True, False),
        ("試", "験", 0.0, (7.00, 7.18, 8.40), True, False),
        ("試", "験", 0.9, (7.00, 7.18, 7.38), False, False),
        ("はい", "次", 0.0, (7.00, 7.18, 7.38), False, False),
    ],
)
def test_alignment_retries_only_unsupported_fragments_inside_a_lexical_unit(
    monkeypatch, tmp_path, prefix, suffix, left_score, retry_times,
    expected_retry, expected_join,
):
    from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter

    def source_segment(position, text, words):
        time = TimeRange(words[0].time_range.start_seconds, words[-1].time_range.end_seconds)
        return Segment(position, text, time, (Sentence(text, time, words),))

    def aligned_piece(text, words):
        return {
            "text": text,
            "start": words[0][1],
            "end": words[-1][2],
            "words": [
                {"word": surface, "start": start, "end": end, "score": score}
                for surface, start, end, score in words
            ],
        }

    before = source_segment(0, "前です", (Word("前です", TimeRange(1.0, 1.7)),))
    middle = source_segment(1, prefix + suffix, (
        Word(prefix, TimeRange(2.0, 2.2)), Word(suffix, TimeRange(7.2, 7.8)),
    ))
    after = source_segment(2, "後です", (Word("後です", TimeRange(8.1, 8.8)),))

    class FakeWhisperX:
        calls = []

        def load_audio(self, _):
            return None

        def align(self, spans, *_):
            self.calls.append(spans)
            if len(self.calls) == 1:
                assert [item["text"] for item in spans] == ["前です", prefix, suffix, "後です"]
                return {"segments": [
                    aligned_piece("前です", [("前です", 1.0, 1.7, .9)]),
                    aligned_piece(prefix, [(prefix, 2.0, 2.02, left_score)]),
                    aligned_piece(suffix, [(suffix, 7.2, 7.5, .9)]),
                    aligned_piece("後です", [("後です", 8.1, 8.8, .9)]),
                ]}
            assert spans == [{"text": prefix + suffix, "start": 2.0, "end": 7.8}]
            start, join, end = retry_times
            return {"segments": [aligned_piece(prefix + suffix, [
                (prefix, start, min(join, start + .18), .9),
                (suffix, 7.2 if end - join > 1 else join, end, .9),
            ])]}

    dependency = FakeWhisperX()
    monkeypatch.setattr(WhisperXAlignerAdapter, "_load_dependency", lambda _: dependency)
    monkeypatch.setattr(WhisperXAlignerAdapter, "_load_model", lambda *_: (None, None))
    adapter = WhisperXAlignerAdapter(device="cpu")
    result = adapter.align(WhisperXAlignmentRequest(
        tmp_path / "input.wav", tmp_path, "gap", (before, middle, after),
    ))
    assert len(dependency.calls) == 1 + expected_retry
    expected_middle = [prefix + suffix] if expected_join else [prefix, suffix]
    assert [s.text for s in result.segments] == ["前です", *expected_middle, "後です"]
    assert result.segments[0].time_range == before.time_range
    assert result.segments[-1].time_range == after.time_range
