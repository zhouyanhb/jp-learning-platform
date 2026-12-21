from __future__ import annotations

from pathlib import Path

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseMorpheme,
    JapaneseSentenceBoundaryResolver,
    SudachiMorphologicalAnalyzer,
)
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    _has_morpheme_boundary_at,
    _is_complete_clause,
    _numbering_candidate,
    _is_valid_prefix_partition,
)
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest


def _word(text: str, start: float, end: float) -> Word:
    return Word(text=text, time_range=TimeRange(start, end))


def _segment(words: tuple[Word, ...], text: str | None = None) -> Segment:
    sentence_text = text or "".join(word.text for word in words)
    sentence = Sentence(
        text=sentence_text,
        time_range=TimeRange(words[0].time_range.start_seconds, words[-1].time_range.end_seconds),
        words=words,
    )
    return Segment(
        position=0,
        text=sentence.text,
        time_range=sentence.time_range,
        sentences=(sentence,),
    )


def _request(segment: Segment) -> SentenceBoundaryResolutionRequest:
    return SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(segment,),
    )


@pytest.mark.parametrize(("reference", "has_asr_edge", "expect_cut"), [
    ("女：はい。\n男：じゃあ、さっきのところだけ調整してくれる？", True, True),
    ("F：はい。\nM：じゃあ、さっきのところだけ調整してくれる？", True, True),
    ("女：はい、じゃあ、さっきのところだけ調整してくれる？", True, False),
    ("女：はい。\n女：じゃあ、さっきのところだけ調整してくれる？", True, False),
    ("女：はい。\nじゃあ、さっきのところだけ調整してくれる？", True, False),
    ("女：はい。\n男：じゃあ、明日のところだけ調整してくれる？", True, False),
    ("女：はい。\n男：じゃあ、さっきのところだけ確認してくれる？", True, False),
    ("女：はい。\n男：じゃあ、さっきのところだけ調整してくれる？\n"
     "女：はい、じゃあ、さっきのところだけ調整してくれる？", True, False),
    ("女：はい。\n男：じゃあ、さっきのところだけ調整してくれる？", False, False),
    (None, True, False),
])
def test_reference_speaker_handoff_requires_unique_labelled_change(reference, has_asr_edge, expect_cut):
    from dataclasses import replace

    right = "じゃあさっきのところだけ調整してくれる"
    words = (_word("は", 0., .04), _word("い", .04, .624), _word(right, .624, 3.12))
    segment = _segment(words)
    if has_asr_edge:
        segment = replace(segment, sentences=(replace(segment.sentences[0], asr_boundary_word_indexes=(2,)),))
    resolver = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer(), speaker_reference_text=reference,
    )
    result = resolver.resolve(_request(segment))
    sentences = [item for current in result.segments for item in current.sentences]

    assert [item.text for item in sentences] == (["はい", right] if expect_cut else ["はい" + right])
    assert tuple(word for item in sentences for word in item.words) == words
    assert any(item.reason == "reference_speaker_handoff" for item in result.decisions) is expect_cut


@pytest.mark.parametrize(("has_asr_edge", "quiet_start", "has_rise", "expect_cut"), [
    (True, 1.1, True, True),
    (True, 1.1, False, False),
    (True, None, True, False),
    (False, 1.1, True, False),
])
def test_acoustic_request_requires_original_edge_and_rise_at_attributive_conflict(
    tmp_path, monkeypatch, has_asr_edge, quiet_start, has_rise, expect_cut,
):
    from dataclasses import replace

    from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as module

    left = "資料を確認してくれる"
    right = "担当者にはあとでこちらから連絡します"
    segment = _segment((_word(left[:-1], 0., 1.), _word("る", 1., 1.7), _word(right, 1.7, 3.)))
    sentence = replace(segment.sentences[0], asr_boundary_word_indexes=(2,) if has_asr_edge else ())
    segment = replace(segment, sentences=(sentence,))
    source = tmp_path / "sample.wav"
    source.touch()
    monkeypatch.setattr(module, "request_pause", lambda *_: quiet_start)
    monkeypatch.setattr(module, "has_terminal_rise", lambda *_: has_rise)

    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())
    result = resolver.resolve(replace(_request(segment), source_path=source))

    texts = [s.text for seg in result.segments for s in seg.sentences]
    assert texts == ([left, right] if expect_cut else [left + right])
    assert any(d.reason == "acoustic_request_boundary" for d in result.decisions) is expect_cut


@pytest.mark.parametrize(("left", "right", "continuation", "expected"), [
    ("二人で行ってきてくれる", "展示会は四日間で", "えっと、木曜日は招待者のみに公開。", True),
    ("3人で向かってくれる", "研修は2日間で", "初日は説明会があります。", True),
    ("二人で行ってから確認してくれる", "研修は2日間で", "初日は説明会があります。", False),
    ("資料を確認してくれる", "担当者にはあとで連絡します", "初日は説明会があります。", False),
    ("二人で行ってきてくれる", "展示会は四日間で", "はい。木曜日は公開します。", False),
])
def test_request_followed_by_schedule_requires_a_group_and_linked_time_topic(left, right, continuation, expected):
    from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as module

    analyzer = SudachiMorphologicalAnalyzer()
    assert module._has_schedule_after_group_request(
        analyzer.analyze(left), right, analyzer.analyze(right), continuation, analyzer,
    ) is expected


def _sentence_segment(
    position: int,
    text: str,
    start: float,
    end: float,
) -> Segment:
    word = Word(
        text=text,
        time_range=TimeRange(start, end),
    )
    sentence = Sentence(
        text=text,
        time_range=word.time_range,
        words=(word,),
    )
    return Segment(
        position=position,
        text=text,
        time_range=sentence.time_range,
        sentences=(sentence,),
    )


class _MorphologicalAnalyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        if text.endswith("そうしよう"):
            return (
                JapaneseMorpheme("そう", ("副詞", "*", "*")),
                JapaneseMorpheme(
                    "しよう",
                    ("動詞", "非自立可能", "*"),
                    dictionary_form="する",
                    conjugation_form="意志推量形",
                ),
            )
        if text.endswith("そう"):
            return (JapaneseMorpheme("そう", ("副詞", "*", "*")),)
        if text == "しよう":
            return (
                JapaneseMorpheme(
                    "しよう",
                    ("動詞", "非自立可能", "*"),
                    dictionary_form="する",
                    conjugation_form="意志推量形",
                ),
            )
        return (JapaneseMorpheme(text, ("名詞", "普通名詞", "一般")),)


class _CaseContinuationAnalyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        if text == "宿題":
            return (JapaneseMorpheme("宿題", ("名詞", "普通名詞", "一般")),)
        if text == "を確認しますか":
            return (
                JapaneseMorpheme("を", ("助詞", "格助詞", "*")),
                JapaneseMorpheme("確認します", ("動詞", "一般", "*")),
                JapaneseMorpheme("か", ("助詞", "終助詞", "*")),
            )
        if text == "宿題を確認しますか":
            return (
                JapaneseMorpheme("宿題", ("名詞", "普通名詞", "一般")),
                JapaneseMorpheme("を", ("助詞", "格助詞", "*")),
                JapaneseMorpheme("確認します", ("動詞", "一般", "*")),
                JapaneseMorpheme("か", ("助詞", "終助詞", "*")),
            )
        return (JapaneseMorpheme(text, ("名詞", "普通名詞", "一般")),)


class _AuxiliaryContinuationAnalyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        if text == "思うん":
            return (
                JapaneseMorpheme("思う", ("動詞", "一般", "*")),
                JapaneseMorpheme(
                    "ん",
                    ("助動詞", "*", "*"),
                    conjugation_form="終止形-撥音便",
                ),
            )
        if text == "思うんです":
            return (
                JapaneseMorpheme("思う", ("動詞", "一般", "*")),
                JapaneseMorpheme("ん", ("助動詞", "*", "*")),
                JapaneseMorpheme("です", ("助動詞", "*", "*")),
            )
        return (JapaneseMorpheme(text, ("助動詞", "*", "*")),)


class _IndependentInterjectionAnalyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        if text.startswith("そう"):
            return (
                JapaneseMorpheme("そう", ("副詞", "*", "*")),
                JapaneseMorpheme("です", ("助動詞", "*", "*")),
                JapaneseMorpheme("ね", ("助詞", "終助詞", "*")),
            )
        if text.startswith("ねえ"):
            return (
                JapaneseMorpheme("ねえ", ("感動詞", "一般", "*")),
                JapaneseMorpheme("次", ("名詞", "普通名詞", "一般")),
            )
        if text.endswith("ねねえ"):
            return (
                JapaneseMorpheme("終わります", ("動詞", "一般", "*")),
                JapaneseMorpheme("ね", ("助詞", "終助詞", "*")),
                JapaneseMorpheme("ね", ("助詞", "終助詞", "*")),
                JapaneseMorpheme("え", ("感動詞", "一般", "*")),
            )
        return (JapaneseMorpheme(text, ("動詞", "一般", "*")),)
def test_sentence_boundary_resolver_splits_pause_after_sentence_final_expression() -> None:
    words = (
        _word("これ", 4.2, 4.46),
        _word("から", 4.46, 5.1),
        _word("音", 5.1, 5.4),
        _word("を", 5.4, 5.58),
        _word("聞い", 5.58, 5.81),
        _word("て", 5.81, 5.92),
        _word("ください", 5.92, 6.16),
        _word("音", 6.81, 7.67),
        _word("が", 7.93, 8.09),
        _word("よく", 8.09, 8.45),
        _word("聞こえ", 8.45, 8.75),
        _word("ない", 8.75, 8.99),
        _word("とき", 8.99, 9.07),
        _word("は", 9.07, 9.23),
        _word("手", 9.95, 10.13),
        _word("を", 10.13, 10.23),
        _word("挙げ", 10.23, 10.47),
        _word("て", 10.47, 10.59),
        _word("ください", 10.59, 10.79),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(
        _request(
            _segment(
                words,
                text="これから音を聞いてください 音がよく聞こえないときは手を挙げてください",
            )
        )
    )

    sentences = result.segments[0].sentences
    assert tuple(sentence.text for sentence in sentences) == (
        "これから音を聞いてください",
        "音がよく聞こえないときは手を挙げてください",
    )
    assert len(result.decisions) == 1
    assert result.decisions[0].reason == "pause_after_sentence_final"


def test_sentence_boundary_resolver_splits_repeated_sentence_after_mashou() -> None:
    words = (
        _word("天気", 13.65, 14.33),
        _word("が", 14.33, 14.45),
        _word("いい", 14.45, 14.75),
        _word("から", 14.75, 15.2),
        _word("散歩", 15.2, 15.62),
        _word("し", 15.62, 15.74),
        _word("ましょう", 15.74, 16.02),
        _word("天気", 16.67, 17.35),
        _word("が", 17.35, 17.47),
        _word("いい", 17.47, 17.77),
        _word("から", 17.77, 18.22),
        _word("散歩", 18.22, 18.65),
        _word("し", 18.65, 18.77),
        _word("ましょう", 18.77, 19.49),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "天気がいいから散歩しましょう",
        "天気がいいから散歩しましょう",
    )


def test_sentence_boundary_resolver_keeps_conditional_clause_with_following_main_clause() -> None:
    words = (
        _word("音", 6.81, 7.67),
        _word("が", 7.93, 8.09),
        _word("よく", 8.09, 8.45),
        _word("聞こえ", 8.45, 8.75),
        _word("ない", 8.75, 8.99),
        _word("とき", 8.99, 9.07),
        _word("は", 9.07, 9.23),
        _word("手", 9.95, 10.13),
        _word("を", 10.13, 10.23),
        _word("挙げ", 10.23, 10.47),
        _word("て", 10.47, 10.59),
        _word("ください", 10.59, 10.79),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "音がよく聞こえないときは手を挙げてください",
    )
    assert result.decisions == ()


def test_splits_complete_clause_restart_without_an_acoustic_pause() -> None:
    words = (
        _word("よろしくお願いします", 0.0, 1.0),
        _word("午前の方には雑草を抜いていただきました", 1.0, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(
        _request(
            _segment(
                words,
                text=(
                    "よろしくお願いします "
                    "午前の方には雑草を抜いていただきました"
                ),
            )
        )
    )

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "よろしくお願いします",
        "午前の方には雑草を抜いていただきました",
    )
    assert result.decisions[0].reason == "asr_complete_clause_independent_start"


def test_keeps_quoted_clause_attached_to_reporting_predicate() -> None:
    words = (
        _word("借りていい", 0.0, 1.0),
        _word("って聞く", 1.0, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "借りていいって聞く",
    )


def test_short_pause_restart_keeps_adnominal_dependency_together() -> None:
    words = (
        _word("昨日買った", 0.0, 1.0),
        _word("本を読みます", 1.0, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words, text="昨日買った 本を読みます")))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "昨日買った 本を読みます",
    )


def test_speaker_turn_candidate_is_separate_from_sentence_boundary() -> None:
    words = (
        _word("映画を見た", 0.0, 1.0),
        _word("後で感想を話します", 1.7, 2.5),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert len(result.segments[0].sentences) == 1
    assert len(result.speaker_turn_candidates) == 1
    assert result.speaker_turn_candidates[0].reason == "pause_supported_turn"
    assert not result.speaker_turn_candidates[0].boundary_accepted


def test_short_asr_response_after_question_preserves_speaker_boundary() -> None:
    words = (
        _word("資料を送っておこう", 0.0, 1.0),
        _word("か", 1.0, 1.02),
        _word("な", 1.42, 1.65),
        _word("にょ", 1.65, 1.82),
    )
    sentence = Sentence(
        text="資料を送っておこうかなにょ",
        time_range=TimeRange(0.0, 1.82),
        words=words,
        asr_boundary_word_indexes=(2,),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(
        _request(
            Segment(
                position=0,
                text=sentence.text,
                time_range=sentence.time_range,
                sentences=(sentence,),
            )
        )
    )

    assert tuple(item.text for item in result.segments[0].sentences) == (
        "資料を送っておこうか",
        "なにょ",
    )
    assert result.decisions[0].reason == "speaker_turn_supported_boundary"
    assert result.speaker_turn_candidates[0].reason == "question_answer_transition"


def test_asr_boundary_does_not_split_sentence_final_particle_chain() -> None:
    words = (
        _word("行く", 0.0, 0.8),
        _word("か", 0.8, 0.9),
        _word("な", 1.3, 1.5),
    )
    sentence = Sentence(
        text="行くかな",
        time_range=TimeRange(0.0, 1.5),
        words=words,
        asr_boundary_word_indexes=(2,),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(
        _request(
            Segment(
                position=0,
                text=sentence.text,
                time_range=sentence.time_range,
                sentences=(sentence,),
            )
        )
    )

    assert tuple(item.text for item in result.segments[0].sentences) == (
        "行くかな",
    )
    assert not result.decisions
    assert not result.speaker_turn_candidates


def test_independent_response_turn_can_support_sentence_boundary() -> None:
    words = (
        _word("今日は行けなくて", 0.0, 1.0),
        _word("そうですか", 1.0, 1.6),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "今日は行けなくて",
        "そうですか",
    )
    assert result.speaker_turn_candidates[0].reason == "independent_response_start"
    assert result.speaker_turn_candidates[0].boundary_accepted


def test_sentence_boundary_resolver_keeps_connection_expression_together() -> None:
    words = (
        _word("それ", 20.0, 20.2),
        _word("から", 20.9, 21.1),
        _word("話", 21.1, 21.4),
        _word("を", 21.4, 21.52),
        _word("聞い", 21.52, 21.8),
        _word("て", 21.8, 22.0),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "それから話を聞いて",
    )
    assert result.decisions == ()


def test_sentence_boundary_resolver_splits_terminal_punctuation_without_pause() -> None:
    words = (
        _word("聞いてください。", 0.0, 1.0),
        _word("音", 1.0, 1.2),
        _word("を", 1.2, 1.3),
        _word("聞いてください", 1.3, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "聞いてください。",
        "音を聞いてください",
    )


def test_sentence_boundary_resolver_marks_existing_question_punctuation() -> None:
    words = (
        _word("そうですか?", 0.0, 1.0),
        _word("」", 1.0, 1.1),
        _word("次です", 1.1, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert result.segments[0].sentences[0].text == "そうですか?"
    assert result.segments[0].sentences[0].is_question
    assert result.segments[0].sentences[0].words[0].text == "そうですか?"


def test_sentence_boundary_resolver_keeps_pause_below_threshold() -> None:
    words = (
        _word("天気がいいから散歩しましょう", 13.65, 16.19),
        _word("天気がいいから散歩しましょう", 16.67, 19.49),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "天気がいいから散歩しましょう天気がいいから散歩しましょう",
    )
    assert not result.decisions


def test_sentence_boundary_resolver_does_not_split_final_expression_without_pause() -> None:
    words = (
        _word("問題がよく見えないときも手を挙げてください", 60.49, 63.99),
        _word("いつでもいいです", 63.99, 66.18),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "問題がよく見えないときも手を挙げてくださいいつでもいいです",
    )
    assert not result.decisions


def test_sentence_boundary_resolver_does_not_delete_cross_segment_overlap() -> None:
    first = _segment(
        (
            _word("学生は授業を", 104.62, 107.5),
            _word("休んだ", 107.5, 107.94),
        )
    )
    second_sentence = Sentence(
        text="休んだときどのように確認しますか",
        time_range=TimeRange(107.94, 111.08),
        words=(
            _word("休", 107.94, 107.94),
            _word("んだ", 107.94, 107.94),
            _word("ときどのように確認しますか", 107.94, 111.08),
        ),
    )
    second = Segment(
        position=1,
        text=second_sentence.text,
        time_range=second_sentence.time_range,
        sentences=(second_sentence,),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(request)

    assert tuple(segment.position for segment in result.segments) == (0, 1)
    assert tuple(segment.text for segment in result.segments) == (
        "学生は授業を休んだ",
        "休んだときどのように確認しますか",
    )


def test_sentence_boundary_resolver_preserves_all_source_characters() -> None:
    words = (
        _word("いつでもいいです", 0.0, 1.0),
        _word("質問22人は", 1.0, 2.0),
        _word("大丈夫だったただテキスト", 2.0, 3.0),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert result.segments[0].text == (
        "いつでもいいです質問22人は大丈夫だったただテキスト"
    )


def test_sentence_boundary_resolver_keeps_final_particle_with_predicate() -> None:
    words = (
        _word("とき、どのように宿題を確認します", 107.94, 110.72),
        _word("か?", 110.72, 111.08),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "とき、どのように宿題を確認しますか?",
    )


def test_sentence_boundary_resolver_adds_comma_to_connective_te_at_segment_boundary() -> None:
    first = _segment((_word("それから話を聞いて", 79.14, 82.35),))
    second_sentence = Sentence(
        text="問題用紙の1から4の中から最も良いものを選んでください",
        time_range=TimeRange(83.15, 89.07),
        words=(
            _word("問題用紙の1から4の中から最も良いものを選んでください", 83.15, 89.07),
        ),
    )
    second = Segment(
        position=1,
        text=second_sentence.text,
        time_range=second_sentence.time_range,
        sentences=(second_sentence,),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(request)

    assert len(result.segments) == 1
    assert result.segments[0].sentences[0].text == (
        "それから話を聞いて、"
        "問題用紙の1から4の中から最も良いものを選んでください"
    )
    assert result.segments[0].time_range == TimeRange(79.14, 89.07)


def test_sentence_boundary_resolver_splits_extended_question_particle() -> None:
    words = (
        _word("男の社員はこの後まず何をします", 202.131, 202.8),
        _word("か", 202.8, 208.8),
        _word("あの", 208.8, 209.0),
        _word("ちょっと頼みたいことがあるんだけど", 209.0, 209.76),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(
        _request(_segment(words))
    )

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "男の社員はこの後まず何をしますか",
        "あのちょっと頼みたいことがあるんだけど",
    )
    assert result.segments[0].sentences[0].is_question
    assert result.segments[0].sentences[0].words[-1].text == "か"
    assert result.segments[0].sentences[0].time_range == TimeRange(202.131, 203.3)
    assert result.decisions[0].reason == "sentence_final_question_particle"


def test_sentence_boundary_resolver_splits_polite_question_with_held_pause() -> None:
    words = (
        _word("男の社員はこの後まず何をし", 0.0, 0.8),
        _word("ます", 0.8, 1.1),
        _word("か", 1.1, 2.3),
        _word("あの", 2.3, 2.5),
        _word("お願いがあります", 2.5, 3.2),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(
        _request(_segment(words))
    )

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "男の社員はこの後まず何をしますか",
        "あのお願いがあります",
    )
    assert result.segments[0].sentences[0].is_question
    assert result.decisions[0].reason == "sentence_final_question_particle"


def test_recorded_adjacent_sentences_are_reconstructed_without_pause():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_adjacent_sentences.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(_request(segment))
    sentences = [s for segment in result.segments for s in segment.sentences]
    assert [s.text for s in sentences[:2]] == ['あそうですか', 'よかったです']
    assert sentences[0].time_range.end_seconds == sentences[1].time_range.start_seconds


def test_incomplete_continuation_is_not_an_independent_question_response():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _independent_polite_question_before_predicate
    assert not _independent_polite_question_before_predicate('たまにはそれもいいか', 'なって')
    assert not _independent_polite_question_before_predicate('就職できるか', 'どうか不安です')


def test_recorded_discourse_prefix_stays_with_following_sentence():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_discourse_prefix.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(_request(segment))
    sentences = [s.text for segment in result.segments for s in segment.sentences]
    assert 'ただね今回は初めての実習だから職場でのコミュニケーションとかいろいろ心配' in sentences
    assert 'ただね' not in sentences


def test_recorded_short_response_is_separate_from_following_sentence():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_short_response.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(_request(segment))
    sentences = [s for segment in result.segments for s in segment.sentences]
    assert [s.text for s in sentences] == [
        'そっか', 'まあ初めての実習ならそれよりも会社員の生活ってどんなものか具体的にわかればいいんじゃない']
    assert sentences[0].time_range.end_seconds == sentences[1].time_range.start_seconds


def test_recorded_short_response_remains_separate_through_json_writer(tmp_path):
    import json
    from dataclasses import replace
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.japanese_punctuation_restorer import PauseAwareJapaneseCommaRestorer
    from jp_learning_platform.infrastructure.japanese_question_punctuation_candidate_detector import ConservativeJapaneseQuestionCandidateDetector
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, LocalReadabilityOptimizer, DomainSubtitleValidator
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
    from jp_learning_platform.workflow.punctuation_attribution_stage import PunctuationAttributionStage
    from jp_learning_platform.workflow.question_punctuation_candidate_stage import QuestionPunctuationCandidateStage
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_short_response.json'
    segment = replace(_segment_from_payload(json.loads(fixture.read_text())['segment']), position=0)
    analyzer = SudachiMorphologicalAnalyzer()
    context = PipelineContext(run_id='response', working_directory=tmp_path,
                              document=Document(Path('audio.mp3'), (segment,)))
    stages = (SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)),
              PunctuationAttributionStage(PauseAwareJapaneseCommaRestorer(analyzer)),
              QuestionPunctuationCandidateStage(ConservativeJapaneseQuestionCandidateDetector(analyzer)),
              WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
              SubtitleBuilderStage(WordSubtitleBuilder(analyzer=analyzer)), SubtitleDisplayNormalizationStage(),
              SubtitleMergerStage(ConservativeSubtitleMerger()), ReadabilityOptimizerStage(LocalReadabilityOptimizer()),
              SubtitleValidatorStage(DomainSubtitleValidator()), SubtitleWriterStage(ListeningJsonWriter(tmp_path)))
    for stage in stages:
        context = stage.run(context).context
    cues = json.loads((tmp_path / 'audio.json').read_text())['subtitles']
    assert cues[0]['text'] == 'そっか'
    assert ''.join(cue['text'] for cue in cues[1:]).startswith('まあ初めての実習ならそれよりも会社員の生活')


def test_short_response_detection_rejects_embedded_and_modal_expressions():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _independent_adverbial_response
    analyzer = SudachiMorphologicalAnalyzer()
    assert not _independent_adverbial_response('そうか', 'もしれない', analyzer)
    assert not _independent_adverbial_response('分かるか', 'どうか考える', analyzer)


def test_connective_prefix_is_distinguished_from_independent_response():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _is_attached_discourse_prefix
    assert _is_attached_discourse_prefix('ただね', '今回は初めての実習だから心配')
    assert not _is_attached_discourse_prefix('そうですね', '次に進みます')
    assert not _is_attached_discourse_prefix('そうですか', 'よかったです')


def test_sentence_boundary_resolver_requires_timing_evidence_for_question_particle() -> None:
    continuous_constructions = (
        ("誰", "か", "伝えておいてください"),
        ("何", "か", "野菜を作りたい"),
        ("家具", "と", "か", "電気製品"),
        ("買い取ってくれない", "か", "も", "しれない"),
        ("就職できる", "か", "どう", "か", "不安です"),
        ("自分の考えな", "の", "か", "資料の引用な", "の", "か", "が曖昧です"),
    )

    for texts in continuous_constructions:
        words = tuple(
            _word(text, index * 0.2, (index + 1) * 0.2)
            for index, text in enumerate(texts)
        )
        result = JapaneseSentenceBoundaryResolver().resolve(
            _request(_segment(words))
        )

        assert tuple(
            sentence.text for sentence in result.segments[0].sentences
        ) == ("".join(texts),)
        assert not result.decisions


def test_sentence_boundary_resolver_uses_effective_pause_not_extended_word_reason() -> None:
    words = (
        _word("次回", 0.0, 0.4),
        _word("の", 0.4, 0.5),
        _word("応募", 0.5, 0.9),
        _word("方法", 0.9, 13.9),
        _word("問題", 13.9, 14.4),
        _word("4", 14.4, 14.6),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(
        _request(_segment(words))
    )

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "次回の応募方法",
        "問題4",
    )
    assert result.segments[0].sentences[0].time_range == TimeRange(0.0, 1.9)
    assert result.decisions[0].reason == "strong_pause"


def test_extended_conjunctive_word_does_not_create_false_pause_boundary() -> None:
    words = (
        _word("電車がだんだんゆっくりになっ", 0.0, 1.0),
        _word("て", 1.0, 4.0),
        _word("止まりました。", 4.0, 4.8),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "電車がだんだんゆっくりになって止まりました。",
    )
    assert not result.decisions


def test_extended_conjunctive_word_keeps_independent_response_boundary() -> None:
    words = (
        _word("確認し", 0.0, 1.0),
        _word("て", 1.0, 4.0),
        _word("はい", 4.0, 4.4),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "確認して",
        "はい",
    )
    assert result.decisions[0].reason == "strong_pause"


def test_sentence_boundary_resolver_reattaches_morphological_prefix_before_pause() -> None:
    first = _sentence_segment(0, "じゃあそう", 640.0, 646.499)
    second_words = (
        _word("し", 646.9, 646.92),
        _word("よ", 646.92, 646.94),
        _word("う", 646.94, 653.425),
        _word("男", 653.425, 653.545),
        _word("の人はどの席を選びますか", 653.545, 657.0),
    )
    second_sentence = Sentence(
        text="しよう男の人はどの席を選びますか",
        time_range=TimeRange(646.9, 657.0),
        words=second_words,
    )
    second = Segment(
        position=1,
        text=second_sentence.text,
        time_range=second_sentence.time_range,
        sentences=(second_sentence,),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "じゃあそうしよう",
        "男の人はどの席を選びますか",
    )


def test_sentence_boundary_resolver_joins_tight_connective_without_comma() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "話して", 0.0, 0.5),
            _sentence_segment(1, "います", 0.5, 1.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(request)

    assert len(result.segments) == 1
    assert result.segments[0].sentences[0].text == "話しています"


def test_sentence_boundary_resolver_merges_contiguous_dependent_continuation() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "学生は授業を休んだ", 104.62, 107.94),
            _sentence_segment(
                1,
                "とき、どのように宿題を確認しますか?",
                107.94,
                111.08,
            ),
        ),
    )

    result = JapaneseSentenceBoundaryResolver().resolve(request)

    assert len(result.segments) == 1
    assert result.segments[0].position == 0
    assert result.segments[0].sentences[0].text == (
        "学生は授業を休んだとき、"
        "どのように宿題を確認しますか?"
    )
    assert result.segments[0].time_range == TimeRange(104.62, 111.08)


def test_sentence_boundary_resolver_keeps_temo_clause_with_following_predicate() -> None:
    words = (
        _word("いくつに", 0.0, 0.4),
        _word("なって", 0.4, 0.8),
        _word("も", 0.8, 3.1),
        _word("悩まない", 3.1, 3.8),
        _word("と思います", 3.8, 4.5),
    )
    sentence = Sentence(
        text="いくつになっても悩まないと思います",
        time_range=TimeRange(0.0, 4.5),
        words=words,
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            Segment(
                position=0,
                text=sentence.text,
                time_range=sentence.time_range,
                sentences=(sentence,),
            ),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert len(result.segments[0].sentences) == 1
    assert result.segments[0].sentences[0].text == sentence.text


def test_sentence_boundary_resolver_keeps_independent_response_after_temo() -> None:
    words = (
        _word("準備し", 0.0, 0.4),
        _word("て", 0.4, 0.6),
        _word("も", 0.6, 2.9),
        _word("ごめんなさい", 2.9, 3.8),
    )
    sentence = Sentence(
        text="準備してもごめんなさい",
        time_range=TimeRange(0.0, 3.8),
        words=words,
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            Segment(
                position=0,
                text=sentence.text,
                time_range=sentence.time_range,
                sentences=(sentence,),
            ),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments[0].sentences) == (
        "準備しても",
        "ごめんなさい",
    )


def test_sentence_boundary_resolver_merges_causal_clause_with_main_clause() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "体調が悪いから", 0.0, 1.0),
            _sentence_segment(1, "今日は休みます", 1.15, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments) == (
        "体調が悪いから今日は休みます",
    )
    assert any(
        evidence.name == "causal_clause_tail"
        for decision in result.cross_segment_merges
        for evidence in decision.evidence
    )


def test_sentence_boundary_resolver_keeps_response_after_causal_clause() -> None:
    for response in ("ごめんなさい", "そうだね", "まあね"):
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, "もう終わったから", 0.0, 1.0),
                _sentence_segment(1, response, 1.15, 2.0),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer()
        ).resolve(request)

        assert tuple(item.text for item in result.segments) == (
            "もう終わったから",
            response,
        )


def test_second_episode_speaker_turns_veto_cross_asr_merge() -> None:
    boundaries = (
        ("次までに3人とも痩せとくから", "分かった", 0.553),
        ("ミーポン何かと交換して", "私もいいよ", 0.181),
        ("分かんない私ドラクエやらないから", "私も", 0.328),
        (
            "フクちゃん、騙されないで",
            "フクちゃんはそこら辺の大学生くらいだよ",
            0.683,
        ),
        ("いやとぼけてるとかじゃなくて触ってないから", "すいません", 0.423),
        ("あのミタコングが", "黙ってじゃ分かんないだろ", 0.527),
        ("大変だったみたいに", "実は私一昨年結婚しまして", 0.503),
    )
    resolver = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    )

    for left, right, gap in boundaries:
        result = resolver.resolve(
            SentenceBoundaryResolutionRequest(
                source_path=Path("episode-2.mp4"),
                working_directory=Path("work"),
                run_id="run-001",
                segments=(
                    _sentence_segment(0, left, 0.0, 1.0),
                    _sentence_segment(1, right, 1.0 + gap, 2.5 + gap),
                ),
            )
        )

        assert tuple(segment.text for segment in result.segments) == (left, right)
        assert not result.cross_segment_merges


def test_first_person_agreement_with_full_predicate_remains_continuous() -> None:
    left = "みんなこれ使ってるから私も使おうみたいな人多くて"
    right = "私も同じ感じで空気を読んでます"
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("culture-shock.m4a"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, left, 0.0, 1.0),
            _sentence_segment(1, right, 1.483, 2.5),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (f"{left}{right}",)
    assert len(result.cross_segment_merges) == 1


def test_unaligned_sentence_is_not_merged_across_asr_boundary() -> None:
    left = _sentence_segment(0, "ちょっと", 0.0, 1.0)
    unaligned = Sentence(
        text="ご視聴ありがとうございました?",
        time_range=TimeRange(1.02, 2.0),
        words=(),
    )
    right = Segment(
        position=1,
        text=unaligned.text,
        time_range=unaligned.time_range,
        sentences=(unaligned,),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(
        SentenceBoundaryResolutionRequest(
            source_path=Path("unaligned.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(left, right),
        )
    )

    assert tuple(segment.text for segment in result.segments) == (
        "ちょっと",
        "ご視聴ありがとうございました?",
    )
    assert not result.cross_segment_merges


def test_sentence_boundary_resolver_keeps_topic_shift_after_causal_clause() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "仲直りしたから", 0.0, 1.0),
            _sentence_segment(1, "それより見てください", 1.15, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments) == (
        "仲直りしたから",
        "それより見てください",
    )


def test_sentence_boundary_resolver_keeps_comparative_range_continuous() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "ドアを自分で開けましたが", 0.0, 1.0),
            _sentence_segment(1, "それより先は自動で開きます", 1.15, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments) == (
        "ドアを自分で開けましたがそれより先は自動で開きます",
    )


def test_sentence_boundary_resolver_does_not_treat_predicate_as_short_response() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "今日言われまして", 0.0, 1.0),
            _sentence_segment(1, "どうしようかな", 1.15, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments) == (
        "今日言われましてどうしようかな",
    )


def test_sentence_boundary_resolver_joins_subject_to_early_predicate() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "私が", 0.0, 1.0),
            _sentence_segment(1, "なんだろう考えていることを話します", 1.0, 2.5),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(item.text for item in result.segments) == (
        "私がなんだろう考えていることを話します",
    )
    assert any(
        evidence.name == "tight_subject_predicate"
        for decision in result.cross_segment_merges
        for evidence in decision.evidence
    )


def test_sentence_boundary_resolver_uses_grammar_beyond_close_gap_threshold() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "宿題", 0.0, 1.0),
            _sentence_segment(1, "を確認しますか", 1.203, 2.5),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=_CaseContinuationAnalyzer()
    ).resolve(request)

    assert len(result.segments) == 1
    assert result.segments[0].sentences[0].text == "宿題を確認しますか"


def test_sentence_boundary_resolver_scores_cross_segment_auxiliary_chain() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "思うん", 0.0, 1.0),
            _sentence_segment(1, "です", 1.241, 1.8),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=_AuxiliaryContinuationAnalyzer()
    ).resolve(request)

    assert len(result.segments) == 1
    assert result.segments[0].sentences[0].text == "思うんです"


def test_high_confidence_cross_segment_merges_cover_general_continuations() -> None:
    cases = (
        (
            "ホー",
            "ムは踏切の向こうにありました",
            3.7,
            "cross_asr_word_fragment_reconstruction",
        ),
        (
            "電車がだんだんゆっくりになっ",
            "てなりました。",
            3.3,
            "cross_asr_word_fragment_reconstruction",
        ),
        (
            "避難所が465カ所開設され",
            "およそ1万人が避難しています",
            0.5,
            "cross_asr_syntactic_continuation",
        ),
        (
            "震度7を観測した氷川町では",
            "およそ17軒で家屋の倒壊が起きています",
            0.6,
            "cross_asr_syntactic_continuation",
        ),
        (
            "通行止めが発生しているほか",
            "国道や県道でも被害があります",
            0.8,
            "cross_asr_syntactic_continuation",
        ),
        (
            "後で話したいと思いますでももしかしたら",
            "この動画を見てすぐ気がついた人もいるかもしれません",
            0.7,
            "cross_asr_syntactic_continuation",
        ),
        (
            "カメラが私を追って",
            "こうレンズが動くようになっています",
            0.4,
            "cross_asr_syntactic_continuation",
        ),
        (
            "やりたいんだけどできない理由を",
            "いろいろ見つけてやらない人がいます",
            0.3,
            "cross_asr_syntactic_continuation",
        ),
        (
            "すごくやりたいことができるって",
            "とっても素敵なことだと思います",
            0.5,
            "cross_asr_syntactic_continuation",
        ),
        (
            "今自分がやりたい",
            "そしてそれができる環境なら",
            0.6,
            "cross_asr_syntactic_continuation",
        ),
        (
            "やるべきだと思いますよ",
            "っていう話をしています",
            0.6,
            "cross_asr_syntactic_continuation",
        ),
    )
    analyzer = SudachiMorphologicalAnalyzer()
    for left, right, gap_seconds, expected_reason in cases:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, left, 0.0, 1.0),
                _sentence_segment(1, right, 1.0 + gap_seconds, 2.0 + gap_seconds),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=analyzer
        ).resolve(request)

        assert tuple(segment.text for segment in result.segments) == (f"{left}{right}",)
        sentence = result.segments[0].sentences[0]
        assert tuple(word.text for word in sentence.words) == (left, right)
        assert sentence.asr_boundary_word_indexes == (1,)
        assert len(result.cross_segment_merges) == 1
        decision = result.cross_segment_merges[0]
        assert decision.score >= 4
        assert decision.reason == expected_reason
        assert sum(item.score for item in decision.evidence) == decision.score


def test_high_confidence_cross_segment_merge_keeps_uncertain_boundaries() -> None:
    cases = (
        ("説明を終えました。", "では、次に進みます"),
        ("聞かれて", "はい"),
        ("早退するので", "わかりました"),
    )
    analyzer = SudachiMorphologicalAnalyzer()
    for left, right in cases:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, left, 0.0, 1.0),
                _sentence_segment(1, right, 1.1, 2.0),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=analyzer
        ).resolve(request)

        assert tuple(segment.text for segment in result.segments) == (left, right)
        assert not result.cross_segment_merges


def test_high_confidence_merge_does_not_consume_complete_right_side_restarts() -> None:
    right_words = (
        _word("もうちょっとちゃんと説明書を", 1.1, 1.8),
        _word("後で読みます", 1.8, 2.4),
        _word("ごめんなさい", 2.6, 3.0),
        _word("でそう留学したいけどした方がいいですか", 3.1, 4.5),
    )
    right = _segment(right_words)
    right = Segment(
        position=1,
        text=right.text,
        time_range=right.time_range,
        sentences=right.sentences,
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(
                0,
                "本当にこれ使い始めたばかりなので",
                0.0,
                1.0,
            ),
            right,
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    texts = tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    )
    assert texts[0] == (
        "本当にこれ使い始めたばかりなので"
        "もうちょっとちゃんと説明書を後で読みます"
    )
    assert "ごめんなさい" not in texts[0]
    assert "でそう留学したいけどした方がいいですか" not in texts[0]
    assert texts[1:] == (
        "ごめんなさい",
        "でそう留学したいけどした方がいいですか",
    )
    assert result.cross_segment_merges[0].right_text == (
        "もうちょっとちゃんと説明書を後で読みます"
    )


def test_dependent_merge_preserves_character_aligned_short_response() -> None:
    response = _segment(
        (
            _word("う", 1.43, 1.56),
            _word("ん", 1.56, 1.58),
        )
    )
    response = Segment(
        position=1,
        text=response.text,
        time_range=response.time_range,
        sentences=response.sentences,
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "食べてよ", 0.0, 1.0),
            response,
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "食べてよ",
        "うん",
    )
    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == ("食べてよ", "うん")


def test_high_confidence_merge_repairs_adjacent_sentences_in_one_asr_segment() -> None:
    first_word = _word("電車が", 0.0, 1.0)
    second_word = _word("動き始めました", 1.0, 2.0)
    segment = Segment(
        position=0,
        text="電車が動き始めました",
        time_range=TimeRange(0.0, 2.0),
        sentences=(
            Sentence(first_word.text, first_word.time_range, words=(first_word,)),
            Sentence(second_word.text, second_word.time_range, words=(second_word,)),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(segment))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "電車が動き始めました",
    )
    assert len(result.cross_segment_merges) == 1
    assert result.cross_segment_merges[0].evidence[0].name == (
        "tight_subject_predicate"
    )


@pytest.mark.parametrize(
    ("left_text", "right_text", "evidence_name"),
    (
        (
            "ゆうゆく",
            "んはどうして知っているのかっていう話なんですが、僕自身プライベートレッスンの学生数名に",
            "word_fragment_reconstruction",
        ),
        ("中は", "こんな感じです", "suspended_topic_predicate"),
    ),
)
def test_real_cross_asr_regressions_merge_inside_one_segment(
    left_text: str,
    right_text: str,
    evidence_name: str,
) -> None:
    left_word = _word(left_text, 0.0, 1.0)
    right_word = _word(right_text, 1.0, 2.0)
    segment = Segment(
        position=0,
        text=f"{left_text}{right_text}",
        time_range=TimeRange(0.0, 2.0),
        sentences=(
            Sentence(left_text, left_word.time_range, words=(left_word,)),
            Sentence(right_text, right_word.time_range, words=(right_word,)),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(segment))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        f"{left_text}{right_text}",
    )
    assert len(result.cross_segment_merges) == 1
    assert evidence_name in {
        item.name for item in result.cross_segment_merges[0].evidence
    }


def test_suspended_topic_does_not_absorb_independent_response() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "これは", 0.0, 1.0),
            _sentence_segment(1, "そうですね", 1.0, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "これは",
        "そうですね",
    )




def test_sentence_boundary_resolver_moves_only_minimal_dependent_prefix() -> None:
    right_words = (
        _word("です", 1.05, 1.25),
        _word("品物", 1.25, 1.55),
        _word("を", 1.55, 1.65),
        _word("変えます", 1.65, 2.2),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "思うん", 0.0, 1.0),
            _segment(right_words),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "思うんです",
        "品物を変えます",
    )


def test_minimal_prefix_migration_preserves_internal_asr_word_boundary() -> None:
    right_words = (
        _word("です", 1.05, 1.2),
        _word("品物", 1.2, 1.4),
        _word("を", 1.4, 1.5),
        _word("変えて", 1.5, 1.7),
        _word("みて", 1.7, 1.9),
        _word("は", 1.9, 2.0),
        _word("どう", 2.0, 2.15),
        _word("でしょう", 2.15, 2.3),
        _word("か", 2.3, 2.4),
        _word("そう", 2.4, 2.55),
        _word("です", 2.55, 2.7),
    )
    right_sentence = Sentence(
        text="です 品物を変えてみてはどうでしょうか そうです",
        time_range=TimeRange(1.05, 2.7),
        words=right_words,
        asr_boundary_word_indexes=(1, 9),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "思うん", 0.0, 1.0),
            Segment(1, right_sentence.text, right_sentence.time_range, (right_sentence,)),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == ("思うんです", "品物を変えてみてはどうでしょうか", "そうです")


def test_sentence_boundary_resolver_scores_question_answer_relative_pause() -> None:
    words = (
        _word("どう", 0.0, 0.2),
        _word("です", 0.2, 0.4),
        _word("か", 0.4, 0.5),
        _word("そう", 0.8, 1.0),
        _word("です", 1.0, 1.2),
    )
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "どうですか",
        "そうです",
    )
    assert result.segments[0].sentences[0].is_question


def test_sentence_boundary_resolver_joins_adverb_to_independent_predicate() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "じゃあそう", 0.0, 1.0),
            _sentence_segment(1, "しよう", 1.15, 1.6),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=_MorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == ("じゃあそうしよう",)


def test_minimal_prefix_keeps_single_character_inflection_extension() -> None:
    right_words = (
        _word("し", 1.15, 1.17),
        _word("よ", 1.17, 1.19),
        _word("う", 1.19, 4.0),
        _word("次", 4.0, 4.3),
        _word("です", 4.3, 4.6),
    )
    right = _segment(right_words)
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "じゃあそう", 0.0, 1.0),
            Segment(1, right.text, right.time_range, right.sentences),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == ("じゃあそうしよう", "次です")


def test_comma_auxiliary_symbol_does_not_complete_clause() -> None:
    morphemes = SudachiMorphologicalAnalyzer().analyze("確認して、")

    assert morphemes[-1].part_of_speech[:2] == ("補助記号", "読点")
    assert not _is_complete_clause(morphemes)


def test_period_auxiliary_symbol_completes_clause() -> None:
    morphemes = SudachiMorphologicalAnalyzer().analyze("確認します。")

    assert morphemes[-1].part_of_speech[:2] == ("補助記号", "句点")
    assert _is_complete_clause(morphemes)


def test_shape_word_can_start_independent_answer_without_asr_boundary() -> None:
    words = (
        _word("どうですか", 0.0, 0.5),
        _word("静かです", 0.7, 1.1),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "どうですか",
        "静かです",
    )


def test_connective_form_before_independent_response_changes_turn() -> None:
    words = (
        _word("確認し", 0.0, 0.4),
        _word("はい", 0.85, 1.1),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "確認し",
        "はい",
    )
    assert result.decisions[0].reason == "connective_response_transition"


def test_asr_boundary_recognizes_generic_numbered_restart() -> None:
    words = (
        _word("以上です", 0.0, 0.5),
        _word("課題", 0.5, 0.7),
        _word("2", 0.7, 0.8),
        _word("次です", 0.8, 1.2),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words, text="以上です 課題2次です")))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "以上です",
        "課題2次です",
    )
    assert result.decisions[0].reason == "asr_structural_restart"


def test_sentence_boundary_resolver_scores_retained_asr_text_boundary() -> None:
    words = (
        _word("どう", 0.0, 0.2),
        _word("です", 0.2, 0.4),
        _word("か", 0.4, 0.5),
        _word("そう", 0.5, 0.7),
        _word("です", 0.7, 0.9),
    )
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words, text="どうですか そうです")))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "どうですか",
        "そうです",
    )
    assert result.decisions[0].reason == "asr_question_answer_transition"


def test_sentence_boundary_resolver_does_not_reattach_independent_interjection() -> None:
    first = _sentence_segment(0, "終わりますね", 0.0, 1.0)
    right_words = (
        _word("ね", 1.05, 1.1),
        _word("え", 1.1, 1.2),
        _word("次", 1.8, 2.0),
    )
    second = _segment(right_words, text="ねえ次")
    second = Segment(
        position=1,
        text=second.text,
        time_range=second.time_range,
        sentences=second.sentences,
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=_IndependentInterjectionAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "終わりますね",
        "ねえ次",
    )


def test_sentence_boundary_resolver_keeps_close_question_and_answer_separate() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "どうですか", 0.0, 1.0),
            _sentence_segment(1, "そうですね", 1.05, 1.8),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=_IndependentInterjectionAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "どうですか",
        "そうですね",
    )


def test_connective_merge_preserves_independent_cross_segment_responses() -> None:
    pairs = (
        ("聞かれて", "はい"),
        ("早退するので", "わかりました"),
        ("秘密にして", "どういうことですか"),
        ("ようにして", "なるほど"),
    )
    for left, right in pairs:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, left, 0.0, 1.0),
                _sentence_segment(1, right, 1.1, 1.8),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer()
        ).resolve(request)

        assert tuple(segment.text for segment in result.segments) == (left, right)


def test_connective_scoring_keeps_true_cross_segment_continuations() -> None:
    pairs = (
        ("確認して", "ください", "確認してください"),
        ("話し", "ています", "話しています"),
        ("そう", "しよう", "そうしよう"),
    )
    for left, right, expected in pairs:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, left, 0.0, 1.0),
                _sentence_segment(1, right, 1.1, 1.8),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer()
        ).resolve(request)

        assert tuple(segment.text for segment in result.segments) == (expected,)


def test_combined_morphology_vetoes_false_intra_segment_boundaries() -> None:
    pairs = (
        ("旅行に行った", "時も旅行先で楽しんでいます"),
        ("映画を見た", "後で感想を話しています"),
        ("経費がかかる", "からこの際やめてもいいと思います"),
        ("毎日1時間ほど歩く", "ことにしてみたんです"),
        ("トレーニングをしても思う", "ように筋肉がつかない"),
        ("目に浮かぶように鮮やかに", "描かれた作品です"),
    )
    for left, right in pairs:
        words = (
            _word(left, 0.0, 1.0),
            _word(right, 1.6, 2.6),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer()
        ).resolve(_request(_segment(words)))

        assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
            left + right,
        )


def test_cross_segment_adverbial_tail_looks_ahead_to_right_predicate() -> None:
    right_words = (
        _word("話をする", 1.12, 1.4),
        _word("ようになって", 1.4, 1.65),
        _word("それが", 1.65, 1.8),
        _word("楽しいです", 1.8, 2.1),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "体を動かしながらいろいろ", 0.0, 1.0),
            _segment(right_words),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "体を動かしながらいろいろ話をするようになってそれが楽しいです",
    )


def test_merges_nonfinal_particle_across_upstream_segments() -> None:
    pairs = (
        (
            "曜日を日曜から土曜日のクラスに変更したいって",
            "土曜も初級クラスは同じ先生が担当なんだけどね",
        ),
        (
            "その間に皆さんには私と一緒に",
            "そちらの倉庫から花の苗を運んでいただきます",
        ),
    )
    for left, right in pairs:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(
                _sentence_segment(0, left, 0.0, 1.0),
                _sentence_segment(1, right, 1.2, 2.0),
            ),
        )

        result = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer()
        ).resolve(request)

        assert tuple(segment.text for segment in result.segments) == (left + right,)


def test_nonfinal_particle_does_not_consume_independent_discourse_turn() -> None:
    left = "それより値段もう少し高い設定でもよかったかも"
    right = "でもお客さん喜んでくれてたよ"
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, left, 0.0, 1.0),
            _sentence_segment(1, right, 1.7, 2.5),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (left, right)


def test_cross_segment_adverbial_form_joins_nonfinite_predicate() -> None:
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(
            _sentence_segment(0, "目に浮かぶように鮮やかに", 0.0, 1.0),
            _sentence_segment(1, "描かれ高く評価されました", 1.12, 2.0),
        ),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == (
        "目に浮かぶように鮮やかに描かれ高く評価されました",
    )


def test_prefix_partition_rejects_functional_and_adnominal_fragments() -> None:
    analyzer = SudachiMorphologicalAnalyzer()
    invalid_partitions = (("あ、奨学金はまだなんです", "けど"),)

    for attached_text, remainder_text in invalid_partitions:
        assert not _is_valid_prefix_partition(
            analyzer.analyze(attached_text),
            analyzer.analyze(remainder_text),
        )


def test_prefix_partition_accepts_complete_independent_remainder() -> None:
    analyzer = SudachiMorphologicalAnalyzer()

    assert _is_valid_prefix_partition(
        analyzer.analyze("思うんです"),
        analyzer.analyze("品物を変えます"),
    )


def test_prefix_partition_rejects_cut_inside_morpheme() -> None:
    analyzer = SudachiMorphologicalAnalyzer()
    attached_text = "あ、奨学金はまだなんですけ"
    remainder_text = "ど"

    assert not _is_valid_prefix_partition(
        analyzer.analyze(attached_text),
        analyzer.analyze(remainder_text),
        has_morpheme_boundary=_has_morpheme_boundary_at(
            f"{attached_text}{remainder_text}",
            len(attached_text),
            analyzer,
        ),
    )


def test_independent_clause_joint_root_splits_distinct_predicates() -> None:
    """Positive test: two complete clauses with distinct roots should split."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_text = "えそうなんだ"
    right_text = "知らなかったもう一度ホームページ見てみる"
    
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    
    # Both sides must be complete clauses
    assert _is_complete_clause(left_analysis)
    assert _is_complete_clause(right_analysis)
    
    # Joint root should detect distinct predicates
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _independent_clause_joint_root,
    )
    assert _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis)


def test_independent_clause_joint_root_rejects_quoted_content() -> None:
    """Negative test: quoted content should not split."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_text = "先生说「好的"
    right_text = "然后离开了"
    
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _independent_clause_joint_root,
    )
    # Unbalanced quotation marks should prevent split
    assert not _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis)


def test_independent_clause_joint_root_rejects_auxiliary_chains() -> None:
    """Negative test: auxiliary verb chains should not split."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_text = "食べて"
    right_text = "もらった"
    
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _independent_clause_joint_root,
    )
    # Right side is not a complete clause (ends with もらった which is auxiliary chain)
    assert not _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis)


def test_independent_clause_joint_root_rejects_subordinate_clauses() -> None:
    """Negative test: subordinate clauses should not split."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_text = "走る前に"
    right_text = "ストレッチをする"
    
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _independent_clause_joint_root,
    )
    # Left side is not a complete clause (ends with 前に which is subordinate)
    assert not _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis)


def test_independent_clause_joint_root_rejects_continuous_predicates() -> None:
    """Negative test: continuous predicates without distinct roots should not split."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_text = "책을"
    right_text = "읽고 있다"
    
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _independent_clause_joint_root,
    )
    # Both sides must be complete clauses for the mechanism to trigger
    assert not _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis)


def test_local_numbering_region_splits_incrementing_items() -> None:
    words = (
        _word("どれを選びますか", 0.0, 0.8),
        _word("1", 1.0, 1.1),
        _word("資料を読む", 1.1, 2.0),
        _word("2", 2.4, 2.5),
        _word("担当者に聞く", 2.5, 3.4),
        _word("3", 3.8, 3.9),
        _word("後で確認する", 3.9, 4.8),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "どれを選びますか",
        "1資料を読む",
        "2担当者に聞く",
        "3後で確認する",
    )
    assert all(
        decision.reason == "structured_numbering_sequence"
        for decision in result.decisions
    )


def test_local_numbering_region_ignores_ordinary_quantities() -> None:
    words = (
        _word("会議は", 0.0, 0.4),
        _word("1", 0.4, 0.5),
        _word("時間で", 0.5, 1.0),
        _word("資料を", 1.0, 1.4),
        _word("2", 1.4, 1.5),
        _word("部用意して", 1.5, 2.0),
        _word("3", 2.0, 2.1),
        _word("人で確認します", 2.1, 3.0),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "会議は1時間で資料を2部用意して3人で確認します",
    )
    assert not result.decisions


def test_local_numbering_region_reads_quantity_hosts_across_asr_words() -> None:
    words = (
        _word("参加者は", 0.0, 0.4),
        _word("1", 0.4, 0.5),
        _word("人", 0.5, 0.6),
        _word("資料を", 0.6, 1.0),
        _word("2", 1.0, 1.1),
        _word("冊", 1.1, 1.2),
        _word("読み", 1.2, 1.6),
        _word("3", 1.6, 1.7),
        _word("回", 1.7, 1.8),
        _word("確認します", 1.8, 2.4),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "参加者は1人資料を2冊読み3回確認します",
    )
    assert not result.decisions


@pytest.mark.parametrize(
    ("number", "unit"),
    (("1", "人"), ("2", "人"), ("3", "冊"), ("4", "回"), ("5", "番"), ("10", "代")),
)
def test_numbering_candidate_recognizes_generic_quantity_units(
    number: str,
    unit: str,
) -> None:
    words = (
        _word(number, 0.0, 0.1),
        _word(unit, 0.1, 0.2),
        _word("です", 0.2, 0.5),
    )

    candidate = _numbering_candidate(
        words,
        0,
        words[0],
        SudachiMorphologicalAnalyzer(),
    )

    assert candidate is not None
    assert candidate.has_lexical_host


def test_numbering_candidate_preserves_asr_boundary_before_option_body() -> None:
    words = (
        _word("4", 0.0, 0.1),
        _word("次", 0.1, 0.2),
        _word("回の応募方法", 0.2, 0.8),
    )
    analyzer = SudachiMorphologicalAnalyzer()

    option_number = _numbering_candidate(
        words,
        0,
        words[0],
        analyzer,
        frozenset({1}),
    )
    ordinal_number = _numbering_candidate(words, 0, words[0], analyzer)

    assert option_number is not None
    assert not option_number.has_lexical_host
    assert ordinal_number is not None
    assert ordinal_number.has_lexical_host


def test_cross_sentence_number_and_counter_are_restored_as_ordinary_quantity() -> None:
    segments = (
        _sentence_segment(0, "1最初の回答", 0.0, 0.8),
        _sentence_segment(1, "2次の回答", 1.0, 1.8),
        _sentence_segment(2, "3", 2.0, 2.1),
        _sentence_segment(3, "番を選びます", 2.1, 2.8),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=segments,
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    sentences = tuple(
        sentence
        for segment in result.segments
        for sentence in segment.sentences
    )
    assert tuple(sentence.text for sentence in sentences) == (
        "1最初の回答",
        "2次の回答",
        "3番を選びます",
    )
    assert any(
        decision.reason == "cross_sentence_quantity_unit"
        for decision in result.decisions
    )
    assert not any(
        decision.reason == "cross_asr_numbering_body"
        and decision.left_text == "3"
        for decision in result.decisions
    )


def test_number_followed_by_particle_remains_a_structure_candidate() -> None:
    words = (
        _word("選んでください", 0.0, 0.8),
        _word("1", 1.0, 1.1),
        _word("を選ぶ", 1.1, 1.8),
        _word("2", 2.0, 2.1),
        _word("に変える", 2.1, 2.8),
        _word("3", 3.0, 3.1),
        _word("で進める", 3.1, 3.8),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "選んでください",
        "1を選ぶ",
        "2に変える",
        "3で進める",
    )


def test_local_numbering_region_requires_multiple_incrementing_items() -> None:
    words = (
        _word("案", 0.0, 0.3),
        _word("1", 0.3, 0.4),
        _word("を検討して案", 0.4, 1.2),
        _word("2", 1.2, 1.3),
        _word("を保留します", 1.3, 2.0),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert not any(
        decision.reason == "structured_numbering_sequence"
        for decision in result.decisions
    )


def test_local_numbering_region_restarts_after_confirmed_sequence() -> None:
    words = (
        _word("1", 0.0, 0.1),
        _word("第一案", 0.1, 0.8),
        _word("2", 1.0, 1.1),
        _word("第二案", 1.1, 1.8),
        _word("3", 2.0, 2.1),
        _word("第三案", 2.1, 2.8),
        _word("1", 3.6, 3.7),
        _word("番", 3.7, 3.8),
        _word("新しい内容です", 3.8, 4.8),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for sentence in result.segments[0].sentences) == (
        "1第一案",
        "2第二案",
        "3第三案",
        "1番新しい内容です",
    )


def test_numbering_sequence_attaches_body_from_next_asr_segment() -> None:
    first = _segment(
        (
            _word("1", 0.0, 0.1),
            _word("第一案", 0.1, 0.8),
            _word("2", 1.0, 1.1),
            _word("第二案", 1.1, 1.8),
            _word("3", 2.0, 2.1),
        )
    )
    second = _sentence_segment(1, "最後の案です", 2.5, 3.5)
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == ("1第一案", "2第二案", "3最後の案です")
    assert any(
        decision.reason == "cross_asr_numbering_body"
        for decision in result.decisions
    )


def test_confirmed_numbering_sequence_retroactively_attaches_earlier_bodies() -> None:
    segments = (
        _sentence_segment(0, "1", 0.0, 0.1),
        _sentence_segment(1, "最初の案です", 0.2, 0.9),
        _sentence_segment(2, "2", 1.0, 1.1),
        _sentence_segment(3, "別の案です", 1.2, 1.9),
        _sentence_segment(4, "3最後の案です", 2.0, 2.9),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=segments,
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    sentences = tuple(
        sentence
        for segment in result.segments
        for sentence in segment.sentences
    )
    assert tuple(sentence.text for sentence in sentences) == (
        "1最初の案です",
        "2別の案です",
        "3最後の案です",
    )
    assert sentences[0].asr_boundary_word_indexes == (1,)
    assert sentences[1].asr_boundary_word_indexes == (1,)
    assert any(
        decision.reason == "cross_asr_numbering_body"
        for decision in result.decisions
    )


def test_confirmed_sequence_moves_embedded_expected_numbers_to_next_body() -> None:
    embedded_three = _segment(
        (
            _word("中央の案です", 1.2, 1.9),
            _word("3", 2.0, 2.1),
        )
    )
    embedded_four = _segment(
        (
            _word("最後の案です", 2.2, 2.9),
            _word("4", 3.0, 3.1),
        )
    )
    segments = (
        _sentence_segment(0, "1", 0.0, 0.1),
        _sentence_segment(1, "最初の案です", 0.2, 0.8),
        _sentence_segment(2, "2", 1.0, 1.1),
        Segment(3, embedded_three.text, embedded_three.time_range, embedded_three.sentences),
        Segment(4, embedded_four.text, embedded_four.time_range, embedded_four.sentences),
        _sentence_segment(5, "四つ目の案です", 3.2, 3.9),
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=segments,
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == (
        "1最初の案です",
        "2中央の案です",
        "3最後の案です",
        "4四つ目の案です",
    )


def test_numbering_sequence_moves_minimal_prefix_before_next_number() -> None:
    first = _segment(
        (
            _word("1", 0.0, 0.1),
            _word("開催目的", 0.1, 0.8),
            _word("2", 1.0, 1.1),
            _word("受賞コメント", 1.1, 1.8),
            _word("3", 2.0, 2.1),
            _word("最優秀賞に選ばれた", 2.1, 3.0),
        )
    )
    second = _segment(
        (
            _word("作品", 3.0, 3.3),
            _word("4", 3.8, 3.9),
            _word("次回の応募方法", 3.9, 4.8),
        )
    )
    request = SentenceBoundaryResolutionRequest(
        source_path=Path("input.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(first, second),
    )

    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(request)

    assert tuple(
        sentence.text
        for segment in result.segments
        for sentence in segment.sentences
    ) == (
        "1開催目的",
        "2受賞コメント",
        "3最優秀賞に選ばれた作品",
        "4次回の応募方法",
    )
    assert any(
        decision.reason == "cross_asr_numbering_prefix"
        for decision in result.decisions
    )


def test_sentence_boundary_resolver_keeps_guarded_dependent_segments_separate() -> None:
    guarded_pairs = (
        (
            _sentence_segment(0, "学生は授業を休んだ。", 0.0, 1.0),
            _sentence_segment(1, "ときには休むことも必要です", 1.0, 2.0),
        ),
        (
            _sentence_segment(0, "学生は授業を休んだ", 0.0, 1.0),
            _sentence_segment(1, "ときどうしますか", 2.0, 3.0),
        ),
    )

    for segments in guarded_pairs:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=segments,
        )
        result = JapaneseSentenceBoundaryResolver().resolve(request)
        assert len(result.segments) == 2


@pytest.mark.parametrize(
    ('left', 'right', 'expected'),
    [
        ('疲れた心をリラックス', 'させる効果があるという声が聞かれます', True),
        ('資料を整理', 'しました', True),
        ('理由の一つなのかもしれません', 'ねええ以前は絵本というと', True),
        ('今日は終わりました。', 'ええ以前はそうでした', False),
        ('私の趣味は旅行', 'そうですね', False),
    ],
)
def test_cross_segment_predicate_and_particle_dependencies(left, right, expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _reconstructs_cross_segment_fragment,
    )
    analyzer = SudachiMorphologicalAnalyzer()
    assert _reconstructs_cross_segment_fragment(
        left, right, analyzer.analyze(left), analyzer
    ) is expected


@pytest.mark.parametrize(
    ('left', 'right', 'expected'),
    [
        ('疲れた心をリラックス', 'させる効果があるという声が聞かれます',
         '疲れた心をリラックスさせる効果があるという声が聞かれます'),
        ('理由の一つなのかもしれません', 'ねええ以前は絵本でした',
         '理由の一つなのかもしれませんね'),
    ],
)
def test_resolver_rejoins_cross_segment_dependencies_without_losing_response(left, right, expected):
    segments = []
    cursor = 0.0
    for position, text in enumerate((left, right)):
        words = tuple(_word(c, cursor + i * .1, cursor + (i + 1) * .1)
                      for i, c in enumerate(text))
        segment = _segment(words)
        segments.append(Segment(position=position, text=segment.text,
                                time_range=segment.time_range, sentences=segment.sentences))
        cursor = words[-1].time_range.end_seconds + .05
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(SentenceBoundaryResolutionRequest(
        source_path=Path('input.mp3'), working_directory=Path('work'),
        run_id='cross-segment', segments=tuple(segments)))
    sentences = [s.text for seg in result.segments for s in seg.sentences]
    assert expected in sentences
    assert ''.join(sentences) == left + right
    if right.startswith('ねええ'):
        assert any(s.startswith('ええ以前') for s in sentences)


@pytest.mark.parametrize(('text', 'expected'), [
    ('出版社の人は何について話していますか', True),
    ('どうしたの', True),
    ('どの曲をやるかポスターに入れるよね', True),
    ('ただね', False), ('ね', False),
    ('私はまだそこまでは考えてないよ', False),
    ('ポスターに入れるかどうか考えます', False),
    ('新しい教材も来年から利用できるでしょう', False),
    ('誰か来るでしょう', False),
    ('いつ届くかはすぐに分かるでしょう', False),
    ('いつ届くでしょう', True),
    ('いかがでしょう', True),
    ('大丈夫でしょうか', True),
    ('大丈夫でしょう？', True),
    ('来週には届くだろう', False),
    ('いつ届くだろう', True),
    ('なんででしょう。', True),
    ('なんで遅れたのでしょう', True),
    ('なんで遅れたかは後で分かるでしょう', False),
])
def test_completed_sentence_question_classification(text, expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
    sentence = Sentence(text=text, time_range=TimeRange(0, 1), is_question=not expected)
    assert _classify_sentence_question(sentence, SudachiMorphologicalAnalyzer()) is expected


@pytest.mark.parametrize(('text', 'expected'), [
    ('進行役どうだった', True), ('時間ずらしてもらえない', True),
    ('今度の土日に限り半額だけど行かない', True), ('土曜でもいい', True),
    ('曲の順番はこの間決めた通りでいい', True),
    ('最近ぐっすり眠れないって言ってなかった', True),
    ('一度食事を見直したいと思ってたの', False),
    ('どうするか考えます', False), ('今日は行かないつもりです', False),
])
def test_colloquial_questions_and_explanations(text, expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
    assert _classify_sentence_question(Sentence(text, TimeRange(0,1)), SudachiMorphologicalAnalyzer()) is expected


def test_short_response_turns_keep_both_greetings_and_causal_acknowledgement():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_short_response_turns
    for text, response in [
        ('今日もよろしくお願いしますよろしくお願いします', 'よろしくお願いします'),
        ('今活動している人から話が聞けるとのことですわかりました', 'わかりました'),
        ('遅れてくる人もいたから確かにいつもは事前に論文を読みます', '確かに'),
    ]:
        words = tuple(_word(c, i*.1, (i+1)*.1) for i,c in enumerate(text))
        segment = _segment(words)
        result = _split_short_response_turns((segment,), SudachiMorphologicalAnalyzer())
        assert ''.join(s.text for s in result[0].sentences) == text
        assert response in [s.text for s in result[0].sentences]


@pytest.mark.parametrize('text', [
    '問題用紙に何も印刷されていません',
    '説明会は特にないそうですが何か知りたければ個別に対応してくれるそうですよ',
    'まず最初に問題の提示つまり何か困ったことが起きたりして解決すべきことを示します',
    'あ私はいつでも構いません',
    '自分が仕事でどう力を発揮できるかそこを知りたいんだ',
    '直せるかどうかまだわからないんですね',
    'どこに行くか教えてください',
    '誰も来ません',
])
def test_indefinite_and_embedded_interrogatives_are_not_matrix_questions(text):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
    assert not _classify_sentence_question(Sentence(text, TimeRange(0,1)), SudachiMorphologicalAnalyzer())


@pytest.mark.parametrize('text', [
    'ロビーを飾るのはいつもの会社にお願いするけどその前にイベントの内容を決めないといけないですからね',
    '最近自分のために絵本を購入する大人が増えているそうですね',
    '先生は明日来るそうですね',
])
def test_response_substrings_do_not_split_grammatical_constructions(text):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_short_response_turns
    words = tuple(_word(c, i*.1, (i+1)*.1) for i,c in enumerate(text))
    segment = _segment(words)
    result = _split_short_response_turns((segment,), SudachiMorphologicalAnalyzer())
    assert [s.text for s in result[0].sentences] == [text]


@pytest.mark.parametrize('text', [
    '何も印刷されていませんか', 'いつでも構いませんか',
    'どこに行くか教えてもらえますか', '進行役どうだった',
])
def test_matrix_question_survives_indefinite_or_embedded_content(text):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
    assert _classify_sentence_question(Sentence(text, TimeRange(0,1)), SudachiMorphologicalAnalyzer())


@pytest.mark.parametrize(('text', 'expected'), [
    ('はいぜひやりたいですこれ国際課のメールアドレスです',
     ('はいぜひやりたいです', 'これ国際課のメールアドレスです')),
    ('就職の活動につなげようと思ってそう頑張ってね',
     ('就職の活動につなげようと思って', 'そう頑張ってね')),
    ('教室が広すぎるか心配だったんだけどそんなことなかったよ',
     ('教室が広すぎるか心配だったんだけど', 'そんなことなかったよ')),
    ('お客様を追い出すというのはちょっとそれにお客様が多い中無理がありますね',
     ('お客様を追い出すというのはちょっと', 'それにお客様が多い中無理がありますね')),
    ('頑張らなきゃって気になれるし私はやっぱり毎日の献立かな',
     ('頑張らなきゃって気になれるし', '私はやっぱり毎日の献立かな')),
    ('4フードコートの中の座席を増やす2番',
     ('4フードコートの中の座席を増やす', '2番')),
    ('ロビーを飾るのはいつもの会社にお願いする',
     ('ロビーを飾るのはいつもの会社にお願いする',)),
    ('大人が増えているそうですね', ('大人が増えているそうですね',)),
    ('私はそう考えた', ('私はそう考えた',)),
    ('探している人もいるけど私は考えてない', ('探している人もいるけど私は考えてない',)),
    ('あの人が言うには私は悪くない', ('あの人が言うには私は悪くない',)),
])
def test_discourse_restart_boundaries_preserve_text_and_word_timing(text, expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_discourse_restarts
    words = tuple(_word(c, i*.1, (i+1)*.1) for i,c in enumerate(text))
    result, decisions = _split_discourse_restarts((_segment(words),), SudachiMorphologicalAnalyzer())
    assert tuple(s.text for s in result[0].sentences) == expected
    assert tuple(w for s in result[0].sentences for w in s.words) == words
    assert len(decisions) == len(expected)-1


def test_cross_segment_temporal_question_is_complete_and_preserves_next_label():
    left = '女の人はプレゼンテーションの資料を作るとき'
    right = 'どんなことに気をつけてほしいと言っていますか'
    segments = []
    cursor = 0.
    for index, text in enumerate((left, right)):
        words = tuple(_word(c, cursor+i*.1, cursor+(i+1)*.1) for i,c in enumerate(text))
        seg = _segment(words)
        segments.append(Segment(index, seg.text, seg.time_range, seg.sentences))
        cursor = seg.time_range.end_seconds + .05
    result = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('audio.mp3'), Path('work'), 'test', tuple(segments)))
    assert left+right in [s.text for seg in result.segments for s in seg.sentences]
    assert any(e.name == 'temporal_question_frame' for d in result.cross_segment_merges for e in d.evidence)


@pytest.mark.parametrize(('text','following','expected'), [
    ('ポスターの作成かな','案内のメールは僕らから送ります',True),
    ('具体的にわかればいいんじゃない','まあそうだけど',True),
    ('うまくいったんじゃない','そうだね',True),
    ('考えた通りのデザインで作れるでしょ','頭に浮かんだアイデアを形にします',True),
    ('えっまだ時間あるのにもういっぱいなの','じゃあ来月にしよう',True),
    ('お医者さんに相談してみたら','ああそうだね',True),
    ('運動を教えてもらおうかな','最近運動してないし',False),
    ('これを使ってみたら便利だった','そうだね',False),
    ('私じゃない','そうですね',False),
])
def test_colloquial_question_forms_use_following_context(text, following, expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
    assert _classify_sentence_question(Sentence(text,TimeRange(0,1)), SudachiMorphologicalAnalyzer(),
        Sentence(following,TimeRange(1.5,2.5))) is expected


def test_modified_nominal_topic_joins_following_predicate_but_not_response():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _merge_high_confidence_cross_segment_continuations
    analyzer=SudachiMorphologicalAnalyzer()
    def seg(position,text,start):
        words=tuple(_word(c,start+i*.1,start+(i+1)*.1) for i,c in enumerate(text))
        s=_segment(words)
        return Segment(position,s.text,s.time_range,s.sentences)
    left=seg(0,'佐藤さんのチームが担当した携帯電話サイズのプロジェクター',0.)
    right=seg(1,'売れてますね',left.time_range.end_seconds+.5)
    merged,decisions=_merge_high_confidence_cross_segment_continuations((left,right),analyzer)
    assert len(merged)==1
    assert merged[0].sentences[0].text==left.text+right.text
    assert any(e.name=='modified_nominal_predicate' for d in decisions for e in d.evidence)
    response=seg(1,'はいそうですね',left.time_range.end_seconds+.5)
    assert len(_merge_high_confidence_cross_segment_continuations((left,response),analyzer)[0])==2
    complete_noun=seg(0,'私の趣味は旅行',0.)
    unrelated=seg(1,'行きました',complete_noun.time_range.end_seconds+.5)
    assert len(_merge_high_confidence_cross_segment_continuations((complete_noun,unrelated),analyzer)[0])==2


@pytest.mark.parametrize(('text','expected'), [
    ('食事は前払いだからレシートに買った時間が書いてありますよね出るときスタッフにそれを見せて券を受け取ってもらうようにするとか',
     ('食事は前払いだからレシートに買った時間が書いてありますよね','出るときスタッフにそれを見せて券を受け取ってもらうようにするとか')),
    ('うんいいんじゃないスポーツジムに行く時間も取れないもんね',
     ('うんいいんじゃない','スポーツジムに行く時間も取れないもんね')),
    ('出るときスタッフにそれを見せてください',('出るときスタッフにそれを見せてください',)),
    ('うん私が決めるわけじゃない',('うん私が決めるわけじゃない',)),
])
def test_confirmation_and_temporal_clause_boundaries(text,expected):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_discourse_restarts,_classify_sentence_question
    analyzer=SudachiMorphologicalAnalyzer()
    words=tuple(_word(c,i*.1,(i+1)*.1) for i,c in enumerate(text))
    result,_=_split_discourse_restarts((_segment(words),),analyzer)
    assert tuple(s.text for s in result[0].sentences)==expected
    assert tuple(w for s in result[0].sentences for w in s.words)==words
    if text.startswith('うんいいんじゃない'):
        assert _classify_sentence_question(result[0].sentences[0],analyzer)


@pytest.mark.parametrize(("parts", "expected"), [
    (("もう終わった", "か", "なあ。", "では帰ります。"), ("もう終わったかなあ。", "では帰ります。")),
    (("雨が降る", "かも", "しれません。", "傘を持っていきます。"),
     ("雨が降るかもしれません。", "傘を持っていきます。")),
    (("もう終わりました", "か？", "もう出ます。"), ("もう終わりましたか?", "もう出ます。")),
    (("いつ届きます", "か？", "確認して折り返します。"),
     ("いつ届きますか?", "確認して折り返します。")),
])
def test_resolver_preserves_full_ending_and_accepts_terminal_boundary(parts, expected):
    words = tuple(_word(text, index, index + 0.5) for index, text in enumerate(parts))
    result = JapaneseSentenceBoundaryResolver(
        morphological_analyzer=SudachiMorphologicalAnalyzer()
    ).resolve(_request(_segment(words)))

    assert tuple(sentence.text for segment in result.segments for sentence in segment.sentences) == expected


@pytest.mark.parametrize(("left", "right"), [
    ("行こうかな", "と思って"),
    ("行こうかな", "と思うんだけど"),
    ("行こうかなと思うんだ", "けど"),
    ("雨かもしれない", "けど"),
    ("終わったか", "と思ったら"),
    ("終わったかと思っ", "たら"),
    ("簡単か", "というと"),
    ("好きか", "っていうと"),
    ("いつ発送してくれるか", "分からない。"),
    ("何時に来るか", "教えて。"),
    ("使えるか", "確認する。"),
    ("正しいか", "どうか分からない。"),
    ("正しいかどうか", "分からない。"),
    ("大丈夫か", "と思う。"),
    ("大丈夫か", "とおもいました。"),
    ("いつ届くか", "分かりません。"),
    ("いつ届くか", "判りません。"),
    ("いつ届くか", "解りました。"),
    ("いつ来るか", "教わりました。"),
    ("何時に来るか", "教えてください。"),
    ("使えるか", "確認している。"),
    ("行くかどうか", "確認している。"),
    ("食べて", "いる。"),
    ("忘れて", "しまった。"),
    ("手伝って", "くれる。"),
    ("教えて", "もらう。"),
    ("用意して", "おく。"),
    ("大丈夫だと", "思う。"),
    ("来ると", "決まった。"),
    ("来ると", "決めた。"),
    ("来るって", "決まった。"),
    ("来るかもしれないと", "思う。"),
    ("行くって", "言ってた。"),
    ("行くか", "どうか。"),
    ("日本という", "国。"),
    ("日本っていう", "国に住む。"),
    ("話すことが", "できる。"),
    ("話すことが", "できません。"),
    ("泳ぐことも", "出来た。"),
])
def test_attached_clause_ending_survives_in_both_boundary_stages(left, right):
    from jp_learning_platform.domain import LearningWord
    from jp_learning_platform.infrastructure.word_subtitle_builder import _safe_display_boundary_indexes

    analyzer = SudachiMorphologicalAnalyzer()
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)
    words = (_word(left, 0, 1), _word(right, 3, 4))
    assert resolver._boundary_reason(words, 0, 0) is None
    sentence = Sentence(
        text=left + right,
        time_range=TimeRange(0, 4),
        words=words,
        learning_words=(
            LearningWord(left, 0, len(left), (), TimeRange(0, 1), True),
            LearningWord(right, len(left), len(left + right), (), TimeRange(3, 4), True),
        ),
    )
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _sentence_dependencies

    assert _safe_display_boundary_indexes(
        sentence, ((0, 0), (len(left), 3), (len(left + right), 4)), analyzer,
        syntax_tokens=_sentence_dependencies(sentence.text),
    ) == (0, 2)


def test_terminal_punctuation_after_kana_still_splits():
    words = (_word("行こうかな。", 0, 1), _word("じゃあ私も行くよ。", 1, 2))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())
    result = resolver.resolve(_request(_segment(words)))
    assert tuple(s.text for segment in result.segments for s in segment.sentences) == (
        "行こうかな。", "じゃあ私も行くよ。",
    )


@pytest.mark.parametrize("ending", ["終わったかと思ったら", "簡単かというと", "好きかっていうと"])
def test_attached_clause_guard_leaves_the_following_clause_available(ending):
    from jp_learning_platform.infrastructure.japanese_clause_links import attached_clause_ending_offsets

    assert len(ending) not in attached_clause_ending_offsets(ending + "、そうでもない。")
    assert not attached_clause_ending_offsets("もう終わりましたか？ と言いました。")



@pytest.mark.parametrize(("text", "edge", "expected"), [
    ("行くかどうか。", 3, ("行くかどうか。",)),
    ("話すことができる。", 5, ("話すことができる。",)),
    ("日本という国。", 5, ("日本という国。",)),
    ("日本という。国は広い。", 6, ("日本という。", "国は広い。")),
    ("話すことですが、別の件もあります。", 8, ("話すことですが、", "別の件もあります。")),
    ("食べている。", 3, ("食べている。",)),
    ("食べて、駅に向かった。", 4, ("食べて、", "駅に向かった。")),
    ("行きますか？どうか教えてください。", 6, ("行きますか?", "どうか教えてください。")),
])
def test_necessary_links_preserve_real_sentence_endings(text, edge, expected):
    gap = 0 if text == "行くかどうか。" else 2
    words = (_word(text[:edge], 0, 1), _word(text[edge:], 1 + gap, 2 + gap))
    segment = _segment(words)
    from dataclasses import replace
    segment = replace(segment, sentences=(replace(segment.sentences[0], asr_boundary_word_indexes=(1,)),))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())

    result = resolver.resolve(_request(segment))

    assert tuple(sentence.text for seg in result.segments for sentence in seg.sentences) == expected


@pytest.mark.parametrize(("left", "right", "expect_split"), [
    ("雨が降っているの", "で、中止します。", False),
    ("時間がないの", "で急いでください。", False),
    ("静かなの", "でよく眠れる。", False),
    ("雨が降っているので、", "中止します。", True),
    ("誰の？", "では確認します。", True),
])
@pytest.mark.parametrize("has_asr_boundary", [False, True])
@pytest.mark.parametrize("gap", [0.0, 0.6, 1.6])
def test_causal_node_preserves_its_internal_edge(left, right, expect_split, has_asr_boundary, gap):
    from dataclasses import replace

    segment = _segment((_word(left, 0, 0.4), _word(right, 0.4 + gap, 0.8 + gap)))
    if has_asr_boundary:
        segment = replace(segment, sentences=(
            replace(segment.sentences[0], asr_boundary_word_indexes=(1,)),
        ))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())

    result = resolver.resolve(_request(segment))

    parts = tuple(s.text for seg in result.segments for s in seg.sentences)
    if expect_split and (gap == 1.6 or left.endswith("？")):
        assert parts == (left.replace("？", "?"), right)
    else:
        assert parts == (left + right,)



def test_conditional_to_before_decision_predicate_is_not_a_protected_link():
    from jp_learning_platform.infrastructure.japanese_clause_links import necessary_predicate_link_offsets
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _sentence_dependencies

    analyzer = SudachiMorphologicalAnalyzer()
    for left, right in (
        ("春になると", "決まる。"),
        ("春になると", "日程が決まる。"),
        ("春になると", "、暖かくなる。"),
    ):
        text = left + right
        assert len(left) not in necessary_predicate_link_offsets(
            text, _sentence_dependencies(text), analyzer.analyze(text)
        )



@pytest.mark.parametrize(("left", "right", "protected"), [
    ("大丈夫でしょ", "う、次に進みましょう。", True),
    ("明日は雨だろ", "う、傘を持っていこう。", True),
    ("大丈夫でしょう、", "次に進みましょう。", False),
    ("明日は雨だろう、", "傘を持っていこう。", False),
    ("大丈夫でしょ", "うまくいったね。", False),
])
@pytest.mark.parametrize("gap", [0.0, 1.6])
def test_conjectural_copula_keeps_internal_word_edge(left, right, protected, gap):
    from dataclasses import replace
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _crosses_conjectural_copula

    analyzer = SudachiMorphologicalAnalyzer()
    assert _crosses_conjectural_copula(left, right, analyzer) is protected
    text = left + right
    words = tuple(
        _word(char, i * 0.16 + (gap if i >= len(left) else 0),
              (i + 1) * 0.16 + (gap if i >= len(left) else 0))
        for i, char in enumerate(text)
    )
    segment = _segment(words)
    segment = replace(segment, sentences=(
        replace(segment.sentences[0], asr_boundary_word_indexes=(len(left),)),
    ))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)

    result = resolver.resolve(_request(segment))
    parts = tuple(sentence.text for seg in result.segments for sentence in seg.sentences)
    if protected:
        assert parts == (text,)
    elif gap:
        assert parts == (left, right)


@pytest.mark.parametrize(("left", "right", "should_block"), [
    # Positive controls: copular_onset with joint dependency pointing back to left
    ("時間の中でやりたい仕事を全部はできないの", "だから何をするかの優先順位をつけてできる", True),
    ("7番今日の午後商品発表会で話すん", "だけど緊張のあまり食欲もないよ", True),
    # Negative control: copular_onset but truly independent continuation (cop rel, not blocked)
    ("これは問題です", "だから、皆さんが理解できるように説明します", False),
    # Control: no onset pattern matches (exits gate before joint dep check)
    ("田中さんは学生です", "だいたい、金欠で困っています", False),
])
def test_copular_onset_dependency_protection(left, right, should_block):
    """copular_onset (助動詞-ダ + 接続助詞) must participate in joint dependency protection.
    
    Before the fix, copular_onset was identified but skipped from the joint parse check
    that conjunction and deictic_onset receive. This allowed erroneous splits at positions
    where the copula is syntactically dependent on the left clause.
    """
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _contextual_discourse_restart,
        _is_complete_clause,
        _sentence_dependencies,
    )
    
    analyzer = SudachiMorphologicalAnalyzer()
    left_m = analyzer.analyze(left)
    right_m = analyzer.analyze(right)
    
    # Verify copular_onset pattern matches and confirm the branch was actually triggered
    first = right_m[0].part_of_speech[0]
    conjunction = first == "接続詞"
    copular_onset = (first == "助動詞" and right_m[0].conjugation_type == "助動詞-ダ"
                     and len(right_m) >= 2 and right_m[1].part_of_speech[:2] == ("助詞", "接続助詞"))
    deictic_onset = first == "代名詞" and len(right_m) >= 2 and right_m[1].part_of_speech[:2] == ("助詞", "格助詞")
    gate_entered = conjunction or copular_onset or deictic_onset
    
    result = _contextual_discourse_restart(left, right, left_m, right_m)
    
    if should_block:
        # Must be copular_onset (not conjunction/deictic_onset) for this test to be meaningful
        assert gate_entered, (
            f"Gate not entered for '{left}' | '{right}': "
            f"conjunction={conjunction}, copular_onset={copular_onset}, deictic_onset={deictic_onset}"
        )
        assert copular_onset, (
            f"Test case is not actually exercising the copular_onset path: "
            f"conjunction={conjunction}, copular_onset={copular_onset}, deictic_onset={deictic_onset}"
        )
        # Verify the joint dependency check was reached and blocked
        offset = len(left)
        full = _sentence_dependencies(left + right)
        onset = next((t for t in full if t.start == offset), None)
        assert onset is not None, f"No onset token found at offset {offset}"
        assert onset.relation in {"mark", "aux", "case", "fixed"}, (
            f"Onset relation '{onset.relation}' not in block set for '{left}' | '{right}'"
        )
        assert onset.head_start < offset, (
            f"Onset head_start {onset.head_start} not < offset {offset} for '{left}' | '{right}'"
        )
        assert result is False, f"Expected block for '{left}' | '{right}' but got split"
    else:
        if not gate_entered:
            # Control case: no onset pattern matches, function returns False at the gate
            # This verifies the gate correctly rejects non-matching patterns
            assert result is False, (
                f"Control case should return False at gate for '{left}' | '{right}', "
                f"conjunction={conjunction}, copular_onset={copular_onset}, deictic_onset={deictic_onset}"
            )
        elif copular_onset and not conjunction and not deictic_onset:
            # copular_onset but dependency is NOT blocking (e.g. cop rel, head doesn't depend on left)
            # The function should return True (allow split) or False for other reasons
            # We verify it's not a blanket block
            offset = len(left)
            full = _sentence_dependencies(left + right)
            onset = next((t for t in full if t.start == offset), None)
            if onset is not None and onset.relation in {"mark", "aux", "case", "fixed"} and onset.head_start < offset:
                # If the onset IS in block set, result must be False (blocked)
                assert result is False, f"Unexpected split for blocked case '{left}' | '{right}'"
            else:
                # Onset not in block set — should allow split (result True)
                assert result is True, (
                    f"Expected split allowed for non-blocked copular_onset '{left}' | '{right}', "
                    f"onset_rel={onset.relation if onset else None}, result={result}"
                )
        elif conjunction:
            # Conjunction path — negative control for not blanket-blocking all onsets
            assert result is True, f"Expected split allowed for conjunction '{left}' | '{right}'"
        else:
            # deictic_onset path — not the branch under test, just verify it returns bool
            assert isinstance(result, bool), f"Expected bool result, got {type(result)}"


@pytest.mark.parametrize(("left", "right"), [
    ("7番今日の午後商品発表会で話すん", "だけど緊張のあまり食欲もないよ"),
    ("時間の中でやりたい仕事を全部はできないの", "だから何をするかの優先順位をつけてできる"),
])
def test_copular_onset_real_04d_regressions_blocked(left, right):
    """Real 2024-07 N2 04d regressions where copular_onset was incorrectly split."""
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _contextual_discourse_restart,
    )
    
    analyzer = SudachiMorphologicalAnalyzer()
    left_m = analyzer.analyze(left)
    right_m = analyzer.analyze(right)
    
    # These should all be blocked by joint dependency protection
    result = _contextual_discourse_restart(left, right, left_m, right_m)
    assert result is False, f"Real 04d regression not blocked: '{left}' | '{right}'"
