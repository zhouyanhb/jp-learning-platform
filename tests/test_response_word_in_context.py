"""A response word must be a response in the joined text, not just a spelling.

「腫れて|はいませんね」 starts with 「はい」, but は is the topic particle of the
te-form negative chain ては+いません. Fake analyzers keep these tests independent
of Sudachi; the real-parser cases at the bottom are skipped when it is absent.
"""
from __future__ import annotations

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseMorpheme as M, JapaneseSentenceBoundaryResolver)
from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as r


def _m(surface, pos, lemma=None, form="*"):
    return M(surface, (pos, "*", "*"), dictionary_form=lemma or surface, conjugation_form=form)


class _Table:
    """Exact-text lookup; anything else is one generic noun."""

    def __init__(self, table):
        self.table = table

    def analyze(self, text):
        return self.table.get(text, (_m(text, "名詞"),))


HARE = (_m("もう", "副詞"), _m("あんまり", "副詞"), _m("腫れ", "動詞", "腫れる", "連用形-一般"),
        _m("て", "助詞"))
NEG_JOINED = HARE + (_m("は", "助詞"), _m("い", "動詞", "いる", "未然形-一般"),
                     _m("ませ", "助動詞"), _m("ん", "助動詞"), _m("ね", "助詞"))
NEG_RIGHT = (_m("はい", "感動詞"), _m("ませ", "助動詞"), _m("ん", "助動詞"), _m("ね", "助詞"))
HAI_JOINED = (_m("お", "接頭辞"), _m("願い", "名詞"), _m("し", "動詞"), _m("まし", "助動詞"),
              _m("た", "助動詞"), _m("はい", "感動詞"), _m("どうぞ", "副詞"))

NEG = _Table({
    "もうあんまり腫れて": HARE,
    "もうあんまり腫れてはいませんね": NEG_JOINED,
    "はいませんね": NEG_RIGHT,
})
LEFT, RIGHT = "もうあんまり腫れて", "はいませんね"


def test_te_wa_imasen_is_not_a_response_start():
    assert r._starts_response_in_context(LEFT, RIGHT, NEG) is False


def test_candidate_reason_is_not_independent_response_start():
    words = tuple(Word(t, TimeRange(i * 0.3, i * 0.3 + 0.3))
                  for i, t in enumerate(["もう", "あんまり", "腫れ", "て", "はい", "ませんね"]))
    reason = r._speaker_turn_candidate_reason(words, 0, 3, False, NEG)
    assert reason != "independent_response_start"


def test_genuine_response_after_a_complete_turn_still_counts():
    analyzer = _Table({"お願いしましたはいどうぞ": HAI_JOINED})
    assert r._starts_response_in_context("お願いしました", "はいどうぞ", analyzer) is True


def test_spelling_match_inside_a_longer_word_is_not_a_response():
    # joined text analysed with はい NOT starting a morpheme at the offset
    analyzer = _Table({"来てはいる": (_m("来", "動詞"), _m("て", "助詞"), _m("はいる", "動詞", "入る"))})
    assert r._starts_response_in_context("来て", "はいる", analyzer) is False


@pytest.mark.parametrize("right", ["あのう", "でも", ""])
def test_non_response_right_side_is_false(right):
    assert r._starts_response_in_context("来て", right, NEG) is False


def test_end_to_end_keeps_the_negative_chain_in_one_sentence(monkeypatch):
    monkeypatch.setattr(r, '_sentence_dependencies', lambda _: ())
    texts = ["もう", "あんまり", "腫れ", "て", "は", "い", "ませ", "ん", "ね"]
    words = tuple(Word(t, TimeRange(i * 0.2, i * 0.2 + 0.2)) for i, t in enumerate(texts))
    text = "".join(texts)
    sentence = Sentence(text, TimeRange(0.0, 1.8), words=words)
    segment = Segment(position=0, text=text, time_range=sentence.time_range, sentences=(sentence,))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=NEG)
    out = resolver._split_sentence(0, 0, sentence)
    assert len(out[0]) == 1


def test_real_parser_te_wa_imasen():
    pytest.importorskip("sudachipy")
    from jp_learning_platform.infrastructure import SudachiMorphologicalAnalyzer
    analyzer = SudachiMorphologicalAnalyzer()
    assert r._starts_response_in_context(LEFT, RIGHT, analyzer) is False
    assert r._starts_response_in_context("お願いしました", "はいどうぞ", analyzer) is True
    assert r._starts_response_in_context("終わりました", "はい次です", analyzer) is True
