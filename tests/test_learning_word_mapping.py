from __future__ import annotations

from pathlib import Path

from jp_learning_platform.domain import (
    Segment,
    Sentence,
    Subtitle,
    TimeRange,
    Word,
)
from jp_learning_platform.domain.models import LearningWord
from jp_learning_platform.domain.learning_word_mapping import (
    learning_word_source_range,
    learning_words_in_range,
    subtitle_learning_words,
)
from jp_learning_platform.infrastructure.listening_json_writer import (
    ListeningJsonWriter,
)
from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriteRequest

_T = TimeRange(0, 1)


def _lw(text: str, start: int, end: int) -> LearningWord:
    return LearningWord(text, start, end, (), _T)


def test_source_range_skips_whitespace_around_but_not_inside_words() -> None:
    text = "I am a student"  # compact: Iamastudent
    assert learning_word_source_range(text, _lw("I", 0, 1)) == (0, 1)
    assert learning_word_source_range(text, _lw("am", 1, 3)) == (2, 4)
    assert learning_word_source_range(text, _lw("astudent", 3, 11)) == (5, 14)
    assert learning_word_source_range(text, _lw("x", 5, 20)) is None


def test_source_range_counts_code_points_not_utf16_units() -> None:
    text = "𠮷野家です"
    assert learning_word_source_range(text, _lw("𠮷野家", 0, 3)) == (0, 3)


def test_word_split_by_cue_boundary_is_listed_as_partial() -> None:
    text = "今年度は採用を増やす"
    words = (_lw("今年度", 0, 3), _lw("は", 3, 4), _lw("採用", 4, 6))
    first = learning_words_in_range(text, words, 0, 5)
    second = learning_words_in_range(text, words, 5, len(text))
    assert first.indexes == (0, 1, 2) and first.partial == (2,)
    assert second.indexes == (2,) and second.partial == (2,)


def test_cue_without_source_range_shows_no_words() -> None:
    result = subtitle_learning_words(Subtitle(1, "a", _T), "a", (_lw("a", 0, 1),))
    assert result.indexes == () and result.partial == ()


def test_adjacent_whitespace_does_not_attach_words_to_wrong_cue() -> None:
    text = "ab cd"
    words = (_lw("ab", 0, 2), _lw("cd", 2, 4))
    assert learning_words_in_range(text, words, 0, 3).indexes == (0,)
    assert learning_words_in_range(text, words, 3, 5).indexes == (1,)


def test_writer_emits_per_cue_learning_word_indexes(tmp_path: Path) -> None:
    import json

    text = "今年度は採用を増やす"
    words = (Word(text, _T, 0.9),)
    sentence = Sentence(
        text, _T, words,
        learning_words=(_lw("今年度", 0, 3), _lw("は", 3, 4), _lw("採用", 4, 6)),
    )
    segment = Segment(0, text, _T, (sentence,))
    subtitles = (
        Subtitle(1, "今年度は採", _T, 0, 0, 5),
        Subtitle(2, "用を増やす", _T, 0, 5, len(text)),
    )
    result = ListeningJsonWriter(output_directory=tmp_path).write(
        SubtitleWriteRequest(Path("a.mp3"), tmp_path, "run", (segment,), subtitles)
    )
    payload = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.8"
    cues = payload["subtitles"]
    assert cues[0]["learning_word_indexes"] == [0, 1, 2]
    assert cues[0]["partial_learning_word_indexes"] == [2]
    assert cues[1]["learning_word_indexes"] == [2]
    words_json = payload["segments"][0]["sentences"][0]["learning_words"]
    assert (words_json[2]["source_start_char"], words_json[2]["source_end_char"]) == (4, 6)


def test_clickable_scope_keeps_lexical_words_and_excludes_structure_and_symbols() -> None:
    text = '1 聞いて、😀'
    words = (
        LearningWord('1', 0, 1, (), _T, is_structure=True),
        _lw('聞いて', 1, 4),
        _lw('、', 4, 5),
        _lw('😀', 5, 6),
    )
    result = learning_words_in_range(text, words, 0, len(text))
    assert result.indexes == (0, 1, 2, 3)
    assert result.clickable == (1,)


def test_partial_clickable_unit_references_same_sentence_word_on_both_cues() -> None:
    text = '日本語です'
    words = (_lw('日本語', 0, 3), _lw('です', 3, 5))
    first = learning_words_in_range(text, words, 0, 2)
    second = learning_words_in_range(text, words, 2, len(text))
    assert first.clickable == (0,) and first.partial == (0,)
    assert second.clickable == (0, 1) and second.partial == (0,)


def test_recorded_audio_word_with_injected_cue_cut_keeps_same_clickable_index(tmp_path):
    """Real N2 aligned data; the cue cut is intentionally introduced for this test."""
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationRequest
    from jp_learning_platform.domain import Document, DocumentValidator
    fixture=json.loads((Path(__file__).parents[1]/'data/display_subtitle_blocks/n2_real_word_partial_fixture.json').read_text())
    original=_sentence_from_payload(fixture['sentence'])
    segment=Segment(0,original.text,original.time_range,(original,))
    normalized=JapaneseLearningWordNormalizer().normalize(WordNormalizationRequest(Path('audio.mp3'),(segment,))).segments[0]
    sentence=normalized.sentences[0];split=fixture['split_char'];cut=fixture['split_seconds'];widx=next(i for i,w in enumerate(sentence.learning_words) if w.text==fixture['word'])
    cues=(Subtitle(1,sentence.text[:split],TimeRange(sentence.time_range.start_seconds,cut),0,0,split),
          Subtitle(2,sentence.text[split:],TimeRange(cut,sentence.time_range.end_seconds),0,split,len(sentence.text)))
    assert DocumentValidator().validate(Document(Path('audio.mp3'),(normalized,),cues)).is_valid
    payload=ListeningJsonWriter(tmp_path)._payload(SubtitleWriteRequest(Path('audio.mp3'),tmp_path,'real',(normalized,),cues),tmp_path/'x.json')
    for item in payload['subtitles']:
        assert widx in item['learning_word_indexes']
        assert widx in item['partial_learning_word_indexes']
        assert widx in item['clickable_learning_word_indexes']
    word=payload['segments'][0]['sentences'][0]['learning_words'][widx]
    assert sentence.text[word['source_start_char']:word['source_end_char']]=='聞いて'
