import pytest

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _question_label_before_scene
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer


@pytest.mark.parametrize(
    ("right", "expected"),
    [
        ("会議室で男の人と女の人が話しています", True),
        ("の席で二人が話しています", False),
        ("を選ぶと係の人が話しています", False),
        ("市役所の職員に相談してください", False),
    ],
)
def test_number_label_requires_scene_narration(right, expected):
    morphemes = SudachiMorphologicalAnalyzer().analyze(right)
    assert _question_label_before_scene("4番", right, morphemes) is expected
