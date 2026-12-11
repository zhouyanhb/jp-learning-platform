import pytest

from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.word_subtitle_builder import _polar_question_modifier_spans


@pytest.mark.parametrize(
    "text",
    [
        "届くかどうか、明日担当者が確認します",
        "間に合うかどうか私は分かりません",
    ],
)
def test_embedded_polar_question_with_intervening_subject(text):
    spans = _polar_question_modifier_spans(text, SudachiMorphologicalAnalyzer().analyze(text))
    edge = text.index("どうか") + len("どうか")
    assert any(start <= edge <= end for start, end in spans)


@pytest.mark.parametrize(
    "text",
    ["届くかどうか。明日担当者が確認します", "届くかどうか、まず待ってから確認します"],
)
def test_polar_protection_does_not_cross_sentence_or_intervening_predicate(text):
    assert not _polar_question_modifier_spans(text, SudachiMorphologicalAnalyzer().analyze(text))
