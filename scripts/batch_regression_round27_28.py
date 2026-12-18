#!/usr/bin/env python3
"""Batch regression for Round 27/28 labeled samples.

Runs the production Shadow entry point on all reviewed subtitle timing samples
and collects metrics for acceptance criteria validation.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
    AcousticShadowObserver,
    AcousticShadowObservation,
)
from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader
from jp_learning_platform.domain.models import Document, Sentence, Subtitle, Segment, PipelineContext, TimeRange


def run_batch_regression(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Run Shadow observer on all samples and collect metrics."""
    
    results = {
        "total_samples": len(samples),
        "executed": 0,
        "blocked": 0,
        "error": 0,
        "candidate_reproduction": {
            "total": 0,
            "matched": 0,
            "mismatched": 0,
        },
        "correct_candidate_coverage": {
            "has_recommended": 0,
            "no_recommended": 0,
        },
        "review_only_count": 0,
        "recommended_with_complete_labels": 0,
        "recommended_with_no_extra_speech": 0,
        "truncation_count": 0,
        "crosstalk_count": 0,
        "abstain_count": 0,
        "abstain_reasons": {},
        "model_load_count": 0,
        "audio_decode_count": 0,
        "total_runtime_seconds": 0.0,
        "per_sample_details": [],
    }
    
    for sample in samples:
        sample_id = sample["id"]
        sample_path = Path(sample["path"])
        
        print(f"Processing {sample_id}...")
        
        start_time = time.time()
        
        # Load the reviewed subtitle timing
        with open(sample_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        # Get audio path from the data
        audio_path_str = data.get("audio", {}).get("path")
        if not audio_path_str:
            print(f"WARNING: {sample_id} has no audio path, skipping")
            continue
        
        audio_path = Path(audio_path_str)
        
        # Build document from data
        document = build_document_from_reviewed_timing(data, audio_path)
        
        # Create observer
        observer = AcousticShadowObserver(
            report_directory=Path(f"reports/batch_regression/{sample_id}"),
            pcm_reader=PcmEvidenceReader(),
        )
        
        # Run observation
        context = PipelineContext(
            run_id=f"batch_regression_{sample_id}",
            document=document,
            working_directory=Path("."),
        )
        
        observation = observer.observe(
            context=context,
            source_path=sample_path,
            execution_path="batch_regression",
        )
        
        runtime = time.time() - start_time
        results["total_runtime_seconds"] += runtime
        
        # Count model loads and audio decodes
        results["model_load_count"] += observation.model_load_count
        results["audio_decode_count"] += observation.decode_count
        
        # Analyze report
        report = observation.report
        
        # Check automatic_action is always ABSTAIN
        for record in report.get("subtitles", []):
            if record.get("automatic_action") != "ABSTAIN":
                print(f"WARNING: {sample_id} has non-ABSTAIN action!")
            
            if record.get("automatic_action") == "ABSTAIN":
                results["abstain_count"] += 1
                reason = record.get("trigger_reason", "UNKNOWN")
                results["abstain_reasons"][reason] = results["abstain_reasons"].get(reason, 0) + 1
        
        # Count statuses
        status_counts = {}
        for record in report.get("subtitles", []):
            status = record.get("status")
            status_counts[status] = status_counts.get(status, 0) + 1
            
            if status == "EXECUTED":
                results["executed"] += 1
            elif status == "BLOCKED":
                results["blocked"] += 1
            elif status == "ERROR":
                results["error"] += 1
            
            # Check for truncation/crosstalk labels
            detail = record.get("detail", {})
            labels = detail.get("labels", [])
            if "TRUNCATION" in labels:
                results["truncation_count"] += 1
            if "CROSSTALK" in labels:
                results["crosstalk_count"] += 1
            
            # Check recommended candidate
            review = detail.get("review_candidate")
            if review is None:
                results["correct_candidate_coverage"]["no_recommended"] += 1
            else:
                results["correct_candidate_coverage"]["has_recommended"] += 1
                
                # Check label completeness
                if review.get("status") == "REVIEW_ONLY":
                    results["review_only_count"] += 1
                
                # Check if it has complete/no-extra-speech labels
                if "COMPLETE" in labels:
                    results["recommended_with_complete_labels"] += 1
                if "NO_EXTRA_SPEECH" in labels:
                    results["recommended_with_no_extra_speech"] += 1
        
        results["per_sample_details"].append({
            "id": sample_id,
            "runtime_seconds": runtime,
            "status_counts": status_counts,
            "executed": status_counts.get("EXECUTED", 0),
            "blocked": status_counts.get("BLOCKED", 0),
            "error": status_counts.get("ERROR", 0),
        })
    
    return results


def build_document_from_reviewed_timing(data: dict[str, Any], audio_path: Path) -> Document:
    """Build a Document from reviewed timing data."""
    
    # Reviewed timing format has audio path and cues
    cues = data.get("cues", [])
    
    # Convert cues to sentences
    sentences = []
    for cue in cues:
        text = cue["text"]
        range_seconds = cue.get("reviewed_range_seconds", cue.get("original_range_seconds", [0.0, 0.0]))
        
        sentence = Sentence(
            text=text,
            time_range=TimeRange(
                start_seconds=range_seconds[0],
                end_seconds=range_seconds[1],
            ),
        )
        sentences.append(sentence)
    
    # Create a segment with all sentences
    # Segment requires position, text, and time_range
    if sentences:
        first_range = sentences[0].time_range
        last_range = sentences[-1].time_range
        combined_text = "".join(s.text for s in sentences)
        
        # Skip if text is empty after combining
        if not combined_text or not combined_text.strip():
            # Use a placeholder text
            combined_text = "Empty segment"
        
        segment = Segment(
            position=0,
            text=combined_text,
            time_range=TimeRange(
                start_seconds=first_range.start_seconds,
                end_seconds=last_range.end_seconds,
            ),
            sentences=tuple(sentences),
        )
    else:
        # No sentences, create empty segment with placeholder
        segment = Segment(
            position=0,
            text="Empty segment",
            time_range=TimeRange(start_seconds=0.0, end_seconds=0.0),
            sentences=(),
        )
    
    return Document(source_path=audio_path, segments=(segment,))


def main():
    """Main entry point."""
    
    # Define sample set
    samples = [
        {
            "id": "2025-07-stationery-tail",
            "path": "data/reviewed_subtitle_timing/2025-07-stationery-tail-review.json",
        },
        {
            "id": "2025-12-ano-start",
            "path": "data/reviewed_subtitle_timing/2025-12-ano-start-review.json",
        },
        {
            "id": "2025-07-printing-boundary",
            "path": "data/reviewed_subtitle_timing/2025-07-printing-boundary-review.json",
        },
        {
            "id": "2025-07-hai-handoff",
            "path": "data/reviewed_subtitle_timing/2025-07-hai-handoff-review.json",
        },
        {
            "id": "2025-12-cafe-tail",
            "path": "data/reviewed_subtitle_timing/2025-12-cafe-tail-review.json",
        },
    ]
    
    # Filter to existing samples
    existing_samples = [s for s in samples if Path(s["path"]).exists()]
    
    if not existing_samples:
        print("No samples found!")
        return
    
    print(f"Running batch regression on {len(existing_samples)} samples...")
    
    results = run_batch_regression(existing_samples)
    
    # Save results
    output_path = Path("reports/batch_regression_results.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    
    print(f"\nBatch regression complete. Results saved to {output_path}")
    print(f"Executed: {results['executed']}")
    print(f"Blocked: {results['blocked']}")
    print(f"Error: {results['error']}")
    print(f"Total runtime: {results['total_runtime_seconds']:.2f}s")


if __name__ == "__main__":
    main()
