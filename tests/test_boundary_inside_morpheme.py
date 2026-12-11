"""A sentence boundary must not fall inside a morpheme of the joined text.

Stage artifacts hold one aligned unit per character, so 「起こしかねません」 offers
a candidate between か and ね. The 2026-07 N2 output cut there (and between か and
ら of 防ぎたいからなんです), and the display stage then appended ？ to the left
cue because it ends in か. Fake analyzers: no Sudachi/GiNZA needed.
"""
from __future__ import annotations

import pytest

from jp_learning_platform.domain import TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseMorpheme as M, JapaneseSentenceBoundaryResolver)
from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as r


def _m(surface, pos="名詞"):
    return M(surface, (pos, "*", "*"))


class _Joined:
    """Tokenizes known full strings; any other text is one noun."""

    def __init__(self, table):
        self.table = table

    def analyze(self, text):
        return tuple(_m(s, p) for s, p in self.table.get(text, ((text, "名詞"),)))


def _words(text):
    return tuple(Word(c, TimeRange(i * 0.1, i * 0.1 + 0.1)) for i, c in enumerate(text))


def _reason(text, at, analyzer, monkeypatch):
    """_boundary_reason at the boundary after text[:at], with the か rule forced on."""
    monkeypatch.setattr(r, "_sentence_dependencies", lambda _: ())
    monkeypatch.setattr(r, "_independent_polite_question_before_predicate", lambda *_: True)
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)
    return resolver._boundary_reason(_words(text), 0, at - 1)


KANE = "貧血を起こしかねません"
KANE_TOKENS = (("貧血", "名詞"), ("を", "助詞"), ("起こし", "動詞"), ("かね", "動詞"),
               ("ませ", "助動詞"), ("ん", "助動詞"))
KARA = "それを防ぎたいからなんです"
KARA_TOKENS = (("それ", "代名詞"), ("を", "助詞"), ("防ぎ", "動詞"), ("たい", "助動詞"),
               ("から", "助詞"), ("な", "助動詞"), ("ん", "助動詞"), ("です", "助動詞"))
DESUKA = "そうですかねえ"
DESUKA_TOKENS = (("そう", "副詞"), ("です", "助動詞"), ("か", "助詞"), ("ねえ", "助詞"))


@pytest.mark.parametrize("text,tokens,at", [
    (KANE, KANE_TOKENS, KANE.index("か") + 1),      # 起こしか|ねません
    (KARA, KARA_TOKENS, KARA.index("から") + 1),    # 防ぎたいか|らなんです
])
def test_boundary_inside_a_morpheme_is_rejected(text, tokens, at, monkeypatch):
    assert _reason(text, at, _Joined({text: tokens}), monkeypatch) is None


def test_boundary_on_a_morpheme_edge_is_not_blocked_by_the_guard(monkeypatch):
    # か is a morpheme of its own here, so the か rule is still reachable.
    reason = _reason(DESUKA, DESUKA.index("か") + 1, _Joined({DESUKA: DESUKA_TOKENS}), monkeypatch)
    assert reason == "sentence_final_question_particle"


def test_punctuation_boundary_is_untouched():
    text = "起こしか？ねません"
    words = (Word("起こし", TimeRange(0, 0.3)), Word("か？", TimeRange(0.3, 0.4)),
             Word("ねません", TimeRange(0.4, 0.8)))
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=_Joined({}))
    assert resolver._boundary_reason(words, 0, 1) == "terminal_mark"


def test_no_analyzer_means_no_guard(monkeypatch):
    monkeypatch.setattr(r, "_sentence_dependencies", lambda _: ())
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=None)
    # must not raise; behaviour without an analyzer is unchanged
    resolver._boundary_reason(_words(KANE), 0, KANE.index("か"))


def test_real_parser_positions():
    pytest.importorskip("sudachipy")
    from jp_learning_platform.infrastructure import SudachiMorphologicalAnalyzer
    a = SudachiMorphologicalAnalyzer()
    assert not r._has_morpheme_boundary_at("貧血を起こしかねません", len("貧血を起こしか"), a)   # かね
    assert not r._has_morpheme_boundary_at("それを防ぎたいからなんです", len("それを防ぎたいか"), a)  # から
