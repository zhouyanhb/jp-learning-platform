from pathlib import Path

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as boundary
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer


def _segment(index, text, start, *, tail_digit=False, question=False, weak=False):
    if tail_digit:
        words = (
            Word(text[:-1], TimeRange(start, start + .98)),
            Word(text[-1], TimeRange(start + .98, start + 1), confidence=0.0),
        )
    elif weak and len(text) > 1:
        words = tuple(
            Word(char, TimeRange(start, start + .02), confidence=0.0)
            for char in text
        )
    else:
        words = (Word(text, TimeRange(start, start + (.02 if weak else 1)),
                      confidence=0.0 if weak else None),)
    sentence = boundary._sentence_from_words(
        words, is_question=question, asr_boundary_word_indexes=(1,) if tail_digit else (),
    )
    return Segment(index, text, sentence.time_range, (sentence,))


def _resolve(lines):
    segments = tuple(_segment(i, text, start, **flags)
                     for i, (text, start, flags) in enumerate(lines))
    output, decisions = boundary._resolve_exam_numbering(segments, Path("missing.mp3"), SudachiMorphologicalAnalyzer())
    return [sentence.text for segment in output for sentence in segment.sentences], decisions


def test_declared_reply_block_relocates_heading_and_attaches_all_three_options():
    texts, decisions = _resolve([
        ("問題4", 0, {}),
        ("問題用紙に何も印刷されていません", 2, {}),
        ("それに対する返事を聞いて1から3の中から選んでください", 4, {}),
        ("いいと思います2", 10, {"tail_digit": True}),
        ("番", 15, {"weak": True}),
        ("明日来られるかな1", 17, {"tail_digit": True, "question": True}),
        ("もちろん行けるよ", 19, {}),
        ("2", 22, {"weak": True}),
        ("そうだったんだね", 23, {}),
        ("サンナントカ", 26, {"weak": True}),
        ("明日はちょっと難しいな", 27, {}),
    ])
    assert texts[3:] == [
        "いいと思います", "2番", "明日来られるかな", "1もちろん行けるよ",
        "2そうだったんだね", "3明日はちょっと難しいな",
    ]
    assert {item.reason for item in decisions} == {
        "exam_label_prefix_restored", "exam_option_block_reconstructed",
    }


def test_declared_spoken_option_count_recovers_missing_numbers_and_next_scene(monkeypatch):
    monkeypatch.setattr(
        boundary, "_exam_marker_before",
        lambda _source, _floor, onset: TimeRange(onset - 1, onset - .5),
    )
    texts, _ = _resolve([
        ("問題3", 0, {}),
        ("問題用紙に何も印刷されていません", 2, {}),
        ("質問と選択肢を聞いて1から4の中から選んでください", 4, {}),
        ("1番", 9, {}),
        ("女の人は何について話していますか", 20, {"question": True}),
        ("1", 23, {"weak": True}),
        ("食事を作る工夫", 24, {}),
        ("学校の仕事の種類", 30, {}),
        ("旅行の予約の方法", 36, {}),
        ("仕事のやりがい", 42, {}),
        ("ラジオで女の人が話しています", 49, {}),
    ])
    assert texts[5:] == [
        "1食事を作る工夫", "2学校の仕事の種類", "3旅行の予約の方法", "4仕事のやりがい",
        "2番", "ラジオで女の人が話しています",
    ]


def test_ordinary_numbers_and_incomplete_option_blocks_are_preserved():
    original = [
        ("問題3", 0, {}),
        ("問題用紙に何も印刷されていません", 2, {}),
        ("質問と選択肢を聞いて1から4の中から選んでください", 4, {}),
        ("何を買ったのですか", 20, {"question": True}),
        ("1冊の本を買いました", 23, {}),
        ("学校の仕事の種類", 30, {}),
        ("旅行の予約の方法", 36, {}),
    ]
    texts, decisions = _resolve(original)
    assert texts == [text for text, _, _ in original]
    assert not decisions


def test_reply_heading_splits_even_when_alignment_stretches_its_last_word():
    words = (
        Word("6", TimeRange(10.0, 10.15)),
        Word("番", TimeRange(10.15, 11.4)),
        Word("先週の旅行はどうだった", TimeRange(11.4, 13.0)),
    )
    entry = boundary._OwnedSentence(0, boundary._sentence_from_words(words))
    parts = boundary._split_exam_heading(entry, replies=True)
    assert [part.sentence.text for part in parts] == ["6番", "先週の旅行はどうだった"]

    ordinary = boundary._OwnedSentence(0, boundary._sentence_from_words((
        words[0], words[1], Word("目の席に座ってください", words[2].time_range),
    )))
    assert boundary._split_exam_heading(ordinary, replies=True) == (ordinary,)


def test_unaligned_compound_prefix_uses_lexical_and_timing_evidence():
    from dataclasses import replace

    analyzer = SudachiMorphologicalAnalyzer()
    for prefix, tail, expected in [
        ("監", "督お疲れ様でした", "監督お疲れ様でした"),
        ("会", "長こちらへどうぞ", "会長こちらへどうぞ"),
    ]:
        prior = _segment(0, "それでは始めます", 9)
        fragment = _segment(1, prefix, 10, weak=True)
        body = _segment(2, tail, 18)
        sentence, = body.sentences
        body = replace(body, sentences=(replace(sentence, words=(replace(
            sentence.words[0], confidence=.9,
        ),)),))
        result, _ = boundary._reattach_unaligned_compound_prefixes((prior, fragment, body), analyzer)
        assert [s.text for s in result] == [prior.text, expected]
        strong = replace(fragment, sentences=(replace(fragment.sentences[0], words=(
            replace(fragment.sentences[0].words[0], confidence=.8),
        )),))
        unchanged, decisions = boundary._reattach_unaligned_compound_prefixes((prior, strong, body), analyzer)
        assert unchanged == (prior, strong, body)
        assert not decisions


def test_text_only_number_does_not_count_as_an_aligned_numbering_candidate():
    analyzer = SudachiMorphologicalAnalyzer()
    sentence = Sentence("1", TimeRange(0, 1))

    assert boundary._leading_structural_number_and_body(sentence, analyzer) is None
    assert not boundary._number_has_lexical_host(sentence.words, 0, analyzer)
