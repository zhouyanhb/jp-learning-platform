#!/usr/bin/env python3
"""Run CTC evidence loading check on Round 25 samples."""

import sys
import json
from pathlib import Path

# Add current directory to path
sys.path.insert(0, str(Path(__file__).parent))

from ctc_evidence_loader import CTCEvidenceLoader, format_evidence_summary


def main():
    """Run evidence check and generate report."""
    
    # Load manifest and process all samples
    loader = CTCEvidenceLoader(base_path=".")
    results = loader.load_all_samples()
    
    print("=" * 80)
    print("ROUND 25 CTC EVIDENCE LOADING CHECK")
    print("=" * 80)
    print(f"\nTotal samples processed: {len(results)}")
    
    for i, result in enumerate(results):
        print(f"\n{'=' * 80}")
        print(format_evidence_summary(result))
        print("=" * 80)
    
    # Summary statistics
    print("\n" + "=" * 80)
    print("SUMMARY STATISTICS")
    print("=" * 80)
    
    status_counts = {}
    for result in results:
        status = result.status.status
        status_counts[status] = status_counts.get(status, 0) + 1
    
    print("\nStatus distribution:")
    for status, count in sorted(status_counts.items()):
        print(f"  {status}: {count}")
    
    print("\nEvidence file coverage:")
    for result in results:
        print(f"  Sample {result.sample_id}: {len(result.evidence_paths)} evidence paths, "
              f"{len(result.anchors)} anchors loaded")
    
    # Detailed anchor information for samples with OK status
    print("\n" + "=" * 80)
    print("DETAILED ANCHOR INFORMATION (OK STATUS)")
    print("=" * 80)
    
    for result in results:
        if result.status.status == "OK" and result.anchors:
            print(f"\nSample {result.sample_id}:")
            print(f"  Target: {result.target_text}")
            print(f"  CTC Target: {result.ctc_target}")
            print(f"  Anchors: {len(result.anchors)}")
            
            for j, anchor in enumerate(result.anchors[:5]):  # Show first 5
                print(f"    [{j}] token='{anchor.token}', frame={anchor.frame_index}, "
                      f"prob={anchor.probability:.6f}" if anchor.probability else f"    [{j}] token='{anchor.token}', frame={anchor.frame_index}, prob=None", end="")
                if anchor.local_time_seconds:
                    print(f", time={anchor.local_time_seconds:.6f}s", end="")
                print()
            
            if len(result.anchors) > 5:
                print(f"    ... and {len(result.anchors) - 5} more anchors")


if __name__ == "__main__":
    main()