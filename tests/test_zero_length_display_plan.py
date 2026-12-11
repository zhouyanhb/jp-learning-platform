from jp_learning_platform.domain import LearningWord, Sentence, TimeRange
from jp_learning_platform.infrastructure import word_subtitle_builder as builder


def test_zero_length_sentence_has_no_timed_cut_and_stays_whole():
    boundaries = ((0, 5.), (20, 5.), (40, 5.))
    assert builder._select_display_plan(boundaries, {}, (0, 1, 2), 42, 10.) == (0, 2)


def test_positive_total_duration_still_plans_around_an_out_of_order_middle_time():
    boundaries = ((0, 5.), (20, 9.), (40, 6.))
    assert builder._select_display_plan(boundaries, {}, (0, 1, 2), 42, 10.) == (0, 2)


def test_zero_length_long_sentence_is_kept_whole(monkeypatch) -> None:
    # Only the Sudachi-backed conjunction lookup is stubbed; the planner is real.
    monkeypatch.setattr(builder, '_independent_conjunction_spans', lambda text: ())

    class _NoSyntax:
        def analyze(self, text):
            return ()

        def analyze_dependencies(self, text):
            return ()

    text = "あいうえおかきくけこさしすせそたちつてとなにぬねの"
    words = tuple(
        LearningWord(text[i:i + 5], i, i + 5, (), TimeRange(5.0, 5.0), True)
        for i in range(0, 25, 5)
    )
    sentence = Sentence(text, TimeRange(5.0, 5.0), learning_words=words)
    cues = builder.WordSubtitleBuilder(
        analyzer=_NoSyntax(), syntax_analyzer=_NoSyntax()
    )._display_cues(sentence)
    assert cues == ((text, TimeRange(5.0, 5.0), 0, len(text)),)
