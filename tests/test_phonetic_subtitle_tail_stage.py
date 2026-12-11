import pytest

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.workflow.phonetic_subtitle_tail_stage import extension_end


@pytest.mark.parametrize(
    ("ends", "onsets", "expected"),
    [
        ((4.10, 4.11), (4.69, 4.70), 4.11),
        ((3.95, 3.96), (4.69, 4.70), None),
        ((4.10, 4.14), (4.69, 4.70), None),
        ((4.10, 4.11), (4.69, 4.74), None),
        ((4.81, 4.82), (4.91, 4.92), None),
        ((4.10, 4.11), (4.08, 4.09), None),
    ],
)
def test_extension_requires_two_agreeing_windows_and_cannot_cross_next_cue(
    ends, onsets, expected,
):
    observations = [
        {"left_end": end, "right_start": onset}
        for end, onset in zip(ends, onsets, strict=True)
    ]
    assert extension_end(observations, 4.0, 3.8, TimeRange(4.7, 5.5)) == expected


@pytest.mark.parametrize(
    ("onsets", "expected"),
    [((9.79, 9.80), 9.645), ((9.95, 9.96), None), ((9.75, 9.80), None)],
)
def test_shared_boundary_requires_late_and_consistent_onset(onsets, expected):
    from jp_learning_platform.workflow.phonetic_subtitle_tail_stage import shared_boundary

    edges = [
        {"left_end": 9.5, "right_start": onset}
        for onset in onsets
    ]
    assert shared_boundary(edges, TimeRange(9., 10.), TimeRange(10., 11.)) == expected
    assert shared_boundary(edges, TimeRange(9., 10.), TimeRange(10.1, 11.)) is None
