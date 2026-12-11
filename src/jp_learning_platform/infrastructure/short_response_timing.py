"""Conservative display-only end trimming using recorded audio energy."""
from pathlib import Path
import subprocess
import numpy as np


def decode_audio_window(source_path: Path, start: float, end: float):
    """16 kHz mono samples of ``[start, end]``, or ``None`` when decoding is impossible."""
    if not source_path.is_file() or end - start > 30:
        return None
    try:
        result = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(start), '-t', str(end-start),
            '-i', str(source_path), '-ac', '1', '-ar', '16000', '-f', 'f32le', 'pipe:1'],
            capture_output=True, check=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return np.frombuffer(result.stdout, dtype='<f4')


def detect_short_response_end(source_path: Path, start: float, end: float, earliest_end: float | None = None) -> float | None:
    """Require a stable quiet tail after audible speech; never extend timing."""
    samples = decode_audio_window(source_path, start, end)
    if samples is None:
        return None
    return quiet_tail_end(samples, start, end, earliest_end)


def quiet_tail_end(samples, start, end, earliest_end=None):
    frame = 320  # 20 ms; do not cut before the last aligned lexical word.
    count = len(samples) // frame
    if count < 25:
        return None
    rms = np.sqrt(np.mean(samples[:count*frame].reshape(count, frame) ** 2, axis=1))
    peak = float(rms.max())
    if peak < .002:
        return None
    active = np.flatnonzero(rms > max(.0005, peak * .04))
    if len(active) < 5:
        return None
    minimum = max(.15, (earliest_end or start + .15) - start)
    quiet_start = None
    for index, energy in enumerate(rms):
        if index * .02 < minimum or energy > max(.0005, peak * .04):
            quiet_start = None
            continue
        if quiet_start is None:
            quiet_start = index
        if (index - quiet_start + 1) * .02 >= .4:
            # A later burst may be the next utterance hidden inside a stretched
            # ASR word. A sustained pause after the final lexical onset ends
            # this short response; later speech must not extend it again.
            return min(end, start + quiet_start * .02 + .10)
    return None
