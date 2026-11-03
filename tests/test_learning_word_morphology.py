from __future__ import annotations

from pathlib import Path

import pytest

from jp_learning_platform.__main__ import (
    _morphological_analysis_enabled,
    build_parser,
    main,
)
from jp_learning_platform.domain import (
    LearningMorpheme,
    LearningWord,
    Segment,
    Sentence,
    TimeRange,
    Word,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseLearningWordNormalizer,
    JapaneseMorpheme,
)
from jp_learning_platform.infrastructure.learning_word_morphology import (
    PositionedMorpheme,
    describe_learning_word,
)
from jp_learning_platform.infrastructure.pipeline_cache import (
    _learning_word_from_payload,
    _learning_word_payload,
)
from jp_learning_platform.workflow.word_normalization_stage import (
    WordNormalizationRequest,
)


def _pos(surface, start, pos, lemma="", reading=""):
    return PositionedMorpheme(
        surface, start, start + len(surface), pos, lemma, reading
    )


def _describe(text, items):
    return describe_learning_word(text, items[0].start, items[-1].end, items)


def test_inflected_verb_with_auxiliary_has_one_lemma_and_reading() -> None:
    result = _describe(
        "聞こえない",
        [
            _pos("聞こえ", 0, ("動詞", "一般"), "聞こえる", "キコエ"),
            _pos("ない", 3, ("助動詞",), "ない", "ナイ"),
        ],
    )
    assert result.lemma_candidates == ("聞こえる",)
    assert result.reading == "キコエナイ"
    assert result.part_of_speech == ("動詞", "一般")
    assert [m.surface for m in result.morphemes] == ["聞こえ", "ない"]


def test_sahen_compound_keeps_compound_and_parts_as_candidates() -> None:
    result = _describe(
        "勉強して",
        [
            _pos("勉強", 0, ("名詞", "普通名詞"), "勉強", "ベンキョウ"),
            _pos("し", 2, ("動詞", "非自立可能"), "する", "シ"),
            _pos("て", 3, ("助詞", "接続助詞"), "て", "テ"),
        ],
    )
    assert result.lemma_candidates == ("勉強する", "勉強")


def test_compound_noun_does_not_force_a_single_core() -> None:
    result = _describe(
        "木村先生",
        [
            _pos("木村", 0, ("名詞", "固有名詞"), "木村", "キムラ"),
            _pos("先生", 2, ("名詞", "普通名詞"), "先生", "センセイ"),
        ],
    )
    assert result.lemma_candidates == ("木村先生", "木村", "先生")


def test_prefix_keeps_prefixed_lemma_before_bare_lemma() -> None:
    result = _describe(
        "お菓子",
        [
            _pos("お", 0, ("接頭辞",), "お", "オ"),
            _pos("菓子", 1, ("名詞", "普通名詞"), "菓子", "カシ"),
        ],
    )
    assert result.lemma_candidates == ("お菓子", "菓子")


def test_prefixed_non_independent_verb_keeps_its_lemma() -> None:
    # Recorded Sudachi analysis of お願いします (7 occurrences had no lemma).
    result = _describe(
        "お願いします",
        [
            _pos("お", 0, ("接頭辞",), "お", "オ"),
            _pos("願い", 1, ("動詞", "非自立可能"), "願う", "ネガイ"),
            _pos("し", 3, ("動詞", "非自立可能"), "する", "シ"),
            _pos("ます", 4, ("助動詞",), "ます", "マス"),
        ],
    )
    assert result.lemma_candidates == ("願う",)
    assert result.part_of_speech[0] == "動詞"
    assert result.reading == "オネガイシマス"


@pytest.mark.parametrize(
    ("surface", "pos", "lemma", "expected"),
    [
        ("さん", ("接尾辞", "名詞的", "一般"), "さん", "さん"),
        ("がち", ("接尾辞", "形状詞的"), "がち", "がち"),
        ("にくく", ("接尾辞", "形容詞的"), "にくい", "にくい"),
        ("今", ("接頭辞",), "今", "今"),
    ],
)
def test_affix_only_units_are_looked_up_as_themselves(
    surface: str, pos: tuple[str, ...], lemma: str, expected: str
) -> None:
    result = _describe(surface, [_pos(surface, 0, pos, lemma, "ア")])
    assert result.lemma_candidates == (expected,)


def test_function_word_lemma_is_its_dictionary_form() -> None:
    result = _describe("です", [_pos("です", 0, ("助動詞",), "です", "デス")])
    assert result.lemma_candidates == ("です",)


def test_numeral_and_counter_readings_are_left_empty() -> None:
    result = _describe(
        "30分",
        [
            _pos("30", 0, ("名詞", "数詞"), "30", "サンレイ"),
            _pos("分", 2, ("接尾辞", "名詞的", "助数詞"), "分", "フン"),
        ],
    )
    assert result.reading == ""
    assert [m.reading for m in result.morphemes] == ["サンレイ", "フン"]


def test_missing_reading_yields_empty_unit_reading() -> None:
    result = _describe("学生", [_pos("学生", 0, ("名詞", "普通名詞"), "学生", "")])
    assert result.reading == ""
    assert result.lemma_candidates == ("学生",)


def test_unmatched_morphemes_yield_empty_description() -> None:
    items = [_pos("聞こえ", 0, ("動詞",), "聞こえる", "キコエ")]
    assert describe_learning_word("聞こえない", 0, 5, items).morphemes == ()
    assert describe_learning_word("聞こ", 0, 2, items).lemma_candidates == ()


def test_morpheme_straddling_unit_boundary_is_not_split() -> None:
    items = [_pos("学生", 0, ("名詞",), "学生", "ガクセイ")]
    assert describe_learning_word("学", 0, 1, items).lemma_candidates == ()


class _Analyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        assert text == "学生です"
        return (
            JapaneseMorpheme(
                "学生", ("名詞", "普通名詞"), "学生", reading="ガクセイ"
            ),
            JapaneseMorpheme("です", ("助動詞",), "です", reading="デス"),
        )


def test_normalizer_attaches_morphology_to_learning_words() -> None:
    text = "学生です"
    words = (Word("学生です", TimeRange(0, 1), 0.9),)
    sentence = Sentence(text, TimeRange(0, 1), words)
    segment = Segment(0, text, TimeRange(0, 1), (sentence,))
    result = JapaneseLearningWordNormalizer(_Analyzer()).normalize(
        WordNormalizationRequest(Path("a.mp3"), (segment,))
    )
    learning_words = result.segments[0].sentences[0].learning_words
    first = learning_words[0]
    assert first.text == "学生"
    assert first.reading == "ガクセイ"
    assert first.lemma_candidates == ("学生",)
    assert first.morphemes[0].lemma == "学生"
    assert all(m.start_char >= first.start_char for m in first.morphemes)


def test_learning_word_defaults_are_empty_for_legacy_construction() -> None:
    word = LearningWord("日本語", 0, 3, (0,), TimeRange(0, 1))
    assert word.reading == ""
    assert word.lemma_candidates == ()
    assert word.morphemes == ()


def test_learning_word_validates_morphology() -> None:
    with pytest.raises(ValueError):
        LearningWord(
            "日本語", 0, 3, (0,), TimeRange(0, 1),
            morphemes=(LearningMorpheme("語", 2, 4),),
        )
    with pytest.raises(ValueError):
        LearningWord(
            "日本語", 0, 3, (0,), TimeRange(0, 1), lemma_candidates=("a", "a")
        )


def test_cache_round_trips_morphology_and_loads_legacy_payload() -> None:
    word = LearningWord(
        "聞こえない", 0, 5, (0,), TimeRange(0, 1),
        reading="キコエナイ",
        part_of_speech=("動詞", "一般"),
        lemma_candidates=("聞こえる",),
        morphemes=(
            LearningMorpheme("聞こえ", 0, 3, ("動詞",), "聞こえる", "キコエ"),
            LearningMorpheme("ない", 3, 5, ("助動詞",), "ない", "ナイ"),
        ),
    )
    payload = dict(_learning_word_payload(word))
    assert _learning_word_from_payload(payload) == word
    for key in ("reading", "part_of_speech", "lemma_candidates", "morphemes"):
        payload.pop(key)
    legacy = _learning_word_from_payload(payload)
    assert legacy.morphemes == () and legacy.reading == ""


def test_word_normalization_is_enabled_by_default() -> None:
    args = build_parser().parse_args(["transcribe", "in.mp3"])
    assert _morphological_analysis_enabled(args)


def test_disable_flag_removes_learning_words_even_with_homophone_resolver() -> None:
    from jp_learning_platform.__main__ import _build_word_normalizer

    parser = build_parser()
    off = parser.parse_args(["transcribe", "in.mp3", "--disable-word-normalization"])
    assert not _morphological_analysis_enabled(off)
    assert _build_word_normalizer(off) is None
    homophone = parser.parse_args(
        ["transcribe", "in.mp3", "--disable-word-normalization",
         "--enable-homophone-resolver"]
    )
    assert _morphological_analysis_enabled(homophone)
    assert _build_word_normalizer(homophone) is None


def test_dictionary_load_failure_is_reported_as_dependency_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from jp_learning_platform.infrastructure.japanese_word_normalizer import (
        SudachiMorphologicalAnalyzer,
        WordNormalizerDependencyError,
    )

    class _Dictionary:
        def __init__(self) -> None:
            raise RuntimeError("no dictionary")

    fake = types.SimpleNamespace(
        dictionary=types.SimpleNamespace(Dictionary=_Dictionary),
        tokenizer=types.SimpleNamespace(
            Tokenizer=types.SimpleNamespace(SplitMode=types.SimpleNamespace(C=0))
        ),
    )
    monkeypatch.setitem(sys.modules, "sudachipy", fake)
    with pytest.raises(WordNormalizerDependencyError, match="no dictionary"):
        SudachiMorphologicalAnalyzer()


def test_missing_sudachi_fails_before_audio_processing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    import jp_learning_platform.__main__ as cli
    from jp_learning_platform.infrastructure.japanese_word_normalizer import (
        WordNormalizerDependencyError,
    )

    class _Missing:
        def __init__(self) -> None:
            raise WordNormalizerDependencyError("Word normalization requires sudachipy")

    monkeypatch.setattr(cli, "SudachiMorphologicalAnalyzer", _Missing)
    monkeypatch.setattr(
        cli, "AudioLoader", lambda: pytest.fail("audio must not be touched")
    )
    code = main(["transcribe", str(tmp_path / "in.mp3"), "--output-dir", str(tmp_path)])
    assert code == 1
    assert "sudachipy" in capsys.readouterr().err
