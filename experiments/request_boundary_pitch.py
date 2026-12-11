"""Acoustic evidence for the offline request-boundary prototype."""

import subprocess
from pathlib import Path

from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as resolver


def terminal_pitch(audio: Path, quiet_start: float) -> dict:
    """Measure the last three 80 ms windows before the local quiet interval."""
    import librosa
    import numpy as np

    start = max(0, quiet_start - 0.6)
    pcm = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", str(start), "-i", str(audio),
        "-t", "0.72", "-ac", "1", "-ar", "16000", "-f", "f32le", "-",
    ])
    samples = np.frombuffer(pcm, dtype=np.float32)
    anchor = quiet_start - start
    measurements = []
    directions = []
    for frame_length in (512, 1024):
        pitch, _, _ = librosa.pyin(
            samples, sr=16000, fmin=75, fmax=500,
            frame_length=frame_length, hop_length=160,
        )
        times = np.arange(len(pitch)) * 0.01
        medians = []
        counts = []
        for window in (3, 2, 1):
            lower = anchor - window * 0.08
            upper = lower + 0.08
            voiced = pitch[(times >= lower - 1e-9) & (times < upper - 1e-9)]
            voiced = voiced[np.isfinite(voiced)]
            counts.append(len(voiced))
            medians.append(float(np.median(voiced)) if len(voiced) >= 3 else None)
        measurements.append({"frame_length": frame_length, "hz": medians, "voiced_frames": counts})
        if None in medians:
            directions.append("unresolved")
        else:
            early, middle, late = medians
            if early <= middle < late:
                directions.append("rising")
            elif early >= middle > late:
                directions.append("falling")
            else:
                directions.append("unresolved")
    direction = directions[0] if directions[0] == directions[1] else "unresolved"
    return {"direction": direction, "measurements": measurements}


def apply_pitch_gate(label: str, left: str, right: str, audio: Path, quiet_start: float | None):
    """Require additional evidence before overriding a cross-boundary modifier."""
    if label != "split_candidate":
        return label, None
    left, right = map(resolver._compact_text, (left, right))
    offset = len(left)
    if not any(
        token.relation == "acl" and token.end <= offset <= token.head_start
        for token in resolver._sentence_dependencies(left + right)
    ):
        return label, None
    pitch = terminal_pitch(audio, quiet_start) if quiet_start is not None else {"direction": "unresolved"}
    if pitch["direction"] != "rising":
        return "attributive_conflict_without_rise", pitch
    return label, pitch
