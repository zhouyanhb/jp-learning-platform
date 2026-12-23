"""Conservative veto for a recovered alignment, never a timestamp generator."""

from __future__ import annotations

# 16 kHz PCM, 10 ms analysis blocks. Two CTC hops outside each edge.
_BLOCK = 160
_GUARD = 4
_CONTEXT = 20


def assess(audio, pair):
    import numpy as np
    from jp_learning_platform.workflow.phonetic_subtitle_tail_stage import QUIET_RMS

    left, right = pair
    end = round(left.time_range.end_seconds * 16000)
    start = round(right.time_range.start_seconds * 16000)
    margin = _GUARD * _BLOCK
    if start - end < 2 * margin:
        return "neighbor conflict"
    if audio is None or end < margin or start + margin > len(audio):
        return "missing audio"

    def blocks(x):
        return np.asarray(x, dtype=float).reshape(-1, _BLOCK)

    def rms(x):
        return np.sqrt(np.mean(x * x, axis=1))

    def check(point, direction, available, failure):
        # Orient both sides from the boundary into the utterance.
        count = min(_CONTEXT, int(available * 100))
        if count < _GUARD:
            return failure
        if direction > 0:
            outside = audio[point - margin : point]
            inside = audio[point : point + count * _BLOCK]
        else:
            outside = audio[point : point + margin]
            inside = audio[point - count * _BLOCK : point][::-1]
        if not np.isfinite(inside).all() or not np.isfinite(outside).all():
            return "invalid audio"
        quiet = rms(blocks(outside))
        if quiet.max() > QUIET_RMS:
            return failure
        # Reject weak rising/falling consonant tails above the local floor.
        floor = max(1 / 32768, float(np.median(quiet)))
        if quiet.max() > 4 * floor:
            return failure
        frames = blocks(inside)
        ac = frames - frames.mean(axis=1, keepdims=True)
        levels = rms(ac)
        if levels.max() <= 1 / 32768:
            return "digital silence"
        active = levels > 4 * floor
        if not active[:_GUARD].any():
            return failure
        # Seek sustained harmonic structure, allowing aperiodic initial phones.
        for i in range(count - _GUARD + 1):
            if not active[i : i + _GUARD].all():
                continue
            x = frames[i : i + _GUARD].ravel()
            x = x - x.mean()
            corr = np.correlate(x, x, "full")[len(x) - 1 :]
            if corr[40:201].max() <= 0.5 * corr[0]:
                continue
            spectrum = abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
            peak = int(spectrum.argmax())
            # A Hann-windowed sinusoid occupies a main lobe of four bins.
            if spectrum[max(0, peak - 2) : peak + 3].sum() < 0.9 * spectrum.sum():
                return None
        return "noise or tone"

    # Require support within each exposed word, not a more distant speaker.
    tail = left.sentences[0].words[-1]
    head = right.sentences[0].words[0]
    return check(end, -1, tail.time_range.duration_seconds, "end uncertain") or check(
        start, 1, head.time_range.duration_seconds, "start uncertain"
    )
