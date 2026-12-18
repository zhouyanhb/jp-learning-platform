"""Round 27A: Acoustic Candidate Recall Benchmark on Real Audio.

Evaluates LocalWindowBuilder, AcousticRegionDetector, AcousticSpanCandidateGenerator,
and CTCForcedAligner on real audio with frozen human-confirmed ground truth.

Focus: Candidate generation recall, NOT final candidate selection accuracy.
"""

import json
import math
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

import numpy as np
import torch
import torchaudio

# Add parent paths for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "round26-local-acoustic-realigner"))

from acoustic_core import (
    LocalWindowBuilder,
    AcousticRegionDetector,
    AcousticSpanCandidateGenerator,
    LocalWindow,
    AcousticRegion,
    CandidateSpan,
)
from ctc_core import ctc_viterbi_align, AlignmentResult


@dataclass
class SampleResult:
    """Results for a single sample evaluation."""
    sample_id: str
    status: str  # "OK", "BLOCKED", "FAILED"
    target_text: str
    source_audio: str
    
    # Input verification
    has_ctc_anchor: bool
    anchor_frame: Optional[int]
    anchor_time: Optional[float]
    anchor_probability: Optional[float]
    
    # Window construction
    window_start_time: Optional[float]
    window_end_time: Optional[float]
    window_duration_ms: Optional[float]
    window_boundary_risk: bool
    
    # Acoustic regions detected
    regions_1pct_count: int
    regions_3pct_count: int
    regions_5pct_count: int
    
    # Candidates generated
    candidate_count: int
    candidate_details: list
    
    # Recall evaluation
    ground_truth_candidates: list
    correct_candidates_recalled: int
    recall_rate: float
    
    # Candidate quality metrics
    extra_speech_risk: bool
    anchor_coverage: float
    
    # Failure reason if any
    failure_reason: Optional[str]
    
    # Human verification needed
    requires_human_listening: bool
    
    # Intermediate evidence
    intermediate_data: dict


def load_benchmark_manifest() -> dict:
    """Load frozen Round 25 benchmark manifest."""
    manifest_path = Path(__file__).parent.parent / "round25-local-realignment-benchmark" / "benchmark_manifest_v2.json"
    with open(manifest_path) as f:
        return json.load(f)


def verify_audio_integrity(audio_path: str, expected_sha256: Optional[str] = None) -> dict:
    """Verify audio file exists and optionally check SHA256."""
    path = Path(audio_path)
    if not path.exists():
        return {"exists": False, "error": "File not found"}
    
    result = {"exists": True, "path": str(path)}
    
    if expected_sha256:
        import hashlib
        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        result["sha256"] = sha256
        result["sha256_match"] = (sha256 == expected_sha256)
    
    return result


def load_ctc_evidence(sample: dict) -> Optional[dict]:
    """Load CTC alignment evidence from existing experiments."""
    # Try to find ctc_probs.csv or results.txt in sample directories
    evidence_paths = sample.get("evidence_paths", [])
    base_dir = Path(__file__).parent.parent.parent
    
    for evidence_path in evidence_paths:
        path = base_dir / evidence_path
        if path.exists() and "results.txt" in str(path):
            # Parse results.txt for CTC anchor
            with open(path) as f:
                content = f.read()
            
            # Look for CTC anchor information
            if "CTC Anchor" in content or "CTC Anchor:" in content:
                lines = content.split("\n")
                for i, line in enumerate(lines):
                    if "CTC Anchor" in line:
                        # Parse subsequent lines for frame, time, probability
                        anchor_info = {}
                        for j in range(i+1, min(i+10, len(lines))):
                            if "Frame:" in lines[j]:
                                anchor_info["frame"] = int(lines[j].split(":")[1].strip())
                            elif "Time:" in lines[j]:
                                time_str = lines[j].split(":")[1].strip().replace("s", "")
                                anchor_info["time"] = float(time_str)
                            elif "Probability:" in lines[j]:
                                anchor_info["probability"] = float(lines[j].split(":")[1].strip())
                        
                        if anchor_info:
                            return anchor_info
    
    # Fallback: check for ctc_probs.csv
    for evidence_path in evidence_paths:
        path = base_dir / evidence_path
        if path.exists() and "ctc_probs.csv" in str(path):
            # Read CSV and find peak frame
            import csv
            with open(path) as f:
                reader = csv.DictReader(f)
                max_prob = 0
                peak_frame = None
                peak_time = None
                for row in reader:
                    prob = float(row["probability"])
                    if prob > max_prob:
                        max_prob = prob
                        peak_frame = int(row["frame"])
                        peak_time = float(row["time"])
                
                if peak_frame is not None:
                    return {
                        "frame": peak_frame,
                        "time": peak_time,
                        "probability": max_prob
                    }
    
    return None


def load_audio_segment(
    audio_path: str,
    start_time: float,
    end_time: float,
    target_sample_rate: int = 16000,
) -> tuple[np.ndarray, int]:
    """Load audio segment with resampling if needed."""
    # Load full audio
    waveform, sample_rate = torchaudio.load(audio_path)
    
    # Convert to mono if needed
    if waveform.shape[0] > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    
    # Resample if needed
    if sample_rate != target_sample_rate:
        resampler = torchaudio.transforms.Resample(sample_rate, target_sample_rate)
        waveform = resampler(waveform)
        sample_rate = target_sample_rate
    
    # Extract segment
    start_sample = int(start_time * sample_rate)
    end_sample = int(end_time * sample_rate)
    
    segment = waveform[0, start_sample:end_sample].numpy()
    
    return segment, sample_rate


def evaluate_sample(
    sample: dict,
    benchmark_data: dict,
) -> SampleResult:
    """Evaluate a single sample for candidate recall."""
    sample_id = sample["sample_id"]
    
    # Handle true_rep samples differently
    if "true_rep" in sample_id:
        return SampleResult(
            sample_id=sample_id,
            status="BLOCKED",
            target_text=sample.get("repeat_target", ""),
            source_audio=sample.get("source_audio", ""),
            has_ctc_anchor=False,
            anchor_frame=None,
            anchor_time=None,
            anchor_probability=None,
            window_start_time=None,
            window_end_time=None,
            window_duration_ms=None,
            window_boundary_risk=False,
            regions_1pct_count=0,
            regions_3pct_count=0,
            regions_5pct_count=0,
            candidate_count=0,
            candidate_details=[],
            ground_truth_candidates=[],
            correct_candidates_recalled=0,
            recall_rate=0.0,
            extra_speech_risk=False,
            anchor_coverage=0.0,
            failure_reason="True repetition samples lack CTC anchor evidence",
            requires_human_listening=True,
            intermediate_data={},
        )
    
    # Load CTC evidence
    ctc_evidence = load_ctc_evidence(sample)
    if not ctc_evidence:
        return SampleResult(
            sample_id=sample_id,
            status="BLOCKED",
            target_text=sample["target_text"],
            source_audio=sample["source_audio"],
            has_ctc_anchor=False,
            anchor_frame=None,
            anchor_time=None,
            anchor_probability=None,
            window_start_time=None,
            window_end_time=None,
            window_duration_ms=None,
            window_boundary_risk=False,
            regions_1pct_count=0,
            regions_3pct_count=0,
            regions_5pct_count=0,
            candidate_count=0,
            candidate_details=[],
            ground_truth_candidates=[],
            correct_candidates_recalled=0,
            recall_rate=0.0,
            extra_speech_risk=False,
            anchor_coverage=0.0,
            failure_reason="No CTC anchor evidence available",
            requires_human_listening=True,
            intermediate_data={},
        )
    
    # Load audio
    source_audio_path = Path(__file__).parent.parent.parent / sample["source_audio"]
    if not source_audio_path.exists():
        return SampleResult(
            sample_id=sample_id,
            status="FAILED",
            target_text=sample["target_text"],
            source_audio=sample["source_audio"],
            has_ctc_anchor=True,
            anchor_frame=ctc_evidence.get("frame"),
            anchor_time=ctc_evidence.get("time"),
            anchor_probability=ctc_evidence.get("probability"),
            window_start_time=None,
            window_end_time=None,
            window_duration_ms=None,
            window_boundary_risk=False,
            regions_1pct_count=0,
            regions_3pct_count=0,
            regions_5pct_count=0,
            candidate_count=0,
            candidate_details=[],
            ground_truth_candidates=[],
            correct_candidates_recalled=0,
            recall_rate=0.0,
            extra_speech_risk=False,
            anchor_coverage=0.0,
            failure_reason=f"Source audio not found: {source_audio_path}",
            requires_human_listening=True,
            intermediate_data={},
        )
    
    try:
        # Extract target and repeat time ranges from stage_01
        stage_01 = sample.get("stage_01", [])
        if not stage_01:
            return SampleResult(
                sample_id=sample_id,
                status="BLOCKED",
                target_text=sample["target_text"],
                source_audio=sample["source_audio"],
                has_ctc_anchor=True,
                anchor_frame=ctc_evidence.get("frame"),
                anchor_time=ctc_evidence.get("time"),
                anchor_probability=ctc_evidence.get("probability"),
                window_start_time=None,
                window_end_time=None,
                window_duration_ms=None,
                window_boundary_risk=False,
                regions_1pct_count=0,
                regions_3pct_count=0,
                regions_5pct_count=0,
                candidate_count=0,
                candidate_details=[],
                ground_truth_candidates=[],
                correct_candidates_recalled=0,
                recall_rate=0.0,
                extra_speech_risk=False,
                anchor_coverage=0.0,
                failure_reason="No stage_01 data available",
                requires_human_listening=True,
                intermediate_data={},
            )
        
        # Use first stage_01 entry for target timing
        target_entry = stage_01[0]
        target_start = target_entry["time_range"]["start_seconds"]
        target_end = target_entry["time_range"]["end_seconds"]
        
        # Get repeat timing from second entry if available
        if len(stage_01) > 1:
            repeat_entry = stage_01[1]
            repeat_start = repeat_entry["time_range"]["start_seconds"]
            repeat_end = repeat_entry["time_range"]["end_seconds"]
        else:
            # No repeat, use target as both
            repeat_start = target_start
            repeat_end = target_end
        
        # Build local window
        window_builder = LocalWindowBuilder(sample_rate=16000, expand_ms=500.0)
        
        # Get total audio duration
        waveform, sample_rate = torchaudio.load(str(source_audio_path))
        total_duration = waveform.shape[1] / sample_rate
        
        window = window_builder.build_window(
            target_start_time=target_start,
            target_end_time=target_end,
            repeat_start_time=repeat_start,
            repeat_end_time=repeat_end,
            total_audio_duration=total_duration,
        )
        
        window_start_time = window.start_sample / 16000
        window_end_time = window.end_sample_exclusive / 16000
        window_duration_ms = (window.end_sample_exclusive - window.start_sample) / 16000 * 1000
        
        # Check window boundary risk
        window_boundary_risk = (window.start_sample == 0 or 
                                window.end_sample_exclusive >= int(total_duration * 16000))
        
        # Load audio segment
        local_pcm, _ = load_audio_segment(
            str(source_audio_path),
            window_start_time,
            window_end_time,
            target_sample_rate=16000,
        )
        
        # Detect acoustic regions
        region_detector = AcousticRegionDetector(sample_rate=16000)
        all_regions = region_detector.detect_all_regions(local_pcm)
        
        regions_1pct = all_regions.get(0.01, [])
        regions_3pct = all_regions.get(0.03, [])
        regions_5pct = all_regions.get(0.05, [])
        
        # Generate candidates using 1% threshold regions (most inclusive)
        anchor_samples = [int(ctc_evidence["time"] * 16000)]
        
        candidate_generator = AcousticSpanCandidateGenerator(
            max_extend_before=3,
            max_extend_after=3,
        )
        
        candidates = candidate_generator.generate_candidates(
            local_pcm=local_pcm,
            global_start_sample=window.start_sample,
            regions=regions_1pct,
            anchor_samples=anchor_samples,
        )
        
        # Convert candidates to dict for JSON serialization
        candidate_details = []
        for cand in candidates:
            candidate_details.append({
                "start_sample": int(cand.start_sample),
                "end_sample_exclusive": int(cand.end_sample_exclusive),
                "start_time": cand.start_sample / 16000,
                "end_time": cand.end_sample_exclusive / 16000,
                "duration_ms": (cand.end_sample_exclusive - cand.start_sample) / 16000 * 1000,
                "generation_method": cand.generation_method,
                "source_threshold": cand.source_threshold,
                "touches_window_edge": cand.touches_window_edge,
                "anchor_coverage_risk": cand.anchor_coverage_risk,
                "adjacent_region_risk": cand.adjacent_region_risk,
            })
        
        # Get ground truth candidates from manifest
        ground_truth = []
        for gt_cand in sample.get("candidates", []):
            ground_truth.append({
                "candidate_id": gt_cand["candidate_id"],
                "start_time": gt_cand["start_time"],
                "end_time": gt_cand["end_time"],
                "span_completeness": gt_cand.get("span_completeness", "unknown"),
            })
        
        # Evaluate recall: check if any generated candidate overlaps with ground truth
        correct_recalled = 0
        for gt in ground_truth:
            gt_start = gt["start_time"]
            gt_end = gt["end_time"]
            
            # Check if any generated candidate overlaps with this ground truth
            for cand in candidates:
                cand_start = cand.start_sample / 16000
                cand_end = cand.end_sample_exclusive / 16000
                
                # Overlap check
                if cand_start < gt_end and cand_end > gt_start:
                    correct_recalled += 1
                    break
        
        recall_rate = correct_recalled / len(ground_truth) if ground_truth else 0.0
        
        # Check extra speech risk
        extra_speech_risk = any(c.adjacent_region_risk for c in candidates)
        
        # Calculate anchor coverage (how many anchors are covered by candidates)
        anchor_coverage = 0.0
        if candidates and anchor_samples:
            covered_anchors = sum(
                1 for anchor in anchor_samples
                if any(c.start_sample <= anchor < c.end_sample_exclusive for c in candidates)
            )
            anchor_coverage = covered_anchors / len(anchor_samples)
        
        return SampleResult(
            sample_id=sample_id,
            status="OK",
            target_text=sample["target_text"],
            source_audio=sample["source_audio"],
            has_ctc_anchor=True,
            anchor_frame=ctc_evidence.get("frame"),
            anchor_time=ctc_evidence.get("time"),
            anchor_probability=ctc_evidence.get("probability"),
            window_start_time=window_start_time,
            window_end_time=window_end_time,
            window_duration_ms=window_duration_ms,
            window_boundary_risk=window_boundary_risk,
            regions_1pct_count=len(regions_1pct),
            regions_3pct_count=len(regions_3pct),
            regions_5pct_count=len(regions_5pct),
            candidate_count=len(candidates),
            candidate_details=candidate_details,
            ground_truth_candidates=ground_truth,
            correct_candidates_recalled=correct_recalled,
            recall_rate=recall_rate,
            extra_speech_risk=extra_speech_risk,
            anchor_coverage=anchor_coverage,
            failure_reason=None,
            requires_human_listening=True,  # Always require human listening for new candidates
            intermediate_data={
                "ctc_evidence": ctc_evidence,
                "total_audio_duration": total_duration,
                "target_range": [target_start, target_end],
                "repeat_range": [repeat_start, repeat_end],
            },
        )
        
    except Exception as e:
        return SampleResult(
            sample_id=sample_id,
            status="FAILED",
            target_text=sample["target_text"],
            source_audio=sample["source_audio"],
            has_ctc_anchor=True,
            anchor_frame=ctc_evidence.get("frame"),
            anchor_time=ctc_evidence.get("time"),
            anchor_probability=ctc_evidence.get("probability"),
            window_start_time=None,
            window_end_time=None,
            window_duration_ms=None,
            window_boundary_risk=False,
            regions_1pct_count=0,
            regions_3pct_count=0,
            regions_5pct_count=0,
            candidate_count=0,
            candidate_details=[],
            ground_truth_candidates=[],
            correct_candidates_recalled=0,
            recall_rate=0.0,
            extra_speech_risk=False,
            anchor_coverage=0.0,
            failure_reason=f"Exception during evaluation: {str(e)}",
            requires_human_listening=True,
            intermediate_data={},
        )


def save_candidate_audio(
    sample_id: str,
    candidate_idx: int,
    audio_path: str,
    start_sample: int,
    end_sample: int,
    sample_rate: int,
    output_dir: Path,
) -> str:
    """Save candidate audio segment as WAV file."""
    waveform, _ = torchaudio.load(audio_path)
    
    # Convert to mono
    if waveform.shape[0] > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    
    # Extract segment
    segment = waveform[0, start_sample:end_sample]
    
    # Save as WAV
    output_path = output_dir / f"sample_{sample_id}_candidate_{candidate_idx}.wav"
    torchaudio.save(str(output_path), segment.unsqueeze(0), sample_rate)
    
    return str(output_path)


def main():
    """Run Round 27A benchmark."""
    print("Round 27A: Acoustic Candidate Recall Benchmark")
    print("=" * 60)
    
    # Load benchmark manifest
    benchmark = load_benchmark_manifest()
    samples = benchmark["samples"]
    
    print(f"\nLoaded {len(samples)} samples from benchmark")
    
    # Create output directory
    output_dir = Path(__file__).parent / "audio"
    output_dir.mkdir(exist_ok=True)
    
    # Evaluate each sample
    results = []
    for i, sample in enumerate(samples):
        print(f"\n[{i+1}/{len(samples)}] Evaluating sample: {sample['sample_id']}")
        
        result = evaluate_sample(sample, benchmark)
        results.append(result)
        
        print(f"  Status: {result.status}")
        print(f"  Candidates: {result.candidate_count}")
        print(f"  Recall: {result.recall_rate:.2%}")
        if result.failure_reason:
            print(f"  Failure: {result.failure_reason}")
    
    # Save results
    benchmark_results = {
        "benchmark_name": "Round 27A: Acoustic Candidate Recall Benchmark",
        "round": "27A",
        "description": "Evaluate candidate generation recall on real audio",
        "total_samples": len(samples),
        "valid_samples": sum(1 for r in results if r.status == "OK"),
        "blocked_samples": sum(1 for r in results if r.status == "BLOCKED"),
        "failed_samples": sum(1 for r in results if r.status == "FAILED"),
        "average_recall": np.mean([r.recall_rate for r in results if r.status == "OK"]),
        "samples": [asdict(r) for r in results],
    }
    
    results_path = Path(__file__).parent / "benchmark_results.json"
    with open(results_path, "w") as f:
        json.dump(benchmark_results, f, indent=2, default=str)
    
    print(f"\n{'=' * 60}")
    print(f"Benchmark complete!")
    print(f"Results saved to: {results_path}")
    print(f"Total samples: {benchmark_results['total_samples']}")
    print(f"Valid: {benchmark_results['valid_samples']}")
    print(f"Blocked: {benchmark_results['blocked_samples']}")
    print(f"Failed: {benchmark_results['failed_samples']}")
    print(f"Average recall: {benchmark_results['average_recall']:.2%}")


if __name__ == "__main__":
    main()