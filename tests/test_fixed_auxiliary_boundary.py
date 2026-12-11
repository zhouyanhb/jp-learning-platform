"""Structural guards and cache identity without optional language models."""
from types import SimpleNamespace

import pytest

from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as resolver


def _token(start, end, pos, relation, head):
    return SimpleNamespace(start=start, end=end, part_of_speech=pos,
                           relation=relation, head_start=head)


def _fixed_chain():
    return (
        _token(0, 2, 'VERB', 'ROOT', 0),
        _token(2, 3, 'PART', 'mark', 0),
        _token(3, 4, 'ADP', 'fixed', 2),
        _token(4, 6, 'VERB', 'fixed', 2),
        _token(6, 8, 'AUX', 'fixed', 2),
    )


def test_fixed_auxiliary_guard_uses_joint_dependencies(monkeypatch):
    parsed = []

    def parse(text):
        parsed.append(text)
        return _fixed_chain()

    monkeypatch.setattr(resolver, '_sentence_dependencies', parse)
    assert resolver._crosses_fixed_auxiliary_chain('来るか', 'もしれない')
    assert parsed == ['来るかもしれない']


@pytest.mark.parametrize('missing', ['ADP', 'VERB', 'AUX'])
def test_incomplete_fixed_chain_does_not_suppress_a_boundary(monkeypatch, missing):
    tokens = tuple(t for t in _fixed_chain()
                   if not (t.relation == 'fixed' and t.part_of_speech == missing))
    monkeypatch.setattr(resolver, '_sentence_dependencies', lambda _: tokens)
    assert not resolver._crosses_fixed_auxiliary_chain('来るか', 'もしれない')


def test_auxiliaries_attached_elsewhere_are_not_a_fixed_chain(monkeypatch):
    tokens = _fixed_chain()
    tokens[-1].head_start = 0
    monkeypatch.setattr(resolver, '_sentence_dependencies', lambda _: tokens)
    assert not resolver._crosses_fixed_auxiliary_chain('来るか', 'もしれない')


def test_unavailable_analysis_does_not_suppress_a_boundary(monkeypatch):
    monkeypatch.setattr(resolver, '_sentence_dependencies', lambda _: ())
    assert not resolver._crosses_fixed_auxiliary_chain('来るか', 'もしれない')


def test_fixed_auxiliary_helper_changes_cache_identity(monkeypatch):
    monkeypatch.setattr(resolver, 'ginza_environment_identity', lambda: 'fixed-environment')
    original = resolver.JapaneseSentenceBoundaryResolver().cache_fingerprint_identity()

    def changed_helper(left, right):
        return False

    monkeypatch.setattr(resolver, '_crosses_fixed_auxiliary_chain', changed_helper)
    assert resolver.JapaneseSentenceBoundaryResolver().cache_fingerprint_identity() != original


@pytest.mark.parametrize('ending', ['な', 'しら', 'ね', 'い', 'よ', 'も'])
def test_sentence_final_particle_chain_stays_together(ending):
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    assert resolver._crosses_sentence_final_particle_chain(
        '来るか', ending + '。', SudachiMorphologicalAnalyzer()
    )


@pytest.mark.parametrize('right', ['ねぎも買います', 'もう出ます', 'いいですね', 'よかったです',
                                  '何をしますか', '仕事に戻ります'])
def test_following_word_is_not_part_of_the_particle_chain(right):
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    assert not resolver._crosses_sentence_final_particle_chain(
        '来ますか', right, SudachiMorphologicalAnalyzer()
    )


@pytest.mark.parametrize(("left", "right"), [
    ("来るか", "なあ。"),
    ("来るか", "なぁ。"),
    ("来るかな", "ー。"),
    ("来るか", "ねえ。"),
    ("そうかも", "ね。"),
    ("無理かも", "な。"),
    ("そうですよ", "ね。"),
    ("雨が降るかも", "しれないので待ちます。"),
    ("雨が降るかもしれま", "せん。"),
])
def test_full_ending_protects_internal_word_edges(left, right):
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    assert resolver._crosses_sentence_final_particle_chain(left, right, SudachiMorphologicalAnalyzer())


@pytest.mark.parametrize(("left", "right"), [
    ("そうですよ", "値段は安いです"),
    ("そうかも", "もう出ます"),
    ("雨かもしれません", "次の話です"),
])
def test_full_ending_leaves_following_clauses_available(left, right):
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    assert not resolver._crosses_sentence_final_particle_chain(left, right, SudachiMorphologicalAnalyzer())
