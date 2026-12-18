"""Round 26B: Acoustic Activity Region Detection and Candidate Span Generation.

Pure algorithm modules for computing local acoustic windows, detecting
activity regions via RMS envelope, and generating pronunciation candidate spans.
No dependency on sample_id, exam year, specific Japanese words, known time ranges,
or human annotations.
"""

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import torch


@dataclass
class LocalWindow:
    """Local search window boundaries."""
    start_sample: int
    end_sample_exclusive: int
    
    @property
    def duration_samples(self) -> int:
        return self.end_sample_exclusive - self.start_sample
    
    def __len__(self) -> int:
        return self.duration_samples


@dataclass
class AcousticRegion:
    """Detected acoustic activity region."""
    start_sample: int
    end_sample_exclusive: int
    peak_rms: float
    mean_rms: float
    threshold: float
    touches_window_edge: bool
    
    @property
    def duration_samples(self) -> int:
        return self.end_sample_exclusive - self.start_sample


@dataclass
class CandidateSpan:
    """Generated candidate span for pronunciation alignment."""
    start_sample: int
    end_sample_exclusive: int
    generation_method: str
    source_threshold: float
    included_regions: list[int]
    base_region_indices: list[int]
    extends_before: int
    extends_after: int
    touches_window_edge: bool
    anchor_coverage_risk: bool
    adjacent_region_risk: bool
    source_mapping: dict = field(default_factory=dict)
    
    @property
    def duration_samples(self) -> int:
        return self.end_sample_exclusive - self.start_sample
    
    def __len__(self) -> int:
        return self.duration_samples


class LocalWindowBuilder:
    """Builds local search windows from word time ranges.
    
    Does NOT read human-confirmed correct candidate ranges.
    """
    
    def __init__(
        self,
        sample_rate: int,
        expand_ms: float = 500.0,
        max_window_duration_ms: Optional[float] = None,
    ):
        """
        Args:
            sample_rate: Audio sample rate in Hz.
            expand_ms: Expansion amount on each side in milliseconds. Default 500ms.
            max_window_duration_ms: Optional maximum window duration in ms.
        """
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        if expand_ms < 0:
            raise ValueError(f"expand_ms must be non-negative, got {expand_ms}")
        if max_window_duration_ms is not None and max_window_duration_ms <= 0:
            raise ValueError(f"max_window_duration_ms must be positive, got {max_window_duration_ms}")
        
        self.sample_rate = sample_rate
        self.expand_samples = int(sample_rate * expand_ms / 1000.0)
        self.max_window_duration_samples = (
            int(sample_rate * max_window_duration_ms / 1000.0)
            if max_window_duration_ms is not None
            else None
        )
    
    def build_window(
        self,
        target_start_time: float,
        target_end_time: float,
        repeat_start_time: float,
        repeat_end_time: float,
        total_audio_duration: float,
    ) -> LocalWindow:
        """Build local search window from input time ranges.
        
        Args:
            target_start_time: Start time of original target word in seconds.
            target_end_time: End time of original target word in seconds.
            repeat_start_time: Start time of related repeated word in seconds.
            repeat_end_time: End time of related repeated word in seconds.
            total_audio_duration: Total audio duration in seconds.
            
        Returns:
            LocalWindow with integer sample boundaries.
            
        Raises:
            ValueError: If inputs are invalid or hull exceeds max window.
        """
        if target_start_time < 0 or target_end_time < 0:
            raise ValueError("Time values must be non-negative")
        if repeat_start_time < 0 or repeat_end_time < 0:
            raise ValueError("Time values must be non-negative")
        if target_start_time >= target_end_time:
            raise ValueError(
                f"target_start_time {target_start_time} must be < target_end_time {target_end_time}"
            )
        if repeat_start_time >= repeat_end_time:
            raise ValueError(
                f"repeat_start_time {repeat_start_time} must be < repeat_end_time {repeat_end_time}"
            )
        if total_audio_duration <= 0:
            raise ValueError(f"total_audio_duration must be positive, got {total_audio_duration}")
        
        if not all(math.isfinite(v) for v in (
            target_start_time, target_end_time, repeat_start_time,
            repeat_end_time, total_audio_duration,
        )):
            raise ValueError("Time values must be finite")
        hull_start = min(target_start_time, repeat_start_time)
        hull_end = max(target_end_time, repeat_end_time)
        total_samples = round(total_audio_duration * self.sample_rate)
        # Round the hull outwards; never truncate a target to satisfy the cap.
        hs = math.floor(hull_start * self.sample_rate)
        he = math.ceil(hull_end * self.sample_rate)
        if hull_end > total_audio_duration or he > total_samples:
            raise ValueError("Original target hull exceeds audio duration")
        limit = self.max_window_duration_samples
        if limit is not None and he - hs > limit:
            raise ValueError("Original target hull exceeds maximum allowed window")
        left = min(self.expand_samples, hs)
        right = min(self.expand_samples, total_samples - he)
        if limit is not None and he - hs + left + right > limit:
            budget = limit - (he - hs)
            l = min(left, budget // 2)
            r = min(right, budget - l)
            l = min(left, budget - r)
            left, right = l, r
        start_sample, end_sample = hs - left, he + right
        if start_sample >= end_sample:
            raise ValueError("Empty window")
        return LocalWindow(start_sample, end_sample)


class AcousticRegionDetector:
    """Detects acoustic activity regions using RMS envelope analysis.
    
    Parameters follow validated experimental settings:
    - 20ms window size
    - 10ms step size
    - Relative thresholds at 1%, 3%, 5% of max RMS
    """
    
    def __init__(
        self,
        sample_rate: int,
        window_ms: float = 20.0,
        step_ms: float = 10.0,
        thresholds: list[float] = None,
    ):
        """
        Args:
            sample_rate: Audio sample rate in Hz.
            window_ms: Analysis window size in milliseconds. Default 20ms.
            step_ms: Analysis step size in milliseconds. Default 10ms.
            thresholds: List of relative thresholds (0-1) of max RMS. Default [0.01, 0.03, 0.05].
        """
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        if window_ms <= 0:
            raise ValueError(f"window_ms must be positive, got {window_ms}")
        if step_ms <= 0:
            raise ValueError(f"step_ms must be positive, got {step_ms}")
        
        self.sample_rate = sample_rate
        self.window_samples = math.ceil(sample_rate * window_ms / 1000.0)
        self.step_samples = math.ceil(sample_rate * step_ms / 1000.0)
        self.thresholds = thresholds if thresholds is not None else [0.01, 0.03, 0.05]
        
        if self.window_samples <= 0:
            raise ValueError(
                f"window_samples must be positive after conversion, got {self.window_samples} "
                f"(window_ms={window_ms}, sample_rate={sample_rate})"
            )
        if self.step_samples <= 0:
            raise ValueError(
                f"step_samples must be positive after conversion, got {self.step_samples} "
                f"(step_ms={step_ms}, sample_rate={sample_rate})"
            )
        
        for threshold in self.thresholds:
            if threshold <= 0 or threshold >= 1:
                raise ValueError(f"threshold must be in (0, 1), got {threshold}")
    
    def _analysis_windows(self, n: int) -> list[tuple[int, int]]:
        if n == 0:
            return []
        if n <= self.window_samples:
            return [(0, n)]
        last_start = n - self.window_samples
        starts = list(range(0, last_start + 1, self.step_samples))
        if starts[-1] != last_start:
            starts.append(last_start)
        return [(start, start + self.window_samples) for start in starts]

    def compute_rms_envelope(self, pcm: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return RMS and centers, including short PCM and the final audio sample."""
        if pcm.ndim != 1:
            raise ValueError("pcm must be 1D")
        if not np.isfinite(pcm).all():
            raise ValueError("PCM contains NaN or Inf values")
        windows = self._analysis_windows(len(pcm))
        rms = np.asarray([np.sqrt(np.mean(pcm[a:b].astype(np.float64) ** 2))
                          for a, b in windows], dtype=np.float64)
        centers = np.asarray([(a + b) // 2 for a, b in windows], dtype=np.int64)
        return rms, centers

    def detect_regions(self, pcm: np.ndarray, threshold: float) -> list[AcousticRegion]:
        """Union only touching/overlapping active analysis windows."""
        if not math.isfinite(threshold) or not 0 < threshold < 1:
            raise ValueError("threshold must be in (0, 1)")
        rms, _ = self.compute_rms_envelope(pcm)
        if len(rms) == 0 or rms.max() <= 0:
            return []
        active = [(a, b, float(v)) for (a, b), v in
                  zip(self._analysis_windows(len(pcm)), rms)
                  if v >= threshold * rms.max()]
        regions = []
        start, end, values = active[0][0], active[0][1], [active[0][2]]
        for a, b, v in active[1:]:
            if a <= end:
                end = max(end, b)
                values.append(v)
            else:
                regions.append(AcousticRegion(start, end, max(values),
                    sum(values) / len(values), threshold, start == 0 or end == len(pcm)))
                start, end, values = a, b, [v]
        regions.append(AcousticRegion(start, end, max(values),
            sum(values) / len(values), threshold, start == 0 or end == len(pcm)))
        return regions

    def detect_all_regions(self, pcm: np.ndarray) -> dict[float, list[AcousticRegion]]:
        """Detect activity regions for all configured thresholds.
        
        Args:
            pcm: 1D float32 PCM array.
            
        Returns:
            Dictionary mapping threshold to list of AcousticRegion.
        """
        result = {}
        for threshold in self.thresholds:
            result[threshold] = self.detect_regions(pcm, threshold)
        return result


class AcousticSpanCandidateGenerator:
    """Generates candidate spans from acoustic regions and CTC anchors.
    
    Does NOT use fixed 30ms or 40ms intervals as automatic attribution rules.
    Does NOT stitch discontinuous PCM into candidates.
    """
    
    def __init__(
        self,
        max_extend_before: int = 3,
        max_extend_after: int = 3,
        max_candidate_duration_samples: Optional[int] = None,
    ):
        """
        Args:
            max_extend_before: Maximum number of adjacent regions to include before base.
            max_extend_after: Maximum number of adjacent regions to include after base.
            max_candidate_duration_samples: Optional maximum candidate duration in samples.
        """
        if max_extend_before < 0:
            raise ValueError(f"max_extend_before must be non-negative, got {max_extend_before}")
        if max_extend_after < 0:
            raise ValueError(f"max_extend_after must be non-negative, got {max_extend_after}")
        if max_candidate_duration_samples is not None and max_candidate_duration_samples <= 0:
            raise ValueError(f"max_candidate_duration_samples must be positive, got {max_candidate_duration_samples}")
        
        self.max_extend_before = max_extend_before
        self.max_extend_after = max_extend_after
        self.max_candidate_duration_samples = max_candidate_duration_samples
    
    def generate_candidates(
        self, local_pcm: np.ndarray, global_start_sample: int,
        regions: list[AcousticRegion], anchor_samples: list[int],
    ) -> list[CandidateSpan]:
        """Regions are local, anchors and returned spans global, all half-open.

        Each threshold is processed independently. Empty output means no legal
        candidate; the caller must record an uncertain/no-candidate result.
        No candidate is asserted to contain a complete pronunciation.
        """
        if not anchor_samples:
            raise ValueError("anchor_samples cannot be empty")
        if local_pcm.ndim != 1 or len(local_pcm) == 0:
            raise ValueError("local_pcm cannot be empty and must be 1D")
        if not np.isfinite(local_pcm).all():
            raise ValueError("PCM contains NaN or Inf values")
        if not isinstance(global_start_sample, (int, np.integer)) or isinstance(global_start_sample, (bool, np.bool_)) or global_start_sample < 0:
            raise ValueError("global_start_sample must be a non-negative integer")
        if any(not isinstance(a, (int, np.integer)) or isinstance(a, (bool, np.bool_)) for a in anchor_samples):
            raise ValueError("anchor samples must be integers")
        n = len(local_pcm)
        anchors = [int(a) - int(global_start_sample) for a in anchor_samples]
        lo, hi = min(anchors), max(anchors)
        if lo < 0 or hi >= n:
            raise ValueError("Anchor sample outside local window")
        groups = {}
        for r in regions:
            if not (0 <= r.start_sample < r.end_sample_exclusive <= n):
                raise ValueError("Region exceeds local window or has invalid range")
            if not all(isinstance(v, (int, np.integer)) and not isinstance(v, (bool, np.bool_)) for v in (r.start_sample, r.end_sample_exclusive)):
                raise ValueError("Region boundaries must be integers")
            if not math.isfinite(r.threshold) or not 0 < r.threshold < 1:
                raise ValueError("Invalid region threshold")
            groups.setdefault(r.threshold, []).append(r)
        seen = {}
        for threshold, group in sorted(groups.items()):
            group = sorted(group, key=lambda r: (r.start_sample, r.end_sample_exclusive))
            # A detector emits disjoint unions within each threshold. Reject
            # ambiguous overlaps supplied by external callers rather than mixing indices.
            if any(a.end_sample_exclusive > b.start_sample for a, b in zip(group, group[1:])):
                raise ValueError("Overlapping activity regions within one threshold")
            hits = [i for i, r in enumerate(group) if r.start_sample <= hi and r.end_sample_exclusive > lo]
            if hits:
                bases = [(hits[0], hits[-1])]
            else:
                left = [i for i, r in enumerate(group) if r.end_sample_exclusive <= lo]
                right = [i for i, r in enumerate(group) if r.start_sample > hi]
                # Nearest regions on either side, not all distant regions.
                # When both exist, keep a bracketing base and one-sided alternatives.
                bases = []
                if left and right:
                    bases.append((left[-1], right[0]))
                if left:
                    bases.append((left[-1], left[-1]))
                if right:
                    bases.append((right[0], right[0]))
            risk = any(not any(r.start_sample <= a < r.end_sample_exclusive for r in group) for a in anchors)
            for first, last in bases:
                for before in range(min(self.max_extend_before, first) + 1):
                    for after in range(min(self.max_extend_after, len(group) - 1 - last) + 1):
                        i, j = first - before, last + after
                        start = min(lo, int(group[i].start_sample))
                        end = max(hi + 1, int(group[j].end_sample_exclusive))
                        if not (0 <= start <= lo <= hi < end <= n):
                            continue
                        if self.max_candidate_duration_samples is not None and end - start > self.max_candidate_duration_samples:
                            continue
                        method = "+".join(([f"extend_before_{before}"] if before else []) + ([f"extend_after_{after}"] if after else [])) or "base"
                        indices = list(range(i, j + 1))
                        base_indices = list(range(first, last + 1))
                        source = {
                            "threshold": threshold, "generation_method": method,
                            "base_regions": base_indices, "included_regions": indices,
                            "region_ranges_local": [[int(group[k].start_sample), int(group[k].end_sample_exclusive)] for k in indices],
                            "extends_before": before, "extends_after": after,
                            "anchor_coverage_risk": risk,
                        }
                        key = (start + int(global_start_sample), end + int(global_start_sample))
                        if key not in seen:
                            seen[key] = CandidateSpan(
                                start_sample=key[0], end_sample_exclusive=key[1],
                                generation_method=method, source_threshold=threshold,
                                included_regions=indices, base_region_indices=base_indices,
                                extends_before=before, extends_after=after,
                                touches_window_edge=start == 0 or end == n,
                                anchor_coverage_risk=risk,
                                adjacent_region_risk=bool(before or after or (risk and not hits)),
                                source_mapping={"base_regions": base_indices,
                                    "source_thresholds": [threshold], "sources": [source]},
                            )
                        else:
                            c = seen[key]
                            if source not in c.source_mapping["sources"]:
                                c.source_mapping["sources"].append(source)
                            c.source_mapping["source_thresholds"] = sorted(set(c.source_mapping["source_thresholds"] + [threshold]))
                            c.anchor_coverage_risk |= risk
                            c.adjacent_region_risk |= bool(before or after or (risk and not hits))
        return list(seen.values())
