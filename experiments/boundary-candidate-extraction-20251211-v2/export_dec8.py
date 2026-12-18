#!/usr/bin/env python3
"""Export dec8 boundary candidates to separate CSV/JSON files."""

import csv
import json
import hashlib
import sys
from pathlib import Path
from dataclasses import asdict

PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from extract_boundary_candidates_v2 import (
    extract_boundary_candidates_v2,
    compute_sha256,
    KNOWN_CASES_FROZEN,
)


def main():
    dec8_path = (
        PROJECT_ROOT
        / "output"
        / "jlpt-n2"
        / ".work"
        / "20261208_234039_892714"
        / "2025年12月N2听力"
        / "04d_transcript_omission_shadow.json"
    )

    if not dec8_path.exists():
        print(f"ERROR: dec8 artifact not found at {dec8_path}")
        return 1

    print(f"=== Exporting dec8 candidates ===")
    print(f"Input: {dec8_path}")
    print(f"SHA256: {compute_sha256(dec8_path)[:16]}...")

    analyzer = SudachiMorphologicalAnalyzer()
    candidates = extract_boundary_candidates_v2(
        dec8_path, "2025年12月N2听力", "dec8", analyzer
    )

    print(f"Extracted {len(candidates)} boundaries")

    output_dir = Path(__file__).parent

    csv_path = output_dir / "boundary_candidates_dec8.csv"
    if candidates:
        fieldnames = list(asdict(candidates[0]).keys())
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for candidate in candidates:
                row = asdict(candidate)
                row["left_morphemes"] = json.dumps(row["left_morphemes"], ensure_ascii=False)
                row["right_morphemes"] = json.dumps(row["right_morphemes"], ensure_ascii=False)
                row["merge_evidence"] = json.dumps(row["merge_evidence"], ensure_ascii=False)
                row["veto_conditions"] = json.dumps(row["veto_conditions"], ensure_ascii=False)
                writer.writerow(row)
        print(f"✓ Saved CSV: {csv_path}")

    json_path = output_dir / "boundary_candidates_dec8.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "recording": "2025年12月N2听力",
                "run_version": "dec8",
                "input_path": str(dec8_path),
                "input_sha256": compute_sha256(dec8_path),
                "total_candidates": len(candidates),
                "candidates": [asdict(c) for c in candidates],
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f"✓ Saved JSON: {json_path}")

    known_cases_report = {}
    for case_name, case_def in KNOWN_CASES_FROZEN.items():
        matches = [
            c
            for c in candidates
            if case_def["left"] in c.left_text and case_def["right"] in c.right_text
        ]
        known_cases_report[case_name] = {
            "found": len(matches) > 0,
            "match_count": len(matches),
            "status": case_def["status"],
            "frozen": case_def["frozen"],
            "matches": [
                {
                    "recording": m.recording,
                    "run_version": m.run_version,
                    "left_segment_position": m.left_segment_position,
                    "right_segment_position": m.right_segment_position,
                    "left_text": m.left_text,
                    "right_text": m.right_text,
                    "gap_seconds": m.alignment_gap_seconds,
                    "merge_score": m.merge_score,
                    "veto_conditions": m.veto_conditions,
                    "manual_annotation_status": m.manual_annotation_status,
                }
                for m in matches
            ],
        }

    known_cases_path = output_dir / "known_cases_report_dec8.json"
    with open(known_cases_path, "w", encoding="utf-8") as f:
        json.dump(known_cases_report, f, ensure_ascii=False, indent=2)
    print(f"✓ Saved known cases report: {known_cases_path}")

    print(f"\n=== Dec8 export complete ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())