import numpy as np
import pytest

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.infrastructure import short_response_timing
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _question_label_audio_range


@pytest.mark.parametrize("extra_burst", [False, True])
def test_question_label_audio_requires_one_isolated_burst(monkeypatch, extra_burst):
    frames = np.zeros((150, 160), dtype=np.float32)
    frames[55:115] = .1
    if extra_burst:
        frames[15:25] = .1
    monkeypatch.setattr(short_response_timing, "decode_audio_window", lambda *_: frames.ravel())
    result = _question_label_audio_range(None, TimeRange(10., 10.02), 11.)
    assert result == (None if extra_burst else TimeRange(9.61, 10.29))
