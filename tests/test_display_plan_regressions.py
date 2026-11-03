"""Captured speech timing: protect bad cuts and previously sound plans."""
import json
from pathlib import Path

import pytest

from jp_learning_platform.domain import LearningWord, Sentence, TimeRange
from jp_learning_platform.infrastructure.word_subtitle_builder import (
    WordSubtitleBuilder, _select_display_plan,
)

_FIXTURES = json.loads((Path(__file__).parents[1] / 'data/display_subtitle_blocks/semantic_boundary_regressions.json').read_text())


def _sentence(case):
    return Sentence(case['sentence_text'], TimeRange(0, case['duration']),
                    learning_words=tuple(LearningWord(
                        u['text'], u['start_char'], u['end_char'], (),
                        TimeRange(u['start'], u['end']), True,
                    ) for u in case['units']))


@pytest.mark.parametrize('case', _FIXTURES['cases'], ids=lambda c: str(c['baseline_cue_index']))
def test_recorded_bad_boundary_is_avoided_without_losing_text(case):
    sentence = _sentence(case)
    parts = WordSubtitleBuilder()._display_parts(sentence)
    assert ''.join(t for t, _ in parts) == sentence.text
    offsets = []; offset = 0
    for text, _ in parts[:-1]:
        offset += len(''.join(text.split()))
        offsets.append(offset)
    assert case['forbidden_compact_offset'] not in offsets
    assert all(len(t) <= 42 and .5 <= r.duration_seconds <= 10 for t, r in parts)
    assert all(a.end_seconds == b.start_seconds for (_, a), (_, b) in zip(parts, parts[1:]))
    if case['baseline_cue_index'] == 121:
        assert len(parts) == 2
        assert parts[0][0].rstrip().endswith('自信が持てなくて')
        assert parts[1][0].startswith('だから')


@pytest.mark.parametrize('case', _FIXTURES['positive_cases'], ids=lambda c: str(c['sentence_number']))
def test_previously_complete_phrases_are_preserved(case):
    parts = WordSubtitleBuilder()._display_parts(_sentence(case))
    assert [''.join(t.split()).rstrip('？?') for t, _ in parts] == case['expected_parts']


def test_global_plan_looks_past_locally_best_boundary():
    # The strongest first cut leaves an extra cue. Another first cut gives
    # two complete, readable cues with a lower total cost.
    boundaries = ((0, 0.), (8, 1.6), (12, 2.4), (20, 4.), (33, 6.6))
    plan = _select_display_plan(boundaries, {1: 6., 2: 5., 3: -8.},
                                tuple(range(5)), 22, 10)
    assert plan == (0, 2, 4)
