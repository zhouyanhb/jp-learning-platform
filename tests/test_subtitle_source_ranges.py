"""Subtitle source ranges and the sentence/cue concatenation invariant."""

from __future__ import annotations

from pathlib import Path

import pytest

from jp_learning_platform.domain import (
    Document,
    DocumentValidator,
    PipelineContext,
    Segment,
    Sentence,
    Subtitle,
    TimeRange,
    ValidationCode,
    Word,
    lexical_text,
    source_sentence_texts,
)
from jp_learning_platform.infrastructure import word_subtitle_builder
from jp_learning_platform.infrastructure.listening_json_writer import (
    CHAR_OFFSET_UNIT,
    LISTENING_JSON_SCHEMA_VERSION,
    ListeningJsonWriter,
)
from jp_learning_platform.infrastructure.pipeline_cache import (
    _subtitle_from_payload,
    _subtitle_payload,
)
from jp_learning_platform.infrastructure.subtitle_quality import (
    ConservativeSubtitleMerger,
    DomainSubtitleValidator,
    LocalReadabilityOptimizer,
)
from jp_learning_platform.infrastructure.word_subtitle_builder import (
    WordSubtitleBuilder,
)
from jp_learning_platform.workflow.readability_optimizer_stage import (
    ReadabilityOptimizationRequest,
)
from jp_learning_platform.workflow.subtitle_builder_stage import (
    SubtitleBuildRequest,
)
from jp_learning_platform.workflow.subtitle_display_normalization_stage import (
    SubtitleDisplayNormalizationStage,
)
from jp_learning_platform.workflow.subtitle_merger_stage import (
    SubtitleMergeRequest,
)
from jp_learning_platform.workflow.subtitle_validator_stage import (
    SubtitleValidationRequest,
)
from jp_learning_platform.workflow.subtitle_writer_stage import (
    SubtitleWriteRequest,
)

SOURCE = Path("lesson.mp3")
WORKDIR = Path("work")

LONG_TEXT = (
    "えー今年度は実務経験のある方の採用を大幅に増やす予定ですが"
    "応募者数がかなり多いのでしっかり選考してください"
)
LONG_WORDS = (
    "えー", "今年度は", "実務経験の", "ある方の", "採用を", "大幅に", "増やす",
    "予定ですが", "応募者数が", "かなり", "多いので", "しっかり", "選考して",
    "ください",
)


def tr(start: float, end: float) -> TimeRange:
    return TimeRange(start, end)


def sentence(text: str, start: float, end: float, **kwargs) -> Sentence:
    return Sentence(text=text, time_range=tr(start, end), **kwargs)


def segment(position: int, *sentences: Sentence) -> Segment:
    return Segment(
        position=position,
        text="".join(item.text for item in sentences),
        time_range=tr(sentences[0].time_range.start_seconds, sentences[-1].time_range.end_seconds),
        sentences=sentences,
    )


def cue(index, text, start, end, sentence_index=0, start_char=None, end_char=None):
    return Subtitle(
        index=index,
        text=text,
        time_range=tr(start, end),
        source_sentence_index=sentence_index,
        start_char=start_char,
        end_char=end_char,
    )


def validate(segments, subtitles):
    return DocumentValidator().validate(
        Document(source_path=SOURCE, segments=tuple(segments), subtitles=tuple(subtitles))
    )


def codes(result):
    return {issue.code for issue in result.issues}


def long_sentence(*, is_question: bool = False) -> Sentence:
    assert "".join(LONG_WORDS) == LONG_TEXT
    step = 0.65
    words = tuple(
        Word(text=text, time_range=tr(index * step, (index + 1) * step), confidence=0.95)
        for index, text in enumerate(LONG_WORDS)
    )
    return Sentence(
        text=LONG_TEXT,
        time_range=tr(0.0, len(LONG_WORDS) * step),
        words=words,
        is_question=is_question,
    )


class _NoMorphology:
    def analyze(self, text):
        return ()


class _NoSyntax:
    def analyze_dependencies(self, text):
        return ()


@pytest.fixture
def offline_builder(monkeypatch):
    """A builder that needs neither Sudachi nor GiNZA."""
    monkeypatch.setattr(
        word_subtitle_builder, "_independent_conjunction_spans", lambda text: ()
    )
    return WordSubtitleBuilder(analyzer=_NoMorphology(), syntax_analyzer=_NoSyntax())


def build(builder, segments):
    return builder.build(
        SubtitleBuildRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=tuple(segments),
        )
    ).subtitles


# --------------------------------------------------------------------- model


def test_subtitle_without_range_stays_valid():
    subtitle = Subtitle(index=1, text="こんにちは", time_range=tr(0, 1))
    assert subtitle.start_char is None and not subtitle.has_source_range


def test_subtitle_range_is_stored():
    subtitle = cue(1, "こんにちは", 0, 1, sentence_index=3, start_char=2, end_char=7)
    assert (subtitle.start_char, subtitle.end_char) == (2, 7)
    assert subtitle.has_source_range


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_char": 0},
        {"end_char": 3},
    ],
)
def test_range_must_be_set_together(kwargs):
    with pytest.raises(ValueError):
        cue(1, "あ", 0, 1, **kwargs)


def test_range_requires_source_sentence_index():
    with pytest.raises(ValueError):
        Subtitle(index=1, text="あ", time_range=tr(0, 1), start_char=0, end_char=1)


@pytest.mark.parametrize("start,end", [(3, 3), (4, 2), (-1, 2)])
def test_range_must_be_positive_and_ordered(start, end):
    with pytest.raises(ValueError):
        cue(1, "あ", 0, 1, start_char=start, end_char=end)


def test_range_rejects_non_integers():
    with pytest.raises(TypeError):
        cue(1, "あ", 0, 1, start_char=True, end_char=2)
    with pytest.raises(TypeError):
        cue(1, "あ", 0, 1, start_char=0, end_char="2")


# ------------------------------------------------------------------- helpers


def test_lexical_text_drops_space_punctuation_and_keeps_long_vowel_mark():
    assert lexical_text("それでは、 コーヒー を。？") == "それではコーヒーを"
    assert lexical_text("3.5") == "3.5"


def test_source_sentence_texts_counts_segments_without_sentences():
    bare = Segment(position=1, text="単独", time_range=tr(2, 3))
    full = segment(0, sentence("一文目。", 0, 1), sentence("二文目。", 1, 2))
    assert source_sentence_texts((full, bare)) == ("一文目。", "二文目。", "単独")


# ----------------------------------------------------------------- validator


TEXT = "今日は天気がいいですね。散歩に行きましょう。"


def two_sentence_segments():
    return (
        segment(0, sentence("今日は天気がいいですね。", 0, 3), sentence("散歩に行きましょう。", 3, 6)),
    )


def test_exact_tiling_is_valid():
    segments = two_sentence_segments()
    subtitles = (
        cue(1, "今日は天気が", 0, 1.5, 0, 0, 6),
        cue(2, "いいですね。", 1.5, 3, 0, 6, 12),
        cue(3, "散歩に行きましょう。", 3, 6, 1, 0, 10),
    )
    assert validate(segments, subtitles).is_valid


def test_display_text_may_differ_in_punctuation_and_whitespace_only():
    segments = (segment(0, sentence("それでは次に進みます", 0, 3)),)
    subtitles = (cue(1, "それでは、次に進みます。", 0, 3, 0, 0, 10),)
    assert validate(segments, subtitles).is_valid


def test_legacy_subtitles_without_ranges_are_not_checked():
    segments = two_sentence_segments()
    subtitles = (cue(1, "全然違う文章", 0, 3), cue(2, "別の文章", 3, 6, 1))
    document = Document(source_path=SOURCE, segments=segments, subtitles=subtitles)
    assert DocumentValidator(require_source_ranges=False).validate(document).is_valid
    assert not DocumentValidator().validate(document).is_valid


def test_changed_wording_is_a_text_mismatch():
    segments = (segment(0, sentence("今日は天気がいいです", 0, 3)),)
    subtitles = (cue(1, "今日は天気がよいです", 0, 3, 0, 0, 10),)
    assert codes(validate(segments, subtitles)) == {
        ValidationCode.SUBTITLE_SOURCE_TEXT_MISMATCH
    }


def test_gap_between_cues_is_a_coverage_error():
    segments = (segment(0, sentence("今日は天気がいいです", 0, 3)),)
    subtitles = (
        cue(1, "今日は天気", 0, 1.5, 0, 0, 5),
        cue(2, "いいです", 1.5, 3, 0, 6, 10),
    )
    result = validate(segments, subtitles)
    assert ValidationCode.SUBTITLE_SOURCE_COVERAGE in codes(result)


def test_overlapping_cues_are_a_coverage_error():
    segments = (segment(0, sentence("今日は天気がいいです", 0, 3)),)
    subtitles = (
        cue(1, "今日は天気が", 0, 1.5, 0, 0, 6),
        cue(2, "気がいいです", 1.5, 3, 0, 4, 10),
    )
    assert ValidationCode.SUBTITLE_SOURCE_COVERAGE in codes(validate(segments, subtitles))


def test_cues_that_stop_early_lose_the_end_of_the_sentence():
    segments = (segment(0, sentence("今日は天気がいいです", 0, 3)),)
    subtitles = (cue(1, "今日は天気", 0, 3, 0, 0, 5),)
    result = validate(segments, subtitles)
    assert codes(result) == {ValidationCode.SUBTITLE_SOURCE_COVERAGE}


def test_cues_that_do_not_start_at_zero_lose_the_start_of_the_sentence():
    segments = (segment(0, sentence("今日は天気がいいです", 0, 3)),)
    subtitles = (cue(1, "天気がいいです", 0, 3, 0, 3, 10),)
    assert ValidationCode.SUBTITLE_SOURCE_COVERAGE in codes(validate(segments, subtitles))


def test_range_beyond_the_sentence_is_out_of_bounds():
    segments = (segment(0, sentence("今日は", 0, 3)),)
    subtitles = (cue(1, "今日は", 0, 3, 0, 0, 99),)
    assert codes(validate(segments, subtitles)) == {
        ValidationCode.SUBTITLE_SOURCE_OUT_OF_BOUNDS
    }


def test_unknown_source_sentence_is_out_of_bounds():
    segments = (segment(0, sentence("今日は", 0, 3)),)
    subtitles = (cue(1, "今日は", 0, 3, 5, 0, 3),)
    assert ValidationCode.SUBTITLE_SOURCE_OUT_OF_BOUNDS in codes(
        validate(segments, subtitles)
    )


def test_sentence_without_any_cue_is_reported():
    segments = two_sentence_segments()
    subtitles = (cue(1, "今日は天気がいいですね。", 0, 3, 0, 0, 12),)
    result = validate(segments, subtitles)
    assert ValidationCode.SUBTITLE_SOURCE_COVERAGE in codes(result)
    assert any("no subtitles" in issue.message for issue in result.issues)


def test_mixing_ranged_and_unranged_cues_is_reported():
    segments = two_sentence_segments()
    subtitles = (
        cue(1, "今日は天気がいいですね。", 0, 3, 0, 0, 12),
        cue(2, "散歩に行きましょう。", 3, 6, 1),
    )
    assert ValidationCode.MISSING_SUBTITLE_SOURCE_RANGE in codes(
        validate(segments, subtitles)
    )


def test_cues_must_follow_sentence_order():
    segments = two_sentence_segments()
    subtitles = (
        cue(1, "散歩に行きましょう。", 0, 3, 1, 0, 10),
        cue(2, "今日は天気がいいですね。", 3, 6, 0, 0, 12),
    )
    assert ValidationCode.SUBTITLE_SOURCE_COVERAGE in codes(validate(segments, subtitles))


def test_segment_without_sentences_is_its_own_source():
    bare = Segment(position=0, text="単独の字幕", time_range=tr(0, 2))
    subtitles = (cue(1, "単独の字幕", 0, 2, 0, 0, 5),)
    assert validate((bare,), subtitles).is_valid


# -------------------------------------------------------------------- merger


def test_merger_unions_adjacent_ranges():
    subtitles = (
        cue(1, "今日は", 0, 1, 0, 0, 3),
        cue(2, "天気が", 1.1, 2, 0, 3, 6),
    )
    merged = ConservativeSubtitleMerger().merge(
        SubtitleMergeRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=(segment(0, sentence("今日は天気がいいです", 0, 3)),),
            subtitles=subtitles,
        )
    ).subtitles
    assert len(merged) == 1
    assert (merged[0].start_char, merged[0].end_char) == (0, 6)
    assert merged[0].text == "今日は天気が"


def _merge(subtitles):
    return ConservativeSubtitleMerger().merge(
        SubtitleMergeRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=(segment(0, sentence("今日は天気がいいです", 0, 3)),),
            subtitles=subtitles,
        )
    ).subtitles


def test_merger_never_joins_cues_that_do_not_touch():
    result = _merge(
        (cue(1, "今日は", 0, 1, 0, 0, 3), cue(2, "いいです", 1.1, 2, 0, 6, 10))
    )
    assert len(result) == 2


def test_merger_never_joins_ranged_with_unranged():
    result = _merge((cue(1, "今日は", 0, 1, 0, 0, 3), cue(2, "天気が", 1.1, 2, 0)))
    assert len(result) == 2


def test_merger_still_merges_legacy_cues():
    result = _merge((cue(1, "今日は", 0, 1, 0), cue(2, "天気が", 1.1, 2, 0)))
    assert len(result) == 1 and result[0].start_char is None


# ----------------------------------------------------------------- optimizer


def test_optimizer_keeps_ranges_and_stays_valid_after_adding_a_comma():
    segments = (segment(0, sentence("それでは次に進みます", 0, 3)),)
    subtitles = (cue(1, "それでは次に進みます", 0, 3, 0, 0, 10),)
    optimized = LocalReadabilityOptimizer().optimize(
        ReadabilityOptimizationRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=segments,
            subtitles=subtitles,
        )
    ).subtitles
    assert optimized[0].text == "それでは、次に進みます"
    assert (optimized[0].start_char, optimized[0].end_char) == (0, 10)
    assert validate(segments, optimized).is_valid


# ------------------------------------------------------------------- builder


def test_short_sentence_gets_a_whole_sentence_range(offline_builder):
    segments = (segment(0, sentence("こんにちは。", 0, 1), sentence("元気ですか？", 1.2, 2.5)),)
    cues = build(offline_builder, segments)
    assert [(c.source_sentence_index, c.start_char, c.end_char) for c in cues] == [
        (0, 0, 6),
        (1, 0, 6),
    ]
    assert validate(segments, cues).is_valid


def test_long_sentence_is_split_into_tiling_cues(offline_builder):
    sentence_ = long_sentence()
    segments = (segment(0, sentence_),)
    cues = build(offline_builder, segments)

    assert len(cues) >= 2
    assert cues[0].start_char == 0 and cues[-1].end_char == len(LONG_TEXT)
    for previous, current in zip(cues, cues[1:]):
        assert previous.end_char == current.start_char
    # The concatenation invariant itself.
    assert "".join(LONG_TEXT[c.start_char : c.end_char] for c in cues) == LONG_TEXT
    # At build time each cue is exactly its slice (modulo edge whitespace).
    for c in cues:
        assert LONG_TEXT[c.start_char : c.end_char].strip() == c.text
    assert validate(segments, cues).is_valid


def test_display_parts_keeps_its_two_item_contract(offline_builder):
    """Existing callers unpack ``(text, time_range)``; ranges live in _display_cues."""
    sentence_ = long_sentence()
    parts = offline_builder._display_parts(sentence_)
    cues = offline_builder._display_cues(sentence_)

    assert all(len(part) == 2 for part in parts)
    assert [part[0] for part in parts] == [cue[0] for cue in cues]
    assert [part[1] for part in parts] == [cue[1] for cue in cues]
    assert "".join(text for text, _ in parts) == LONG_TEXT


def test_segment_without_sentences_is_built_and_validates(offline_builder):
    bare = Segment(position=0, text="はい", time_range=tr(0, 1))
    cues = build(offline_builder, (bare,))
    assert (cues[0].source_sentence_index, cues[0].start_char, cues[0].end_char) == (0, 0, 2)
    assert validate((bare,), cues).is_valid


@pytest.mark.parametrize("is_question", [False, True])
def test_full_downstream_chain_preserves_the_invariant(offline_builder, is_question):
    segments = (
        segment(0, sentence("こんにちは。", 0, 0.8)),
        segment(1, long_sentence(is_question=is_question)),
    )
    # Second segment starts after the first one.
    shifted = Segment(
        position=1,
        text=segments[1].text,
        time_range=tr(1, 1 + segments[1].time_range.end_seconds),
        sentences=(
            Sentence(
                text=LONG_TEXT,
                time_range=tr(1, 1 + segments[1].time_range.end_seconds),
                words=tuple(
                    Word(
                        text=word.text,
                        time_range=tr(
                            word.time_range.start_seconds + 1,
                            word.time_range.end_seconds + 1,
                        ),
                        confidence=word.confidence,
                    )
                    for word in segments[1].sentences[0].words
                ),
                is_question=is_question,
            ),
        ),
    )
    segments = (segments[0], shifted)

    cues = build(offline_builder, segments)
    context = PipelineContext(
        run_id="run",
        document=Document(source_path=SOURCE, segments=segments, subtitles=cues),
        working_directory=WORKDIR,
    )
    cues = SubtitleDisplayNormalizationStage().run(context).context.document.subtitles
    cues = _merge_with(segments, cues)
    cues = LocalReadabilityOptimizer().optimize(
        ReadabilityOptimizationRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=segments,
            subtitles=cues,
        )
    ).subtitles

    validation = DomainSubtitleValidator().validate(
        SubtitleValidationRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=segments,
            subtitles=cues,
        )
    )
    assert validation.result.is_valid, validation.result.issues
    for index, text in enumerate(source_sentence_texts(segments)):
        mine = [c for c in cues if c.source_sentence_index == index]
        assert "".join(text[c.start_char : c.end_char] for c in mine) == text
    if is_question:
        assert cues[-1].text.rstrip("」』）)").endswith("？")


def _merge_with(segments, cues):
    return ConservativeSubtitleMerger().merge(
        SubtitleMergeRequest(
            source_path=SOURCE,
            working_directory=WORKDIR,
            run_id="run",
            segments=segments,
            subtitles=cues,
        )
    ).subtitles


# ----------------------------------------------------------- serialization


def _write_request(segments, subtitles):
    return SubtitleWriteRequest(
        source_path=SOURCE,
        working_directory=WORKDIR,
        run_id="run",
        segments=tuple(segments),
        subtitles=tuple(subtitles),
    )


def test_json_schema_1_6_exposes_ranges_and_sentence_numbers(tmp_path):
    bare = Segment(position=2, text="単独", time_range=tr(6, 7))
    segments = (
        segment(0, sentence("今日は天気がいいですね。", 0, 3), sentence("散歩に行きましょう。", 3, 6)),
        Segment(position=1, text="間", time_range=tr(6, 6.5)),
        bare,
    )
    # 4 source sentences are addressable: two, one synthetic ("間"), one synthetic ("単独").
    subtitles = (
        cue(1, "今日は天気がいいですね。", 0, 3, 0, 0, 12),
        cue(2, "散歩に行きましょう。", 3, 6, 1, 0, 10),
        cue(3, "間", 6, 6.5, 2, 0, 1),
        cue(4, "単独", 6.5, 7, 3, 0, 2),
    )
    writer = ListeningJsonWriter(output_directory=tmp_path)
    payload = writer._payload(_write_request(segments, subtitles), tmp_path / "x.json")

    assert LISTENING_JSON_SCHEMA_VERSION == "1.8"
    assert payload["schema_version"] == "1.8"
    assert payload["char_offset_unit"] == CHAR_OFFSET_UNIT == "unicode_code_point"
    assert [s["index"] for s in payload["segments"][0]["sentences"]] == [0, 1]
    assert payload["segments"][1]["sentences"][0]["index"] == 2
    assert payload["segments"][1]["sentences"][0]["text"] == "間"
    assert payload["segments"][2]["sentences"][0]["index"] == 3
    assert payload["segments"][2]["sentences"][0]["text"] == "単独"
    sources = {s["index"]: s["text"] for seg in payload["segments"] for s in seg["sentences"]}
    assert all(sources[c["source_sentence_index"]][c["start_char"]:c["end_char"]] == c["text"]
               for c in payload["subtitles"])
    assert payload["subtitles"][1]["source_sentence_index"] == 1
    assert (payload["subtitles"][1]["start_char"], payload["subtitles"][1]["end_char"]) == (0, 10)
    assert payload["subtitles"][2]["source_sentence_index"] == 2
    assert payload["subtitles"][3]["source_sentence_index"] == 3


def test_json_payload_is_null_for_legacy_cues(tmp_path):
    segments = (segment(0, sentence("今日は", 0, 1)),)
    subtitles = (cue(1, "今日は", 0, 1, 0),)
    payload = ListeningJsonWriter(output_directory=tmp_path)._payload(
        _write_request(segments, subtitles), tmp_path / "x.json"
    )
    assert payload["subtitles"][0]["start_char"] is None
    assert payload["subtitles"][0]["end_char"] is None


def test_json_file_round_trips(tmp_path):
    import json

    segments = (segment(0, sentence("今日は", 0, 1)),)
    subtitles = (cue(1, "今日は", 0, 1, 0, 0, 3),)
    write = ListeningJsonWriter(output_directory=tmp_path).write(
        _write_request(segments, subtitles)
    )
    data = json.loads(write.output_path.read_text(encoding="utf-8"))
    assert data["subtitles"][0]["end_char"] == 3


def test_cache_payload_round_trips_ranges():
    original = cue(4, "天気が", 1, 2, 7, 3, 6)
    assert _subtitle_from_payload(_subtitle_payload(original)) == original


def test_cache_payload_written_before_ranges_still_loads():
    legacy = {
        "index": 1,
        "text": "今日は",
        "time_range": {"start_seconds": 0.0, "end_seconds": 1.0},
        "source_sentence_index": 0,
    }
    loaded = _subtitle_from_payload(legacy)
    assert loaded.start_char is None and loaded.end_char is None


@pytest.mark.parametrize('missing_cues', [False, True])
def test_strict_validator_rejects_complete_metadata_or_cue_loss(missing_cues):
    from dataclasses import replace
    segments = (segment(0, sentence('はい', 0, 1)),)
    tracked = cue(1, 'はい', 0, 1, 0, 0, 2)
    subtitles = () if missing_cues else (replace(tracked, start_char=None, end_char=None),)
    result = validate(segments, subtitles)
    assert not result.is_valid
    expected = (ValidationCode.SUBTITLE_SOURCE_COVERAGE if missing_cues
                else ValidationCode.MISSING_SUBTITLE_SOURCE_RANGE)
    assert expected in codes(result)


def test_default_validator_stage_fails_when_every_range_is_lost():
    from jp_learning_platform.workflow.subtitle_validator_stage import (
        SubtitleValidatorStage, SubtitleValidationFailedError,
    )
    context = PipelineContext(
        run_id='strict', working_directory=Path('work'),
        document=Document(SOURCE, (segment(0, sentence('はい', 0, 1)),),
                          (cue(1, 'はい', 0, 1),)),
    )
    with pytest.raises(SubtitleValidationFailedError) as error:
        SubtitleValidatorStage(DomainSubtitleValidator()).run(context)
    assert any(i.code is ValidationCode.MISSING_SUBTITLE_SOURCE_RANGE for i in error.value.issues)


@pytest.mark.parametrize(('source', 'changed'), [
    ('値段は3.5円です', '値段は35円です'),
    ('1,000円', '1000円'),
    ('-3度', '3度'),
    ('3/5', '35'),
    ('10:30', '1030'),
    ("don't", 'dont'),
    ('well-known', 'wellknown'),
    ('example.com', 'examplecom'),
    ('👩\u200d💻', '👩💻'),
    ('文字\u200b列', '文字列'),
])
def test_significant_punctuation_and_format_character_loss_is_rejected(source, changed):
    segments = (segment(0, sentence(source, 0, 1)),)
    result = validate(segments, (cue(1, changed, 0, 1, 0, 0, len(source)),))
    assert ValidationCode.SUBTITLE_SOURCE_TEXT_MISMATCH in codes(result)


@pytest.mark.parametrize('text', ['3.5円', '1,000円', '-3度', 'example.com', "don't"])
def test_optimizer_keeps_meaningful_punctuation(text):
    segments = (segment(0, sentence(text, 0, 1)),)
    subtitles = (cue(1, text, 0, 1, 0, 0, len(text)),)
    request = ReadabilityOptimizationRequest(SOURCE, Path('work'), 'test', segments, subtitles)
    optimized = LocalReadabilityOptimizer().optimize(request).subtitles
    assert optimized[0].text == text
    assert validate(segments, optimized).is_valid


def test_ranges_use_code_points_and_preserve_source_whitespace():
    text = '😀 日本語。'
    segments = (segment(0, sentence(text, 0, 1)),)
    subtitles = (cue(1, '😀', 0, .5, 0, 0, 2),
                 cue(2, '日本語。', .5, 1, 0, 2, len(text)))
    assert validate(segments, subtitles).is_valid
    assert ''.join(text[c.start_char:c.end_char] for c in subtitles) == text


@pytest.mark.parametrize('bad_offset', [True, .5, '0'])
def test_cache_does_not_coerce_corrupt_source_offsets(bad_offset):
    payload = _subtitle_payload(cue(1, 'はい', 0, 1, 0, 0, 2))
    payload['start_char'] = bad_offset
    with pytest.raises(TypeError):
        _subtitle_from_payload(payload)


def test_legacy_mode_still_rejects_partial_source_tracking():
    segments = (segment(0, sentence('はい', 0, 1)),)
    subtitles = (cue(1, 'は', 0, .5, 0, 0, 1), cue(2, 'い', .5, 1))
    document = Document(SOURCE, segments, subtitles)
    assert ValidationCode.MISSING_SUBTITLE_SOURCE_RANGE in codes(
        DocumentValidator(require_source_ranges=False).validate(document))
