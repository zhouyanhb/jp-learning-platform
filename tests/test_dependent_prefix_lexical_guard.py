from jp_learning_platform.domain import Sentence,Word,TimeRange
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _minimal_dependent_prefix_length


def sentence(text):
    return Sentence(text,TimeRange(0,len(text)*.05),tuple(Word(c,TimeRange(i*.05,(i+1)*.05)) for i,c in enumerate(text)))


def test_prefix_completion_does_not_split_contextual_compound_into_false_predicate():
    left=sentence('木で作られた')
    right=sentence('家具は良し月とともに木の模様が美しくなり色が変化していく面白さがあります')
    count=_minimal_dependent_prefix_length(left,right,SudachiMorphologicalAnalyzer())
    assert count != len('家具は良し')


def test_correct_temporal_expression_stays_inside_the_completed_clause():
    left=sentence('木で作られた')
    right=sentence('家具は年月とともに木の模様が美しくなり色が変化していく面白さがあります')
    assert _minimal_dependent_prefix_length(left,right,SudachiMorphologicalAnalyzer()) == len(right.words)
