from types import SimpleNamespace

import pytest

from jp_learning_platform.domain.models import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.acoustic_merge_veto import eligible_cases, supports_veto


from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    _restore_acoustic_veto_edges,
)


def window(relation="different", score=.65, margin=.20):
    side = dict(margin=margin, ranking=[("speaker", score)])
    return dict(relation=relation, sides={"left": side, "right": side})


@pytest.mark.parametrize(
    ("observations", "expected"),
    [
        ([window(), window()], True),
        ([window()], False),
        ([window(), window("same")], False),
        ([window(), window(score=.24)], False),
        ([window(), window(margin=.09)], False),
        ([window(), window(margin=None)], False),
    ],
)
def test_acoustic_veto_needs_two_confident_handoffs(observations, expected):
    assert supports_veto(observations) is expected


@pytest.mark.parametrize("left_text", ["確認します", "先に進めますが", "終わりました"])
def test_candidates_use_recorded_edges_without_a_word_ending_gate(tmp_path, left_text):
    def sentence(value, start, end):
        span = TimeRange(start, end)
        return Sentence(value, span, (Word(value, span),))

    left = sentence(left_text, 1, 3)
    right = sentence("こちらへどうぞ", 3.5, 5)
    other = sentence("少しお待ちください", 6, 8)
    request = SimpleNamespace(
        source_path=tmp_path / "audio.wav",
        segments=[SimpleNamespace(sentences=(item,)) for item in (left, right, other)],
    )
    merge = SimpleNamespace(
        left_end_seconds=3, right_start_seconds=3.5, gap_seconds=.5,
        left_text=left_text, evidence=(), reason="another_merge_reason",
    )

    cases = eligible_cases(request, [merge])
    assert [(case["left_range"], case["right_range"]) for case in cases] == [
        ([1, 3], [3.5, 5])
    ]
    assert eligible_cases(request, []) == []


@pytest.mark.parametrize("right_end, restored", [(3.2, False), (4.5, True)])
def test_restore_does_not_create_short_sentence_fragment(right_end, restored):
    left = Word("分かりました", TimeRange(0, 2))
    right = Word("次の方", TimeRange(3, right_end))
    following = Word("お願いします", TimeRange(4.5, 6))
    full_span = TimeRange(0, 6)
    original = (Segment(0, "分かりました次の方お願いします", full_span, (
        Sentence(left.text, left.time_range, (left,)),
        Sentence("次の方お願いします", TimeRange(3, 6), (right, following)),
    )),)
    resolved_words = (left, right, following) if restored else (left, right)
    merged = Sentence("".join(word.text for word in resolved_words),
                      TimeRange(0, resolved_words[-1].time_range.end_seconds),
                      resolved_words, asr_boundary_word_indexes=(1,))
    segments = (Segment(0, "分かりました次の方お願いします", full_span, (merged,)),)
    merge = SimpleNamespace(left_end_seconds=2, right_start_seconds=3)

    result, decisions = _restore_acoustic_veto_edges(segments, original, (merge,), {(2, 3)})

    assert bool(decisions) is restored
    assert len(result[0].sentences) == (2 if restored else 1)
    assert tuple(word for sentence in result[0].sentences for word in sentence.words) == resolved_words
