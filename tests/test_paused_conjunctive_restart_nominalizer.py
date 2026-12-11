"""Evaluative restart after a paused conjunctive tail, with and without ん."""

import jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver as m
from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseMorpheme as M


def _m(surface, *pos):
    return M(surface, tuple(pos))


LEFT = (
    _m("思い", "動詞", "一般"), _m("まし", "助動詞"), M("て", ("助詞", "接続助詞"), "て"),
)
PRON = (_m("それ", "代名詞"), _m("は", "助詞", "係助詞"), _m("いい", "形容詞", "非自立可能"))
TAIL = (_m("です", "助動詞"), _m("が", "助詞", "接続助詞"))
PLAIN = PRON + TAIL
NOMINALIZED = PRON + (_m("ん", "助詞", "準体助詞"),) + TAIL


class _Tok:
    def __init__(self, start, head_start, relation, part_of_speech):
        self.start, self.head_start = start, head_start
        self.relation, self.part_of_speech = relation, part_of_speech


def _patch_parse(monkeypatch):
    toks = [_Tok(0, 3, "nsubj", "PRON"), _Tok(3, 3, "root", "ADJ")]
    monkeypatch.setattr(m, "_sentence_dependencies", lambda _text: toks)


def test_plain_and_nominalized_evaluative_restart_are_both_recognised(monkeypatch):
    _patch_parse(monkeypatch)
    assert m._paused_conjunctive_discourse_restart(LEFT, PLAIN, 0.54)
    assert m._paused_conjunctive_discourse_restart(LEFT, NOMINALIZED, 0.54)


def test_short_gap_is_not_a_restart(monkeypatch):
    _patch_parse(monkeypatch)
    assert not m._paused_conjunctive_discourse_restart(LEFT, NOMINALIZED, 0.2)


def test_non_evaluative_right_side_is_unaffected(monkeypatch):
    _patch_parse(monkeypatch)
    verb = (_m("それ", "代名詞"), _m("は", "助詞", "係助詞"), _m("行き", "動詞"),
            _m("ん", "助詞", "準体助詞"), _m("です", "助動詞"), _m("が", "助詞", "接続助詞"))
    assert not m._paused_conjunctive_discourse_restart(LEFT, verb, 0.54)


def test_restart_helper_source_is_part_of_resolver_cache_identity(monkeypatch):
    monkeypatch.setattr(m, 'ginza_environment_identity', lambda: 'fixed-test-environment')
    resolver = m.JapaneseSentenceBoundaryResolver()
    original = resolver.cache_fingerprint_identity()
    def changed_helper(*args):
        return False
    monkeypatch.setattr(m, '_paused_conjunctive_discourse_restart', changed_helper)
    assert resolver.cache_fingerprint_identity() != original
