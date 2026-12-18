"""Round 27A Fix: Correct evaluation metrics for acoustic candidate benchmark.

Fixes:
1. Any overlap is NOT counted as full recall.
2. Truncated/incomplete audio is NOT accepted as positive reference.
3. Reference recall counts by reference, not by candidate.
4. Additional and missing audio durations computed separately.
5. Integer sample coordinates preferred over float time.
"""

import math
from dataclasses import dataclass
from typing import Optional


@dataclass
class SpanMetrics:
    """Per-candidate span comparison metrics."""
    any_overlap: bool
    exact_span_match: bool
    reference_coverage: float
    start_boundary_error_ms: float
    end_boundary_error_ms: float
    iou: float
    additional_duration_ms: float
    missing_duration_ms: float


def validate_span(start_sample: int, end_sample: int, sample_rate: int) -> None:
    """Validate span coordinates and sample rate.

    Args:
        start_sample: start sample (inclusive)
        end_sample: end sample (exclusive)
        sample_rate: audio sample rate

    Raises:
        ValueError: if coordinates or sample rate are invalid
    """
    if isinstance(start_sample, bool) or isinstance(end_sample, bool):
        raise ValueError(f"Sample coordinates cannot be bool: start={start_sample}, end={end_sample}")
    
    if not isinstance(start_sample, int) or not isinstance(end_sample, int):
        raise ValueError(f"Sample coordinates must be integers: start={start_sample}, end={end_sample}")
    
    if math.isnan(start_sample) or math.isinf(start_sample):
        raise ValueError(f"Invalid start_sample: {start_sample}, must be finite integer")
    
    if math.isnan(end_sample) or math.isinf(end_sample):
        raise ValueError(f"Invalid end_sample: {end_sample}, must be finite integer")
    
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate <= 0:
        raise ValueError(f"Invalid sample_rate: {sample_rate}, must be positive integer")
    
    if start_sample < 0:
        raise ValueError(f"Invalid start_sample: {start_sample}, must be non-negative")
    
    if end_sample <= start_sample:
        raise ValueError(
            f"Invalid span: end_sample ({end_sample}) must be > start_sample ({start_sample})"
        )


def time_to_sample(time_seconds: float, sample_rate: int) -> int:
    """Convert time in seconds to sample index using round-half-to-even.

    Args:
        time_seconds: time in seconds
        sample_rate: audio sample rate

    Returns:
        Sample index
        
    Raises:
        ValueError: if time is not finite, negative, or sample_rate is invalid
    """
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate <= 0:
        raise ValueError(f"Invalid sample_rate: {sample_rate}, must be positive integer")
    
    if math.isnan(time_seconds) or math.isinf(time_seconds):
        raise ValueError(f"Invalid time_seconds: {time_seconds}, must be finite")
    
    if time_seconds < 0:
        raise ValueError(f"Invalid time_seconds: {time_seconds}, must be non-negative")
    
    return int(round(time_seconds * sample_rate))


def classify_reference(candidates: list) -> tuple[list, list, list]:
    """Classify reference candidates into positive, negative, and unknown.

    Positive: span_completeness == "complete" AND extra_speech == "no"
    Negative: span_completeness in {"truncated", "truncated_start", "truncated_end", 
              "truncated_both", "partial_target"} OR extra_speech == "yes"
    Unknown: all other cases

    Returns:
        (positive_refs, negative_refs, unknown_refs)
    """
    negative_completeness_values = {
        "truncated",
        "truncated_start",
        "truncated_end",
        "truncated_both",
        "partial_target",
    }

    positive = []
    negative = []
    unknown = []

    for c in candidates:
        completeness = c.get("span_completeness", "unknown")
        extra = c.get("extra_speech", "unknown")

        if completeness == "complete" and extra == "no":
            positive.append(c)
        elif completeness in negative_completeness_values or extra == "yes":
            negative.append(c)
        else:
            unknown.append(c)

    return positive, negative, unknown


def deduplicate_references(references: list) -> list:
    """Remove duplicate references based on audio evidence.

    Deduplication rules:
    - If sha256 is present and non-empty, deduplicate by sha256.
    - References without sha256 are NOT deduplicated, even if source_experiment 
      and time ranges match (source_experiment alone doesn't prove identical audio).
    - Only sha256 provides reliable file-level identity.

    Returns deduplicated list preserving order of first occurrence.
    """
    seen = {}
    result = []

    for ref in references:
        sha256 = ref.get("sha256")
        if sha256:
            key = ("sha256", sha256)
        else:
            candidate_id = ref.get("candidate_id")
            key = ("unique", candidate_id, id(ref))

        if key not in seen:
            seen[key] = True
            result.append(ref)

    return result


def compute_span_metrics(
    pred_start_sample: int,
    pred_end_sample: int,
    ref_start_sample: int,
    ref_end_sample: int,
    sample_rate: int = 16000,
) -> SpanMetrics:
    """Compute span comparison metrics in integer sample coordinates.

    Args:
        pred_start_sample: predicted start sample (inclusive)
        pred_end_sample: predicted end sample (exclusive)
        ref_start_sample: reference start sample (inclusive)
        ref_end_sample: reference end sample (exclusive)
        sample_rate: audio sample rate for ms conversion

    Returns:
        SpanMetrics with all computed metrics
    """
    validate_span(pred_start_sample, pred_end_sample, sample_rate)
    validate_span(ref_start_sample, ref_end_sample, sample_rate)

    pred_dur = pred_end_sample - pred_start_sample
    ref_dur = ref_end_sample - ref_start_sample

    intersection_start = max(pred_start_sample, ref_start_sample)
    intersection_end = min(pred_end_sample, ref_end_sample)

    if intersection_start < intersection_end:
        any_overlap = True
        intersection_dur = intersection_end - intersection_start
    else:
        any_overlap = False
        intersection_dur = 0

    union_dur = pred_dur + ref_dur - intersection_dur
    iou = intersection_dur / union_dur if union_dur > 0 else 0.0

    exact_span_match = (
        pred_start_sample == ref_start_sample and
        pred_end_sample == ref_end_sample
    )

    if ref_dur > 0:
        reference_coverage = intersection_dur / ref_dur
    else:
        reference_coverage = 0.0

    start_boundary_error_ms = abs(pred_start_sample - ref_start_sample) / sample_rate * 1000.0
    end_boundary_error_ms = abs(pred_end_sample - ref_end_sample) / sample_rate * 1000.0

    additional_samples = pred_dur - intersection_dur
    missing_samples = ref_dur - intersection_dur

    additional_duration_ms = additional_samples / sample_rate * 1000.0
    missing_duration_ms = missing_samples / sample_rate * 1000.0

    return SpanMetrics(
        any_overlap=any_overlap,
        exact_span_match=exact_span_match,
        reference_coverage=reference_coverage,
        start_boundary_error_ms=start_boundary_error_ms,
        end_boundary_error_ms=end_boundary_error_ms,
        iou=iou,
        additional_duration_ms=additional_duration_ms,
        missing_duration_ms=missing_duration_ms,
    )


@dataclass
class ReferenceCoverage:
    """Coverage status for a single positive reference."""
    reference_id: str
    fully_covered: bool
    best_iou_candidate_id: Optional[str]
    best_iou: float


@dataclass
class SampleEvaluation:
    """Evaluation result for a single sample."""
    sample_id: str
    status: str  # "OK", "BLOCKED", "FAILED"
    positive_refs_deduplicated: int
    negative_refs_count: int
    unknown_refs_count: int
    candidate_metrics: list  # List of (candidate_id, SpanMetrics, best_ref_id)
    reference_coverage: list  # List of ReferenceCoverage
    recall: Optional[float]  # Fraction of positive refs with full coverage
    full_coverage_count: int
    total_positive_refs: int


def get_span_samples(span_dict: dict, sample_rate: int) -> tuple[int, int]:
    """Extract start and end samples from span dictionary.

    Prefers integer sample coordinates, falls back to time conversion.

    Args:
        span_dict: dictionary with candidate span information
        sample_rate: audio sample rate for fallback conversion

    Returns:
        (start_sample, end_sample_exclusive)
        
    Raises:
        ValueError: if coordinates are invalid or not integers
    """
    if "start_sample" in span_dict and "end_sample_exclusive" in span_dict:
        start_sample = span_dict["start_sample"]
        end_sample = span_dict["end_sample_exclusive"]
        
        if isinstance(start_sample, bool) or isinstance(end_sample, bool):
            raise ValueError(f"Sample coordinates cannot be bool: start={start_sample}, end={end_sample}")
        
        if not isinstance(start_sample, int) or not isinstance(end_sample, int):
            raise ValueError(f"Sample coordinates must be integers: start={start_sample}, end={end_sample}")
        
        return start_sample, end_sample

    if "start_time" in span_dict and "end_time" in span_dict:
        start_sample = time_to_sample(span_dict["start_time"], sample_rate)
        end_sample = time_to_sample(span_dict["end_time"], sample_rate)
        return start_sample, end_sample

    raise ValueError(f"Span dictionary missing required fields: {span_dict.keys()}")


def evaluate_sample(
    sample_id: str,
    status: str,
    positive_refs: list,
    negative_refs: list,
    unknown_refs: list,
    predictions: list,
    sample_rate: int = 16000,
) -> SampleEvaluation:
    """Evaluate a single sample's predictions against references.

    Args:
        sample_id: unique sample identifier
        status: "OK", "BLOCKED", or "FAILED"
        positive_refs: list of positive reference candidates (already classified)
        negative_refs: list of negative reference candidates
        unknown_refs: list of unknown reference candidates
        predictions: list of predicted candidates with span information
        sample_rate: audio sample rate for conversion

    Returns:
        SampleEvaluation with per-candidate metrics and aggregate recall
        
    Raises:
        ValueError: if distinct deduplicated positive references share a candidate_id
    """
    deduped_positive = deduplicate_references(positive_refs)
    
    seen_candidate_ids = set()
    for ref in deduped_positive:
        cid = ref["candidate_id"]
        if cid in seen_candidate_ids:
            raise ValueError(
                f"Duplicate candidate_id '{cid}' among distinct references"
            )
        seen_candidate_ids.add(cid)

    candidate_metrics = []
    reference_coverage_map = {ref["candidate_id"]: False for ref in deduped_positive}
    best_iou_map = {ref["candidate_id"]: (None, 0.0) for ref in deduped_positive}

    for pred in predictions:
        pred_start_sample, pred_end_sample = get_span_samples(pred, sample_rate)
        validate_span(pred_start_sample, pred_end_sample, sample_rate)

        best_metrics = None
        best_ref_id = None

        for ref in deduped_positive:
            ref_start_sample, ref_end_sample = get_span_samples(ref, sample_rate)
            validate_span(ref_start_sample, ref_end_sample, sample_rate)

            metrics = compute_span_metrics(
                pred_start_sample,
                pred_end_sample,
                ref_start_sample,
                ref_end_sample,
                sample_rate,
            )

            ref_id = ref["candidate_id"]

            if ref_id in best_iou_map:
                current_best_id, current_best_iou = best_iou_map[ref_id]
                if metrics.iou > current_best_iou:
                    best_iou_map[ref_id] = (pred.get("candidate_id"), metrics.iou)

            if metrics.reference_coverage >= 1.0 and metrics.any_overlap:
                reference_coverage_map[ref_id] = True

            if best_metrics is None or metrics.iou > best_metrics.iou:
                best_metrics = metrics
                best_ref_id = ref["candidate_id"]

        if best_metrics is None:
            best_metrics = SpanMetrics(
                any_overlap=False,
                exact_span_match=False,
                reference_coverage=0.0,
                start_boundary_error_ms=0.0,
                end_boundary_error_ms=0.0,
                iou=0.0,
                additional_duration_ms=0.0,
                missing_duration_ms=0.0,
            )
            best_ref_id = None

        candidate_metrics.append((pred.get("candidate_id"), best_metrics, best_ref_id))

    reference_coverage = [
        ReferenceCoverage(
            reference_id=ref_id,
            fully_covered=reference_coverage_map[ref_id],
            best_iou_candidate_id=best_iou_map[ref_id][0],
            best_iou=best_iou_map[ref_id][1],
        )
        for ref_id in reference_coverage_map.keys()
    ]

    full_coverage_count = sum(1 for ref in reference_coverage if ref.fully_covered)
    total_positive = len(deduped_positive)

    if status == "BLOCKED":
        recall = None
    elif total_positive == 0:
        recall = None
    else:
        recall = full_coverage_count / total_positive

    return SampleEvaluation(
        sample_id=sample_id,
        status=status,
        positive_refs_deduplicated=len(deduped_positive),
        negative_refs_count=len(negative_refs),
        unknown_refs_count=len(unknown_refs),
        candidate_metrics=candidate_metrics,
        reference_coverage=reference_coverage,
        recall=recall,
        full_coverage_count=full_coverage_count,
        total_positive_refs=total_positive,
    )


@dataclass
class BenchmarkSummary:
    """Aggregate benchmark summary."""
    total_samples: int
    ok_samples: int
    evaluable_samples: int
    blocked_samples: int
    failed_samples: int
    overall_recall: Optional[float]
    sample_level_coverage_recall: Optional[float]
    reference_coverage_recall: Optional[float]
    total_positive_refs: int
    total_full_coverage: int


def compute_benchmark_summary(evaluations: list) -> BenchmarkSummary:
    """Compute aggregate metrics across all samples.

    Args:
        evaluations: list of SampleEvaluation objects

    Returns:
        BenchmarkSummary with aggregate metrics
    """
    total = len(evaluations)
    ok = sum(1 for e in evaluations if e.status == "OK")
    blocked = sum(1 for e in evaluations if e.status == "BLOCKED")
    failed = sum(1 for e in evaluations if e.status == "FAILED")

    ok_evals = [e for e in evaluations if e.status == "OK"]
    evaluable_evals = [e for e in ok_evals if e.total_positive_refs > 0]

    evaluable_count = len(evaluable_evals)
    total_positive = sum(e.total_positive_refs for e in evaluable_evals)
    total_full_coverage = sum(e.full_coverage_count for e in evaluable_evals)

    if evaluable_count > 0:
        sample_level_coverage_recall = sum(
            1 for e in evaluable_evals if e.recall and e.recall > 0
        ) / evaluable_count

        if total_positive > 0:
            reference_coverage_recall = total_full_coverage / total_positive
        else:
            reference_coverage_recall = None
    else:
        sample_level_coverage_recall = None
        reference_coverage_recall = None

    return BenchmarkSummary(
        total_samples=total,
        ok_samples=ok,
        evaluable_samples=evaluable_count,
        blocked_samples=blocked,
        failed_samples=failed,
        overall_recall=reference_coverage_recall,
        sample_level_coverage_recall=sample_level_coverage_recall,
        reference_coverage_recall=reference_coverage_recall,
        total_positive_refs=total_positive,
        total_full_coverage=total_full_coverage,
    )