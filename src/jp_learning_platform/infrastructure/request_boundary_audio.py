"""Local acoustic evidence for recovering unmarked request boundaries."""

from pathlib import Path

import numpy as np

from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window


def request_pause(source: Path, final_word_start: float, right_start: float) -> float | None:
    """Return the start of a sustained quiet interval ending near the ASR edge."""
    if right_start - final_word_start < .45:
        return None
    samples = decode_audio_window(source, final_word_start, right_start)
    if samples is None:
        return None
    frame_count = len(samples) // 160
    frames = samples[:frame_count * 160].reshape(-1, 160)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    quiet = rms < 10 ** (-50 / 20)
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    for start, end in reversed(tuple(zip(edges[::2], edges[1::2]))):
        if right_start - (final_word_start + end * .01) <= .080001 and end - start >= 45:
            return final_word_start + start * .01
    return None


def has_terminal_rise(source: Path, quiet_start: float) -> bool:
    """Require a rise in the voiced material immediately before the quiet interval."""
    try:
        from librosa import pyin
    except ImportError:
        return False
    start = max(0., quiet_start - .6)
    samples = decode_audio_window(source, start, quiet_start + .12)
    if samples is None or len(samples) < 1024:
        return False
    anchor = quiet_start - start
    for frame_length in (512, 1024):
        pitch, _, _ = pyin(
            samples, sr=16000, fmin=75, fmax=500,
            frame_length=frame_length, hop_length=160,
        )
        times = np.arange(len(pitch)) * .01
        medians = []
        for window in (3, 2, 1):
            lower = anchor - window * .08
            upper = lower + .08
            voiced = pitch[(times >= lower - 1e-9) & (times < upper - 1e-9)]
            voiced = voiced[np.isfinite(voiced)]
            if len(voiced) < 3:
                return False
            medians.append(float(np.median(voiced)))
        early, middle, late = medians
        # Ignore rises of less than one semitone in the final window.
        if early > middle or late < middle * 2 ** (1 / 12):
            return False
    return True
