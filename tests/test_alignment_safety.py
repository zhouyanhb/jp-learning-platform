from unittest.mock import patch
import pytest
import numpy as np
from jp_learning_platform.infrastructure import alignment_safety as safety
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from test_alignment_edge import exercise, segment


def voice(size, pitch=180, level=0.1):
    t = np.arange(size) / 16000
    return level * (np.sin(2 * np.pi * pitch * t) + 0.7 * np.sin(4 * np.pi * pitch * t))


def fixture(gap=1, pitch=180, level=0.1):
    a = WhisperXAlignerAdapter("cpu")
    r = 1 + gap
    pair = (
        segment(a, "話す", [("話す", 0, 1, 0.9)]),
        segment(a, "続く", [("続く", r, r + 1, 0.9)]),
    )
    audio = np.zeros(round((r + 1) * 16000))
    audio[:16000] = voice(16000, pitch, level)
    audio[-16000:] = voice(16000, pitch, level)
    return audio, pair


@pytest.mark.parametrize(
    "gap,pitch,level", [(0.2, 125, 0.1), (2, 220, 0.002), (10, 310, 0.2)]
)
def test_clear_two_sided(gap, pitch, level):
    audio, pair = fixture(gap, pitch, level)
    assert safety.assess(audio, pair) is None
    audio[-16000:-15680] = np.random.default_rng(3).normal(0, 0.003, 320)
    assert safety.assess(audio, pair) is None


@pytest.mark.parametrize(
    "side,reason", [(16000, "end uncertain"), (31900, "start uncertain")]
)
def test_bleed_or_transient(side, reason):
    audio, pair = fixture()
    audio[side : side + 60] = 0.03
    assert safety.assess(audio, pair) == reason
    audio[side : side + 60] = 0.001
    assert safety.assess(audio, pair) == reason


@pytest.mark.parametrize(
    "kind", ["tone", "constant", "silence", "noise", "impulse", "nan"]
)
def test_not_speech(kind):
    audio, pair = fixture()
    audio[-16000:] = {
        "tone": 0.1 * np.sin(2 * np.pi * 440 * np.arange(16000) / 16000),
        "constant": 0.0001,
        "noise": np.random.default_rng(4).normal(0, 0.05, 16000),
        "impulse": np.eye(1, 16000)[0],
        "nan": np.nan,
        "silence": 0,
    }[kind]
    assert safety.assess(audio, pair)


def test_conflicting_speakers_and_missing_audio():
    assert safety.assess(*fixture(0.03)) == "neighbor conflict"
    assert safety.assess(None, fixture()[1]) == "missing audio"


@pytest.mark.parametrize(
    "args",
    [
        ("帰ります", "明日", "の予定です", True, 2, 0.2),
        ("来週です", "新聞", "記者が集まった", True, 8, 0.8),
        ("終わりです", "自", "転車で通う", True, 3, 0.45),
        ("帰り", "ます", "明日の予定です", False, 6, 0.7),
        ("来週", "です", "新聞記者が集まった", False, 12, 0.05),
    ],
)
def test_guarded_adapter(args):
    events = []
    adapter = WhisperXAlignerAdapter(
        "cpu", edge_retry=True, boundary_safety=True, diagnostics=events
    )
    original = WhisperXAlignerAdapter._retry_split_words

    def retry(self, src, groups, pair, align, **kwargs):
        audio = kwargs["audio"]
        audio[:] = voice(len(audio))
        lo, hi = (1.75, 2 + args[4] - 0.25) if args[3] else (2.25, 2 + args[4] + 0.25)
        audio[round(lo * 16000) : round(hi * 16000)] = 0
        fixed = original(self, src, groups, pair, align, audio=audio)
        if fixed == pair:
            return fixed
        assert original(self, src, groups, fixed, align, audio=audio) == fixed
        return fixed

    with (
        patch("test_alignment_edge.wx.WhisperXAlignerAdapter", return_value=adapter),
        patch.object(WhisperXAlignerAdapter, "_retry_split_words", retry),
    ):
        assert exercise(*args)
        assert events[0] == (0, "accepted")
        with patch.object(safety, "assess", side_effect=ImportError):
            assert not exercise(*args)
        assert (0, "exception: ImportError") in events


def test_diagnostics_do_not_change_cache():
    from jp_learning_platform.workflow.subtitle_pipeline_runner import (
        _stable_configuration,
    )

    def key(**kwargs):
        return _stable_configuration(
            WhisperXAlignerAdapter("cpu", edge_retry=True, **kwargs)
        )

    assert key() == key(diagnostics=[])
    assert key() != key(boundary_safety=True)
