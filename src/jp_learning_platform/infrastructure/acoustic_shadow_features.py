"""Boundary feature measurements for the read-only acoustic Shadow Observer.

Only frozen algorithms are used:

* activity regions and candidate spans come from Round 26B ``acoustic_core``;
* the multi-scale probe widths and the descriptive statistics come from
  Round 28A ``candidate_feature_diagnostics``.

The Round 28A module is not imported directly. It performs ``ffmpeg`` decodes
and joins manual review labels at import time, and the observer may not do
either. Its measurement *rules* are re-expressed here verbatim so the numbers
remain comparable with the frozen diagnostics, and its source hash is recorded
so a later round can re-prove the transcription. No new formula, threshold, or
weight is introduced.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Sequence

import numpy as np

# Round 28A candidate_feature_diagnostics.py:20
PROBE_MS: tuple[int, ...] = (10, 20, 40, 80)

# Round 28A candidate_feature_diagnostics.py:40 -- same measurement scale as the
# Round 26 detector, with no thresholding.
PROBE_WINDOW_SAMPLES = 320
PROBE_HOP_SAMPLES = 160

HIGH_BAND_HZ = 3000.0

# The frozen V2-A ranker compares head_rms_80 + tail_rms_80 only.
BOUNDARY_PROBE_MS = 80


class AcousticShadowFeatureError(RuntimeError):
    """Raised when a feature cannot be measured from the supplied evidence."""


@dataclass(frozen=True, slots=True)
class BoundaryFeature:
    """Descriptive statistics over one probe segment. No classification."""

    samples: int
    rms: float
    rms_over_window_peak_rms: float | None
    peak: float
    zero_crossing_rate: float | None
    high_band_energy_fraction: float | None

    def describe(self) -> dict[str, object]:
        return {
            "samples": self.samples,
            "rms": self.rms,
            "rms_over_window_peak_rms": self.rms_over_window_peak_rms,
            "peak": self.peak,
            "zero_crossing_rate": self.zero_crossing_rate,
            "high_band_energy_fraction": self.high_band_energy_fraction,
        }


@dataclass(frozen=True, slots=True)
class ProbeEvidence:
    """Every probe width measured for one candidate, plus window context."""

    window_peak_rms: float
    head: dict[int, BoundaryFeature | None]
    tail: dict[int, BoundaryFeature | None]

    def boundary_features(self) -> tuple[float | None, float | None, bool]:
        """Return ``(head_rms_80, tail_rms_80, complete)`` for the frozen ranker.

        The quantities the frozen V2-A ranker compares are
        ``rms_over_window_peak_rms`` (see
        ``round28g_shadow_ranker.run`` -> ``features[...]['tight_reference_
        probes']['80']['head_outside']['rms_over_window_peak_rms']``), so this
        returns that ratio and not the raw RMS. Returning raw RMS here would
        silently change the ranking basis.

        ``complete`` is ``False`` when either side is missing or non-finite. The
        caller must treat an incomplete measurement as missing evidence, never
        as a clean boundary.
        """
        head = self.head.get(BOUNDARY_PROBE_MS)
        tail = self.tail.get(BOUNDARY_PROBE_MS)
        if head is None or tail is None:
            return None, None, False
        head_value = head.rms_over_window_peak_rms
        tail_value = tail.rms_over_window_peak_rms
        if head_value is None or tail_value is None:
            return None, None, False
        if not (isfinite(head_value) and isfinite(tail_value)):
            return None, None, False
        return float(head_value), float(tail_value), True

    def describe(self) -> dict[str, object]:
        return {
            "window_peak_rms": self.window_peak_rms,
            "probe_ms": list(PROBE_MS),
            "head": {str(ms): (None if v is None else v.describe())
                     for ms, v in self.head.items()},
            "tail": {str(ms): (None if v is None else v.describe())
                     for ms, v in self.tail.items()},
        }


def _ms_to_samples(sample_rate: int, milliseconds: int) -> int:
    """Convert milliseconds to integer samples at the given sample rate.
    
    Issue 2 fix: Ensure measurement windows use their true probe widths
    (10/20/40/80ms) instead of accidentally using 1280 samples everywhere.
    
    For 16kHz: 10ms=160, 20ms=320, 40ms=640, 80ms=1280 samples.
    """
    if sample_rate <= 0:
        raise AcousticShadowFeatureError("Sample rate must be positive.")
    return max(1, int(sample_rate) * int(milliseconds) // 1000)


def stats(
    segment: np.ndarray,
    reference_rms: float,
    sample_rate: int,
) -> BoundaryFeature | None:
    """Transcription of Round 28A ``stats()``. Descriptive features only.

    Returns ``None`` for an empty segment, matching the frozen behavior.
    """
    if segment is None or len(segment) == 0:
        return None

    values = np.asarray(segment, dtype=np.float64)
    rms = float(np.sqrt(np.mean(values * values)))
    peak = float(np.max(np.abs(values)))
    if len(values) > 1:
        zero_crossing_rate = float(
            np.count_nonzero(np.signbit(values[1:]) != np.signbit(values[:-1]))
            / (len(values) - 1)
        )
    else:
        zero_crossing_rate = None

    power = abs(
        np.fft.rfft((values - values.mean()) * np.hanning(len(values)))
    ) ** 2
    total = float(power.sum())
    if total > 0:
        frequencies = np.fft.rfftfreq(len(values), 1 / sample_rate)
        high_band_energy_fraction = float(power[frequencies >= HIGH_BAND_HZ].sum() / total)
    else:
        high_band_energy_fraction = None

    return BoundaryFeature(
        samples=int(len(values)),
        rms=rms,
        rms_over_window_peak_rms=(rms / reference_rms if reference_rms > 0 else None),
        peak=peak,
        zero_crossing_rate=zero_crossing_rate,
        high_band_energy_fraction=high_band_energy_fraction,
    )


def peak_rms(pcm: np.ndarray) -> float:
    """Transcription of Round 28A ``peak_rms()``. Measurement, not thresholding."""
    length = len(pcm)
    if length == 0:
        raise AcousticShadowFeatureError("Cannot measure peak RMS of an empty window.")

    starts = range(0, max(1, length - PROBE_WINDOW_SAMPLES + 1), PROBE_HOP_SAMPLES)
    peaks = [
        float(
            np.sqrt(
                np.mean(
                    pcm[i:i + PROBE_WINDOW_SAMPLES].astype(np.float64) ** 2
                )
            )
        )
        for i in starts
        if i + PROBE_WINDOW_SAMPLES <= length
    ]
    if not peaks:
        # The window is shorter than one probe; fall back to the full window RMS
        # rather than inventing a value.
        return float(np.sqrt(np.mean(np.asarray(pcm, dtype=np.float64) ** 2)))
    return max(peaks)


def measure_probe(
    window_samples: np.ndarray,
    *,
    sample_rate: int,
    head_start: int,
    head_end: int,
    tail_start: int,
    tail_end: int,
    tight_reference_rms: float | None = None,
) -> ProbeEvidence:
    """Measure head and tail probes at every frozen probe width.

    Offsets are local to ``window_samples``; head_end and tail_start name
    the candidate boundaries. Each width is checked independently. Following the
    frozen Round 28A convention (``probe()`` returns ``None`` when
    ``not 0 <= lo < hi <= len(pcm)``), an offset outside the window yields a
    ``None`` entry for that width instead of a clamped or padded value: missing
    context is unknown, never silently manufactured.

    The ``tight_reference_rms`` parameter supplies a shared reference RMS from
    the union of valid candidate ranges ±80ms (frozen Round 28D rule). When
    absent, falls back to peak RMS of the entire window.
    """
    if sample_rate <= 0:
        raise AcousticShadowFeatureError("Sample rate must be positive.")
    if window_samples.ndim != 1 or len(window_samples) == 0:
        raise AcousticShadowFeatureError("Probe window must be non-empty 1-D PCM.")
    if not np.isfinite(window_samples).all():
        raise AcousticShadowFeatureError("Probe window contains non-finite samples.")

    reference_rms = tight_reference_rms if tight_reference_rms is not None else peak_rms(window_samples)

    head: dict[int, BoundaryFeature | None] = {}
    tail: dict[int, BoundaryFeature | None] = {}
    # Keyed by probe width in milliseconds so that boundary_features() (which
    # looks up BOUNDARY_PROBE_MS == 80) and describe() (which serializes str(ms))
    # agree on the key convention. The sample width is only used internally to
    # size the _frozen_probe span.
    for milliseconds in PROBE_MS:
        width = _ms_to_samples(sample_rate, milliseconds)
        head[milliseconds] = _frozen_probe(window_samples, head_end - width, head_end, width,
                                           reference_rms, sample_rate)
        tail[milliseconds] = _frozen_probe(window_samples, tail_start, tail_start + width, width,
                                           reference_rms, sample_rate)

    return ProbeEvidence(
        window_peak_rms=reference_rms,
        head=head,
        tail=tail,
    )


def _frozen_probe(
    window_samples: np.ndarray,
    low: int,
    high: int,
    width: int,
    reference_rms: float,
    sample_rate: int,
) -> BoundaryFeature | None:
    """Transcription of Round 28A ``probe()``: out-of-range is ``None``.

    ``low``/``high`` name a span of exactly ``width`` samples that must fit
    inside the window. The frozen code truncates to ``width`` at the call site
    (``probe(pcm, a-n, a, ref)``), so the caller supplies the exact span.
    """
    if high - low != width or not 0 <= low < high <= len(window_samples):
        return None
    return stats(window_samples[low:high], reference_rms, sample_rate)


def probe_offsets(
    *,
    sample_rate: int,
    candidate_start_sample: int,
    candidate_end_sample_exclusive: int,
    window_start_sample: int,
    window_end_sample_exclusive: int,
) -> tuple[tuple[int, int], tuple[int, int]]:
    """Return local 80ms outside spans from global candidate/window coordinates.

    A valid boundary may have an outside span beyond the window. Preserve
    that span so each narrower probe can independently check its own bounds.
    An invalid candidate yields sentinel spans, never a clamped measurement.
    """
    width = _ms_to_samples(sample_rate, BOUNDARY_PROBE_MS)
    start = int(window_start_sample)
    end = int(window_end_sample_exclusive)
    a = int(candidate_start_sample)
    b = int(candidate_end_sample_exclusive)
    if not start <= a < b <= end:
        return (-1, -1), (-1, -1)
    a -= start
    b -= start
    return (a - width, a), (b, b + width)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def region_describe(regions: Sequence[Any]) -> list[dict[str, object]]:
    """Serialize frozen ``AcousticRegion`` objects for the report."""
    return [
        {
            "start_sample": int(region.start_sample),
            "end_sample_exclusive": int(region.end_sample_exclusive),
            "duration_samples": int(region.duration_samples),
            "peak_rms": float(region.peak_rms),
            "mean_rms": float(region.mean_rms),
            "threshold": float(region.threshold),
            "touches_window_edge": bool(region.touches_window_edge),
        }
        for region in regions
    ]


def candidate_describe(candidates: Sequence[Any]) -> list[dict[str, object]]:
    """Serialize frozen ``CandidateSpan`` objects for the report."""
    return [
        {
            "start_sample": int(candidate.start_sample),
            "end_sample_exclusive": int(candidate.end_sample_exclusive),
            "duration_samples": int(candidate.duration_samples),
            "generation_method": str(candidate.generation_method),
            "source_threshold": float(candidate.source_threshold),
            "touches_window_edge": bool(candidate.touches_window_edge),
            "anchor_coverage_risk": bool(candidate.anchor_coverage_risk),
            "adjacent_region_risk": bool(candidate.adjacent_region_risk),
        }
        for candidate in candidates
    ]


__all__ = [
    "BOUNDARY_PROBE_MS",
    "HIGH_BAND_HZ",
    "PROBE_MS",
    "AcousticShadowFeatureError",
    "BoundaryFeature",
    "ProbeEvidence",
    "candidate_describe",
    "measure_probe",
    "peak_rms",
    "probe_offsets",
    "region_describe",
    "stats",
]
