"""Optional, conservative recovery of unsupported edges inside an ASR parent."""

from __future__ import annotations

from dataclasses import replace
from itertools import takewhile
from jp_learning_platform.domain import TimeRange
from jp_learning_platform.infrastructure.japanese_display_syntax import (
    GinzaDisplaySyntaxAnalyzer,
)


def compact(text):
    return "".join(text.split())


def linked(tokens, offset):
    # Inside a token or a local grammatical unit. Clause-level arcs alone
    # are ambiguous across pauses and do not license a retry.
    for t in tokens:
        if t.start < offset < t.end:
            return True
        if t.relation in {
            "case",
            "aux",
            "cop",
            "fixed",
            "compound",
            "nummod",
            "det",
            "amod",
            "nmod",
            "clf",
        }:
            if min(t.start, t.head_start) < offset <= max(t.start, t.head_start):
                return True
    return False


def supported(word):
    # A majority score is a minimum support requirement, not a calibrated
    # probability of correctness. Require independent timing checks as well.
    return (
        word.confidence is not None
        and word.confidence > 0.5
        and word.time_range.duration_seconds > 0
    )


def has_signal(audio, interval: TimeRange) -> bool:
    """Veto intervals dominated by digital silence, not a speech detector.

    WhisperX decodes mono 16 kHz signed 16-bit PCM. Use model-hop frames
    and one quantization step as a floor, independent of recording gain.
    """
    import numpy as np

    start = round(interval.start_seconds * 16000)
    stop = round(interval.end_seconds * 16000)
    if audio is None or start < 0 or stop > len(audio):
        return False
    samples = audio[start:stop]
    frames = len(samples) // 320
    if not frames:
        return False
    power = np.mean(samples[: frames * 320].reshape(frames, 320) ** 2, axis=1)
    return bool(np.median(power) > (1 / 32768) ** 2)


def review(
    original, spans, pair, previous, following, align, tolerance, boundaries, signal
):
    """Return a replacement pair or a diagnostic. Never change existing anchors."""
    left, right = pair
    lw, rw = (s.sentences[0].words for s in pair)
    if (
        not lw
        or not rw
        or any(
            "".join(w.text for w in words) != compact(s.text)
            for s, words in zip(pair, (lw, rw))
        )
    ):
        return None, "incomplete words"
    if any(s.text != str(span["text"]).strip() for s, span in zip(pair, spans)):
        return None, "source mismatch"
    forward = lw[-1].confidence == 0
    if forward == (rw[0].confidence == 0):
        return None, "ambiguous or supported edges"
    donor, receiver = (lw, rw) if forward else (rw, lw)
    n = sum(
        1
        for _ in takewhile(
            lambda w: w.confidence == 0, reversed(donor) if forward else donor
        )
    )
    if n == len(donor):
        return None, "whole span"
    lost = donor[-n:] if forward else donor[:n]
    anchor = donor[-n - 1] if forward else donor[n]
    near = receiver[0] if forward else receiver[-1]
    if not supported(anchor) or not supported(near):
        return None, "weak anchor"
    fragment = "".join(w.text for w in lost)
    a, b = (str(s["text"]) for s in spans)
    if a[-1:].isspace() or b[:1].isspace():
        return None, "explicit break"
    if forward:
        if not a.endswith(fragment):
            return None, "text"
        texts = (a[: -len(fragment)], fragment + b)
    else:
        if not b.startswith(fragment):
            return None, "text"
        texts = (a + fragment, b[len(fragment) :])
    if (
        not all(t.strip() for t in texts)
        or texts[0][-1].isspace()
        or texts[1][0].isspace()
    ):
        return None, "empty or spaced"
    raw = tuple(w for s in original.sentences for w in s.words)
    text = compact(original.text)
    offsets = {0: 0}
    pos = 0
    for i, w in enumerate(raw, 1):
        pos += len(w.text)
        offsets[pos] = i
    if "".join(w.text for w in raw) != text:
        return None, "source mismatch"
    # Identify this particular split by source word timing, even for repeated text.
    from .whisperx_aligner import _MIN_ALIGNMENT_SPLIT_GAP_SECONDS

    cuts = [
        p
        for p, i in offsets.items()
        if 0 < i < len(raw)
        and raw[i].time_range.start_seconds - raw[i - 1].time_range.end_seconds
        >= _MIN_ALIGNMENT_SPLIT_GAP_SECONDS
        and spans[0]["start"] <= raw[i - 1].time_range.end_seconds <= spans[0]["end"]
        and spans[1]["start"] <= raw[i].time_range.start_seconds <= spans[1]["end"]
    ]
    if len(cuts) != 1:
        return None, "uncertain source"
    old = cuts[0]
    new = old + (-1 if forward else 1) * len(fragment)
    lo, hi = sorted((old, new))
    if new not in offsets or text[lo:hi] != fragment or not 0 < lo < hi < len(text):
        return None, "partial ASR word"
    i, j = offsets[lo], offsets[hi]
    if any(w.confidence is None for w in raw[i - 1 : j + 1]) or max(
        w.confidence for w in raw[i:j]
    ) >= min(raw[i - 1].confidence, raw[j].confidence):
        return None, "no ASR confidence trough"
    tokens = GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text)
    if (
        not tokens
        or tokens[0].start != 0
        or tokens[-1].end != len(text)
        or any(x.end != y.start for x, y in zip(tokens, tokens[1:]))
        or not linked(tokens, old)
        or any(
            t.start < new < t.end
            or min(t.start, t.head_start) < new <= max(t.start, t.head_start)
            for t in tokens
        )
    ):
        return None, "syntax"
    dest = int(forward)
    span = spans[dest]
    start = max(previous, original.time_range.start_seconds, span["start"])
    end = min(following, original.time_range.end_seconds, span["end"])
    if end <= start:
        return None, "empty interval"
    trial = align([dict(start=start, end=end, text=texts[dest])])
    if len(trial) != 1 or trial[0].text != texts[dest].strip():
        return None, "retry text"
    words = trial[0].sentences[0].words
    if tuple(w.text for w in words) != tuple(
        w.text for w in (lost + receiver if forward else receiver + lost)
    ):
        return None, "retry tokenization"
    moved, stable = (words[:n], words[n:]) if forward else (words[-n:], words[:-n])
    if not all(
        supported(w) and TimeRange(start, end).contains(w.time_range) for w in moved
    ):
        return None, "acoustic support"
    if any(
        supported(old_word)
        and (
            not supported(other)
            or abs(old_word.time_range.start_seconds - other.time_range.start_seconds)
            > tolerance
            or abs(old_word.time_range.end_seconds - other.time_range.end_seconds)
            > tolerance
        )
        for old_word, other in zip(receiver, stable)
    ):
        return None, "anchor drift"
    if not all(signal(w.time_range) for w in moved):
        return None, "insufficient waveform"
    chain = moved + (near,) if forward else (near,) + moved
    if any(
        not 0 <= y.time_range.start_seconds - x.time_range.end_seconds <= tolerance
        for x, y in zip(chain, chain[1:])
    ):
        return None, "discontinuous recovery"
    groups = (lw[:-n], moved + rw) if forward else (lw + moved, rw[n:])
    all_words = groups[0] + groups[1]
    if (
        all_words[0].time_range.start_seconds < previous
        or all_words[-1].time_range.end_seconds > following
        or any(w.time_range.duration_seconds <= 0 for w in all_words)
        or any(
            x.time_range.end_seconds > y.time_range.start_seconds
            for x, y in zip(all_words, all_words[1:])
        )
    ):
        return None, "invalid timeline"
    result = []
    for s, t, ws in zip(pair, texts, groups):
        t = t.strip()
        r = TimeRange(ws[0].time_range.start_seconds, ws[-1].time_range.end_seconds)
        sentence = replace(
            s.sentences[0],
            text=t,
            time_range=r,
            words=ws,
            asr_boundary_word_indexes=boundaries(t, ws),
        )
        result.append(replace(s, text=t, time_range=r, sentences=(sentence,)))
    return tuple(result), "supported recovery"
