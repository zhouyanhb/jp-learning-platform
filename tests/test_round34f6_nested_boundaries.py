"""Recorded dependency evidence and conservative planner competition."""
from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken
from jp_learning_platform.infrastructure.word_subtitle_builder import (
    _nested_display_boundary_pairs, _select_display_plan,
)


def token(start, end, head, head_end, relation, pos):
    return DependencyToken(start, end, head, head_end, relation, pos)


BOUNDARIES = ((0, 0.), (20, 2.640), (43, 7.478), (62, 9.925))
SAFE = (0, 1, 2, 3)
COMPLETE = frozenset({2})
TOKENS = (
    token(15, 17, 37, 39, 'advcl', 'VERB'),
    token(19, 20, 15, 17, 'punct', 'PUNCT'),
    token(37, 39, 56, 58, 'advcl', 'VERB'),
    token(42, 43, 37, 39, 'mark', 'SCONJ'),
    token(56, 58, 56, 58, 'ROOT', 'VERB'),
)


def test_recorded_nested_predicate_restores_outer_reward():
    pairs = _nested_display_boundary_pairs(TOKENS, BOUNDARIES, SAFE, COMPLETE)
    assert pairs == frozenset({(1, 2)})
    args = (BOUNDARIES, {1: 4.01, 2: 4.}, SAFE, 42, 10., COMPLETE)
    assert _select_display_plan(*args) == (0, 1, 3)
    assert _select_display_plan(*args, nested_boundary_pairs=pairs) == (0, 2, 3)


def test_independent_and_missing_dependencies_keep_original_competition():
    independent = (token(15, 17, 56, 58, 'advcl', 'VERB'), *TOKENS[1:])
    for tokens in (independent, (), TOKENS[1:]):
        assert not _nested_display_boundary_pairs(tokens, BOUNDARIES, SAFE, COMPLETE)


def test_nested_edge_remains_available_under_layout_pressure():
    boundaries = ((0, 0.), (40, 5.), (90, 12.), (110, 15.))
    plan = _select_display_plan(boundaries, {1: 4.01, 2: 4.}, SAFE, 42, 10., COMPLETE,
                                nested_boundary_pairs=frozenset({(1, 2)}))
    assert 1 in plan


def test_non_subordinate_coordination_is_not_proven_nesting():
    coordinated = (token(15, 17, 37, 39, 'conj', 'VERB'), *TOKENS[1:])
    assert not _nested_display_boundary_pairs(coordinated, BOUNDARIES, SAFE, COMPLETE)
