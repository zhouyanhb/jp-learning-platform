"""Dependency and morphology agreement for protected display frames."""
from dataclasses import replace

import pytest

from jp_learning_platform.infrastructure import word_subtitle_builder as builder
from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken as T
from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseMorpheme as M


def _morphemes(head='前'):
    return (
        M('資料', ('名詞', '普通名詞', '一般')),
        M('を', ('助詞', '格助詞')),
        M('読む', ('動詞', '一般')),
        M(head, ('名詞', '普通名詞', '副詞可能')),
        M('に', ('助詞', '格助詞')),
    )


def _tokens():
    return (
        T(0, 2, 3, 5, 'obj', 'NOUN'),
        T(2, 3, 0, 2, 'case', 'ADP'),
        T(3, 5, 5, 6, 'acl', 'VERB'),
        T(5, 6, 7, 9, 'obl', 'NOUN'),
        T(6, 7, 5, 6, 'case', 'ADP'),
        T(7, 9, 7, 9, 'ROOT', 'VERB'),
    )


@pytest.mark.parametrize('head', ['前', '後', '時'])
def test_span_includes_modifier_arguments_without_a_surface_word_list(head):
    assert builder._temporal_modifier_spans(
        f'資料を読む{head}に整理', _morphemes(head), _tokens()
    ) == ((0, 5),)


@pytest.mark.parametrize('missing', ['morphology', 'syntax', 'case', 'acl'])
def test_both_analyses_are_required(missing):
    morphemes = _morphemes()
    tokens = _tokens()
    if missing == 'morphology':
        morphemes = morphemes[:3] + (replace(morphemes[3], part_of_speech=('名詞','普通名詞','一般')), morphemes[4])
    elif missing == 'syntax':
        tokens = ()
    elif missing == 'case':
        tokens = tuple(t for t in tokens if not (t.relation == 'case' and t.head_start == 5))
    else:
        tokens = tuple(replace(t, relation='advcl') if t.start == 3 else t for t in tokens)
    assert builder._temporal_modifier_spans('資料を読む前に整理', morphemes, tokens) == ()


def test_unrelated_clauses_are_not_pulled_into_the_frame():
    tokens = tuple(T(t.start + 2, t.end + 2, t.head_start + 2, t.head_end + 2,
                     t.relation, t.part_of_speech) for t in _tokens())
    tokens += (T(0, 2, 5, 7, 'discourse', 'INTJ'),)
    morphemes = (M('はい', ('感動詞', '一般')),) + _morphemes()
    assert builder._temporal_modifier_spans('はい資料を読む前に整理', morphemes, tokens) == ((2, 7),)


def test_whitespace_uses_original_source_coordinates():
    text = '資料を 読む 前に整理'
    tokens = (
        T(0,2,4,6,'obj','NOUN'), T(2,3,0,2,'case','ADP'),
        T(4,6,7,8,'acl','VERB'), T(7,8,9,11,'obl','NOUN'),
        T(8,9,7,8,'case','ADP'), T(9,11,9,11,'ROOT','VERB'),
    )
    assert builder._temporal_modifier_spans(text, _morphemes(), tokens) == ((0,7),)


def test_internal_punctuation_causes_abstention():
    tokens = (
        T(0,2,3,5,'obj','NOUN'), T(2,3,0,2,'case','ADP'),
        T(3,5,6,7,'acl','VERB'), T(5,6,3,5,'punct','PUNCT'),
        T(6,7,8,10,'obl','NOUN'), T(7,8,6,7,'case','ADP'),
    )
    morph = _morphemes()[:3] + (M('、',('補助記号','読点')),)+_morphemes()[3:]
    assert builder._temporal_modifier_spans('資料を読む、前に整理', morph, tokens) == ()


def test_temporal_guard_source_participates_in_cache_identity(monkeypatch):
    old = builder.WordSubtitleBuilder().cache_fingerprint_identity()

    def changed_helper(text, morphemes, tokens):
        return ()

    monkeypatch.setattr(builder, '_temporal_modifier_spans', changed_helper)
    assert builder.WordSubtitleBuilder().cache_fingerprint_identity() != old


def test_complete_main_clause_can_use_existing_bounded_length_allowance():
    boundaries = ((0, 0.), (18, 2.), (31, 5.), (61, 9.))
    priorities = {1: 4., 2: -9.}
    assert builder._select_display_plan(
        boundaries, priorities, (0, 1, 2, 3), 42, 10., frozenset({1})
    ) == (0, 1, 3)
    # No syntactic edge: no permission to exceed the normal length cap.
    assert builder._select_display_plan(
        boundaries, priorities, (0, 1, 2, 3), 42, 10.
    ) == (0, 2, 3)


def test_main_clause_allowance_does_not_relax_duration_or_length_bound():
    for boundaries in (
        ((0, 0.), (18, 2.), (31, 5.), (61, 13.)),
        ((0, 0.), (18, 2.), (40, 5.), (75, 9.)),
    ):
        assert builder._select_display_plan(
            boundaries, {1: 4., 2: -9.}, (0, 1, 2, 3), 42, 10., frozenset({1})
        ) != (0, 1, 3)
