"""Recorded turn boundaries and same-speaker continuation controls."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')  # these cases need the real morphological analyzer

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest


CASES = {case['id']: case for case in json.loads(
    (Path(__file__).parents[1] / 'data/language_sentence_boundaries/conjunctive_turn_regressions.json')
    .read_text(encoding='utf-8'))['cases']}


def resolve(case_id):
    segments = tuple(_segment_from_payload(item) for item in CASES[case_id]['segments'])
    result = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('n2.mp3'), Path('work'), 'regression', segments))
    return [sentence.text for segment in result.segments for sentence in segment.sentences]


@pytest.mark.parametrize(('case_id', 'left', 'right'), [
    ('n2_2021_phone_continuation', '山田さんから電話があって', '次のレッスンから'),
    ('n2_2021_deictic_continuation', '話をするようになって', 'それが結構楽しくて'),
])
def test_reference_same_speaker_continuation_stays_together(case_id, left, right):
    assert any(left in text and right in text for text in resolve(case_id))


class KnownSpeakerTurnMerged(Exception):
    """The expected boundaries still contain both reference-labelled turns."""


def assert_reference_turn_separated(case_id, left, right):
    sentences = resolve(case_id)
    if any(left in text and right in text for text in sentences):
        raise KnownSpeakerTurnMerged(case_id)
    assert any(left in text for text in sentences), 'Missing left reference text'
    assert any(right in text for text in sentences), 'Missing right reference text'


@pytest.mark.xfail(strict=True, raises=KnownSpeakerTurnMerged,
                   reason='Known reference-labelled speaker turn is merged by current reconstruction')
@pytest.mark.parametrize(('case_id', 'left', 'right'), [
    ('n2_2021_speaker_change', '捨てるのもったいなくて', 'この間大学の掲示板'),
    ('n2_2025_speaker_change', 'ポスターを掲示してもらって', 'それもいいですが'),
])
def test_reference_different_speakers_stay_separate(case_id, left, right):
    assert_reference_turn_separated(case_id, left, right)


def test_unrelated_assertion_does_not_become_known_merge(monkeypatch):
    def broken_resolver(_case_id):
        raise AssertionError('unrelated resolver failure')
    monkeypatch.setattr(__import__(__name__, fromlist=['resolve']), 'resolve', broken_resolver)
    with pytest.raises(AssertionError, match='unrelated resolver failure'):
        assert_reference_turn_separated('unused', 'left', 'right')
