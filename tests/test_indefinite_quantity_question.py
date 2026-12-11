import pytest
from jp_learning_platform.domain import Sentence,TimeRange
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _classify_sentence_question
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer


@pytest.mark.parametrize('text',[
 '何年も経ってその傷に愛着が湧くこともあるんです',
 '何日も待ちました', '何冊でも読めます', '何年か前に会いました',
 '何度も試しました', '何人か来ました',
])
def test_indefinite_or_emphatic_quantity_is_not_question_evidence(text):
    # Even an upstream stale flag cannot turn a declarative quantity into a question.
    for prior in (False,True):
        assert not _classify_sentence_question(Sentence(text,TimeRange(0,4),is_question=prior),SudachiMorphologicalAnalyzer())


@pytest.mark.parametrize('text',[
 '何年かかりますか', '何冊読みますか', '何年も待てますか',
 '何年も前になぜ決めたんですか', '何年で完成します',
])
def test_real_questions_are_preserved(text):
    assert _classify_sentence_question(Sentence(text,TimeRange(0,4)),SudachiMorphologicalAnalyzer())
