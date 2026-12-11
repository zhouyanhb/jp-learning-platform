import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_discourse_restarts
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer


@pytest.mark.parametrize(
    ("right", "hold", "split"),
    [
        ("あれはいつだったかなぁ", 1.5, True),
        ("あれはいつだったかなぁ", .1, False),
        ("あれはいつだったか思い出した", 1.5, False),
        ("それはそのままにした", 1.5, False),
        ("それはどうすればいいですか", 1.5, True),
    ],
)
def test_paused_topic_question_requires_complete_question_and_pause(right, hold, split):
    left = "小さい時は絵や彫刻に興味がなくて"
    words = []
    start = 0.
    for i, char in enumerate(left + right):
        end = start + (hold if i == len(left) - 1 else .1)
        words.append(Word(char, TimeRange(start, end)))
        start = end
    sentence = Sentence(left + right, TimeRange(0., start), tuple(words))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    segments, _ = _split_discourse_restarts((segment,), SudachiMorphologicalAnalyzer())
    assert [s.text for s in segments[0].sentences] == ([left, right] if split else [left + right])
