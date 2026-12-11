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
    # A documented complete-expression alternative may exceed preferred length;
    # do not relax the check for arbitrary plans or remove the bad-cut assertion.
    overflow_parts = case.get('accepted_overflow_parts')
    if overflow_parts is not None:
        assert [t for t, _ in parts] == overflow_parts
    else:
        assert all(len(t) <= 42 for t, _ in parts)
    assert all(.5 <= r.duration_seconds <= 10 for _, r in parts)
    assert all(a.end_seconds == b.start_seconds for (_, a), (_, b) in zip(parts, parts[1:]))
    if case['baseline_cue_index'] == 121:
        assert len(parts) == 2
        assert parts[0][0].rstrip().endswith('自信が持てなくて')
        assert parts[1][0].startswith('だから')


@pytest.mark.parametrize('case', _FIXTURES['positive_cases'], ids=lambda c: str(c['sentence_number']))
def test_previously_complete_phrases_are_preserved(case):
    parts = WordSubtitleBuilder()._display_parts(_sentence(case))
    allowed = [case['expected_parts'], *case.get('alternative_parts', [])]
    # Alternatives are explicit text judgments with reasons, not whatever the
    # current planner happens to return. Every allowed plan must retain all text.
    source = ''.join(case['sentence_text'].split()).rstrip('？?')
    assert all(''.join(plan) == source for plan in allowed)
    assert [''.join(t.split()).rstrip('？?') for t, _ in parts] in allowed
    assert parts[0][1].start_seconds == 0
    assert parts[-1][1].end_seconds == case['duration']
    assert all(a.end_seconds == b.start_seconds for (_, a), (_, b) in zip(parts, parts[1:]))


def test_global_plan_looks_past_locally_best_boundary():
    # The strongest first cut leaves an extra cue. Another first cut gives
    # two complete, readable cues with a lower total cost.
    boundaries = ((0, 0.), (8, 1.6), (12, 2.4), (20, 4.), (33, 6.6))
    plan = _select_display_plan(boundaries, {1: 6., 2: 5., 3: -8.},
                                tuple(range(5)), 22, 10)
    assert plan == (0, 2, 4)


def test_recorded_modified_additive_argument_stays_with_main_predicate():
    # 2022-07 N2, segment 183. Use the recorded display units and times.
    case = {
        "sentence_text": "将棋だけではなく外国語の能力を向上させるプログラムなども今後どんどん 開発されるでしょう",
        "duration": 6.879,
        "units": [],
    }
    offset = 0
    start = 0.0
    for text, end in (
        ("将棋", .321), ("だけ", .581), ("で", .682), ("は", .822), ("なく", 1.604),
        ("外国語", 2.166), ("の", 2.306), ("能力", 2.767), ("を", 2.948),
        ("向上させる", 3.750), ("プログラム", 4.292), ("なども", 4.753),
        ("今後", 5.435), ("どんどん", 5.896), (" 開発されるでしょう", 6.879),
    ):
        word_start = offset + len(text) - len(text.lstrip())
        offset += len(text)
        case["units"].append(dict(
            text=text.lstrip(), start_char=word_start, end_char=offset, start=start, end=end,
        ))
        start = end
    sentence = _sentence(case)
    assert WordSubtitleBuilder()._display_cues(sentence) == (
        (sentence.text, sentence.time_range, 0, len(sentence.text)),
    )


def test_modified_additive_argument_leaves_complete_clause_cut_available():
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    left = "準備には時間がかかりますが、"
    right = "専門家が開発した新しい教材なども来年から全国で利用できるでしょう"
    text = left + right
    units = []
    start = 0
    for morpheme in SudachiMorphologicalAnalyzer().analyze(text):
        end = start + len(morpheme.surface)
        units.append(LearningWord(morpheme.surface, start, end, (), TimeRange(start * .14, end * .14), True))
        start = end
    sentence = Sentence(text, TimeRange(0, len(text) * .14), learning_words=tuple(units))
    assert [cue[0] for cue in WordSubtitleBuilder()._display_cues(sentence)] == [left, right]


@pytest.mark.parametrize(("left", "right", "protected"), [
    ("それは動かさないで", "いきましょう", True),
    ("今後も変更しないで", "いきます", True),
    ("朝ご飯を食べないで", "学校へ行きました", False),
    ("朝ご飯を食べないで", "行きましょう", False),
    ("学校へは朝ご飯を食べないで", "いきましょう", False),
])
def test_negative_predicate_link_distinguishes_continuation_from_motion(left, right, protected):
    from jp_learning_platform.infrastructure.japanese_clause_links import necessary_predicate_link_offsets
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

    text = left + right
    tokens = GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text)
    morphemes = SudachiMorphologicalAnalyzer().analyze(text)
    assert len(left) not in necessary_predicate_link_offsets(text, tokens, morphemes)
    offsets = necessary_predicate_link_offsets(
        text, tokens, morphemes, protect_negative_continuation=True,
    )
    assert (len(left) in offsets) == protected


def test_recorded_nominal_list_and_complete_example_clauses():
    from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
    fixture = json.loads((Path(__file__).parents[1] /
        'data/subtitle_display_regressions/n2_2025_07_enumerated_examples.json').read_text())
    for payload, expected in zip(fixture['sentences'], fixture['expected_parts']):
        sentence = _sentence_from_payload(payload)
        parts = WordSubtitleBuilder()._display_cues(sentence)
        assert [p[0] for p in parts] == expected
        assert ''.join(p[0] for p in parts) == sentence.text
        assert all(0 < p[1].duration_seconds <= 10 for p in parts)
        assert parts[0][2] == 0 and parts[-1][3] == len(sentence.text)
        assert all(a[3] == b[2] and a[1].end_seconds == b[1].start_seconds
                   for a, b in zip(parts, parts[1:]))
