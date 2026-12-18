#!/usr/bin/env python3
"""Replay the additive review policy over existing Shadow reports; no models."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

from jp_learning_platform.infrastructure.acoustic_shadow_review_policy import review_policy_summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--output-dir", type=Path, default=Path("reports/round29k_policy_replay"))
    args = parser.parse_args()
    # Parse all source reports and retain identities before creating outputs.
    reports = []
    for path in args.reports:
        raw = path.read_bytes()
        data = json.loads(raw)
        if data.get("mode") != "read-only-shadow" or not isinstance(data.get("subtitles"), list):
            raise ValueError(f"Not a read-only Shadow report: {path}")
        reports.append((path, hashlib.sha256(raw).hexdigest(), data))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=args.output_dir))
    summaries = []
    for i, (path, original_hash, data) in enumerate(reports, 1):
        # Reject already annotated inputs rather than accidentally counting
        # a later policy revision as the original experiment.
        if "review_policy" in data or any("review_policy" in r for r in data["subtitles"]):
            raise ValueError(f"Already policy-annotated report: {path}")
        before = copy.deepcopy(data["subtitles"])
        summary = review_policy_summary(data["subtitles"])
        stripped = [{k: v for k, v in r.items() if k != "review_policy"} for r in data["subtitles"]]
        if stripped != before:
            raise RuntimeError("Raw subtitle evidence changed")
        if hashlib.sha256(path.read_bytes()).hexdigest() != original_hash:
            raise RuntimeError(f"Source report changed: {path}")
        data["review_policy"] = summary
        destination = out / f"annotated-{i:02d}.json"
        destination.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        info = {"source_report": str(path), "source_report_sha256": original_hash,
                "source_audio": data.get("pcm_input", {}).get("requested_source_path"),
                "annotated_report": str(destination), "raw_evidence_unchanged": True,
                "status_counts": summary["status_counts"],
                "review_queue_count": len(summary["review_queue"]),
                "automatic_action": "ABSTAIN"}
        summaries.append(info)
        print(json.dumps(info, ensure_ascii=False))
    (out / "replay-summary.json").write_text(json.dumps(summaries, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(f"Replay directory: {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
