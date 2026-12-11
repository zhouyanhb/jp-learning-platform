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
            _word("問", 0.0, 0.1),
            _word("題", 0.1, 0.2),
            _word("1", 0.2, 0.3),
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


def test_adjacent_numbered_heading_and_explanation_are_real_separate_intervals():
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    for text in ('問題2問題2ではまず質問を聞いてください',
                 '第3章第3章では仕組みを説明します',
                 '本当に本当にありがとうございました'):
        words=tuple(_word(c,i*.1,(i+1)*.1) for i,c in enumerate(text))
        request=_request(words)
        result=AuditableRepeatedTextCleaner(morphological_analyzer=SudachiMorphologicalAnalyzer()).clean(request)
        assert result.segments==request.segments
        assert not result.decisions


def test_recorded_repeated_heading_survives_cleanup_and_downstream(tmp_path):
    import json
    from jp_learning_platform.domain import Document,PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from experiments.replay_turn_dataset import build_stages
    p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_repeated_heading.json'
    segments=tuple(_segment_from_payload(s) for s in json.loads(p.read_text())['segments'])
    result=AuditableRepeatedTextCleaner().clean(RepeatedTextCleanupRequest(Path('recorded.mp3'),segments))
    assert not result.decisions
    context=PipelineContext('repeated-heading',Document(Path('recorded.mp3'),result.segments),tmp_path)
    for stage in build_stages(SudachiMorphologicalAnalyzer(),tmp_path):context=stage.run(context).context
    text=''.join(c.text for c in context.document.subtitles)
    assert text.count('問題2')==2
    assert '問題2ではまず質問を聞いてください' in text
