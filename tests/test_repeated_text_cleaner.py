from pathlib import Path

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import AuditableRepeatedTextCleaner
from jp_learning_platform.infrastructure import JapaneseMorpheme
from jp_learning_platform.workflow import RepeatedTextCleanupRequest


def _request(words: tuple[Word, ...]) -> RepeatedTextCleanupRequest:
    sentence = Sentence(
        text="".join(word.text for word in words),
        time_range=TimeRange(words[0].time_range.start_seconds, words[-1].time_range.end_seconds),
        words=words,
    )
    return RepeatedTextCleanupRequest(
        source_path=Path("input.mp3"),
        segments=(Segment(0, sentence.text, sentence.time_range, (sentence,)),),
    )


def _word(text: str, start: float, end: float) -> Word:
    return Word(text, TimeRange(start, end))


class _LexicalAnalyzer:
    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        return (JapaneseMorpheme(text, ("副詞", "*", "*")),)


def test_repeated_cleaner_removes_adjacent_aligned_sequence_with_audit() -> None:
    request = _request(
        (
            _word("問", 0.0, 0.1),
            _word("題", 0.1, 0.2),
            _word("1", 0.2, 0.3),
            _word("問", 0.3, 0.4),
            _word("題", 0.4, 0.5),
            _word("1", 0.5, 0.6),
            _word("で", 0.6, 0.7),
            _word("は", 0.7, 0.8),
        )
    )

    result = AuditableRepeatedTextCleaner().clean(request)

    assert result.segments[0].text == "問題1では"
    decision = result.decisions[0]
    assert decision.deleted_text == "問題1"
    assert (decision.deletion_start, decision.deletion_end) == (3, 6)
    assert decision.deleted_word_indexes == (3, 4, 5)
    assert decision.repetition_gap_seconds == 0.0


def test_repeated_cleaner_preserves_repetition_after_misaligned_long_pause() -> None:
    request = _request(
        (
            _word("か", 0.0, 24.3),
            _word("佐", 24.3, 24.5),
            _word("藤", 24.5, 24.7),
            _word("さ", 24.7, 24.8),
            _word("ん", 24.8, 25.0),
            _word("佐", 25.0, 25.2),
            _word("藤", 25.2, 25.4),
            _word("さ", 25.4, 25.5),
            _word("ん", 25.5, 25.7),
        )
    )

    result = AuditableRepeatedTextCleaner().clean(request)

    assert result.segments == request.segments
    assert not result.decisions


def test_repeated_cleaner_preserves_delayed_repetition() -> None:
    request = _request(
        (
            _word("天気", 0.0, 0.4),
            _word("です", 0.4, 0.8),
            _word("天気", 1.5, 1.9),
            _word("です", 1.9, 2.3),
        )
    )

    result = AuditableRepeatedTextCleaner().clean(request)

    assert result.segments == request.segments
    assert not result.decisions


def test_repeated_cleaner_preserves_single_character_repetition() -> None:
    request = _request(
        (_word("で", 0.0, 0.1), _word("で", 0.1, 0.2), _word("次", 0.2, 0.3))
    )

    result = AuditableRepeatedTextCleaner().clean(request)

    assert result.segments == request.segments
    assert not result.decisions


def test_repeated_cleaner_preserves_lexicalized_reduplication() -> None:
    request = _request(
        (
            _word("い", 0.0, 0.1),
            _word("よ", 0.1, 0.2),
            _word("い", 0.2, 0.3),
            _word("よ", 0.3, 0.4),
        )
    )

    result = AuditableRepeatedTextCleaner(
        morphological_analyzer=_LexicalAnalyzer()
    ).clean(request)

    assert result.segments == request.segments
    assert not result.decisions


def test_reciprocal_greeting_is_not_deleted_without_pause():
    words = tuple(_word(c, i * .1, (i + 1) * .1)
                  for i, c in enumerate('今日もよろしくお願いしますよろしくお願いします'))
    result = AuditableRepeatedTextCleaner().clean(_request(words))
    assert result.segments[0].text == '今日もよろしくお願いしますよろしくお願いします'
    assert not result.decisions
