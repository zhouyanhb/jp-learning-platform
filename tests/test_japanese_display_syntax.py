import pytest
from jp_learning_platform.infrastructure.japanese_display_syntax import (
    DependencyToken, dependency_boundary_score,
)


@pytest.mark.parametrize('relation', ['obj', 'nsubj', 'obl', 'advmod', 'acl', 'nmod'])
def test_crossing_dependency_is_penalized_regardless_of_particle(relation):
    tokens = (DependencyToken(0, 4, 8, 10, relation, 'NOUN'),
              DependencyToken(8, 10, 8, 10, 'ROOT', 'VERB'))
    assert dependency_boundary_score(tokens, 4) < dependency_boundary_score(tokens, 10)


def test_completed_clause_outscores_attached_function_word_boundary():
    tokens = (DependencyToken(0, 3, 0, 3, 'ROOT', 'VERB'),
              DependencyToken(3, 4, 0, 3, 'aux', 'AUX'))
    assert dependency_boundary_score(tokens, 3) < dependency_boundary_score(tokens, 4)


def test_token_interior_is_not_a_syntactic_boundary():
    token = DependencyToken(0, 4, 0, 4, 'ROOT', 'VERB')
    assert dependency_boundary_score((token,), 2) == -100


def test_subject_predicate_dependency_is_more_costly_than_an_unrelated_crossing():
    subject = (DependencyToken(0, 2, 4, 6, 'nsubj', 'NOUN'),
               DependencyToken(4, 6, 4, 6, 'ROOT', 'VERB'))
    other = (DependencyToken(0, 2, 4, 6, 'obl', 'NOUN'),
             DependencyToken(4, 6, 4, 6, 'ROOT', 'VERB'))
    assert dependency_boundary_score(subject, 2) < dependency_boundary_score(other, 2)


def test_next_clause_dependency_does_not_hide_completed_predicate():
    tokens = (
        DependencyToken(0, 2, 4, 6, 'nsubj', 'NOUN'),
        DependencyToken(4, 6, 4, 6, 'ROOT', 'VERB'),
        DependencyToken(6, 8, 10, 12, 'obj', 'NOUN'),
        DependencyToken(10, 12, 4, 6, 'parataxis', 'VERB'),
    )
    assert dependency_boundary_score(tokens, 6) > dependency_boundary_score(tokens, 8)


def test_audio_pause_can_change_preference_without_changing_dependency_parse():
    from jp_learning_platform.domain import Sentence, LearningWord, TimeRange
    from jp_learning_platform.infrastructure.word_subtitle_builder import _display_boundary_priorities
    class Syntax:
        def analyze_dependencies(self, text):
            return (DependencyToken(0, 1, 2, 3, 'obj', 'NOUN'),
                    DependencyToken(1, 2, 2, 3, 'obl', 'NOUN'),
                    DependencyToken(2, 3, 2, 3, 'ROOT', 'VERB'))
    units = (LearningWord('甲', 0, 1, (), TimeRange(0, 1), True),
             LearningWord('乙', 1, 2, (), TimeRange(2, 3), True),
             LearningWord('丙', 2, 3, (), TimeRange(3, 4), True))
    sentence = Sentence('甲乙丙', TimeRange(0, 4), learning_words=units)
    scores = _display_boundary_priorities(sentence, ((0,0), (1,1.5), (2,3), (3,4)), Syntax())
    assert scores[1] == dependency_boundary_score(Syntax().analyze_dependencies('甲乙丙'), 1) + 1
