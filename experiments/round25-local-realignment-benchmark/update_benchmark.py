#!/usr/bin/env python3
"""
Round 25B: Incremental benchmark manifest update.

- Reads existing benchmark_manifest.json (preserves all candidates & annotations)
- Adds stage_01/stage_02 from historical 01_whisper.json & 02_align.json
- Adds two true-repetition controls (アンさん, 吉田さん)
- Normalizes labels, paths, adds evaluation_group
- Recalculates SHA256, validates frame count/sample rate/time range
- Writes benchmark_manifest_v2.json
"""

import json
import hashlib
import os
import wave
import struct
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
os.chdir(PROJECT_ROOT)

WORK_DIR = "output/jlpt-n2/.work/20261113_105032_585579"
MANIFEST_V1 = "experiments/round25-local-realignment-benchmark/benchmark_manifest.json"
MANIFEST_V2 = "experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json"

SAMPLE_CONFIG = {
    "028": {
        "recording": "2014年12月N2听力",
        "stage_01_positions": [285],
        "stage_02_positions": [295],
    },
    "026": {
        "recording": "2016年07月N2听力",
        "stage_01_positions": [200, 201],
        "stage_02_positions": [200, 201],
    },
    "030": {
        "recording": "2015年12月N2听力",
        "stage_01_positions": [331, 332],
        "stage_02_positions": [331, 332],
    },
    "103": {
        "recording": "2016年07月N2听力",
        "stage_01_positions": [36, 37],
        "stage_02_positions": [36, 37],
    },
}

LABEL_FIXES = {
    "028": {
        "text_decision": "keep",
        "expected_timing_action": "repair",
        "original_text_note": "原始文本2，CTC表示二",
    },
    "026": {
        "text_decision": "deduplicate",
        "expected_timing_action": "repair",
        "original_text_note": "原始目标2",
    },
    "030": {
        "text_decision": "deduplicate",
        "expected_timing_action": "repair",
        "original_text_note": "原始目标1",
    },
    "103": {
        "text_decision": "deduplicate",
        "expected_timing_action": "repair",
        "original_text_note": "原始目标ありがとうございます，重复部分ございます",
    },
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def wav_info(path):
    with wave.open(path, "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        duration = frames / rate if rate > 0 else 0
    return {
        "frames": frames,
        "sample_rate": rate,
        "channels": channels,
        "sample_width": sampwidth,
        "duration_seconds": duration,
    }


def normalize_label(label):
    if label is None:
        return label
    mapping = {
        "none": "no",
        "truncated_start_end": "truncated_both",
    }
    return mapping.get(label, label)


def to_relative(path_str):
    p = Path(path_str)
    try:
        return str(p.resolve().relative_to(PROJECT_ROOT.resolve()))
    except ValueError:
        return str(p)


def load_segments(recording, stage_file):
    path = f"{WORK_DIR}/{recording}/{stage_file}"
    with open(path) as f:
        data = json.load(f)
    segments = data.get("context", {}).get("document", {}).get("segments", [])
    return segments


def find_segment_by_position(segments, position):
    for seg in segments:
        if seg.get("position") == position:
            return seg
    return None


def extract_stage_segments(sample_id, config):
    recording = config["recording"]
    stage_01_positions = config["stage_01_positions"]
    stage_02_positions = config["stage_02_positions"]

    seg01_list = load_segments(recording, "01_whisper.json")
    seg02_list = load_segments(recording, "02_align.json")

    stage_01 = []
    for pos in stage_01_positions:
        seg = find_segment_by_position(seg01_list, pos)
        if seg:
            stage_01.append(seg)
        else:
            print(f"  WARNING: stage_01 position {pos} not found in {recording}")

    stage_02 = []
    for pos in stage_02_positions:
        seg = find_segment_by_position(seg02_list, pos)
        if seg:
            stage_02.append(seg)
        else:
            print(f"  WARNING: stage_02 position {pos} not found in {recording}")

    return stage_01, stage_02


def load_true_repetition_controls():
    controls = []

    r16_path = "experiments/round16-true-repetition-controls/results.json"
    r17_path = "experiments/round17-ctc-true-repetition-validation/results.json"
    r17v2_path = "experiments/round17-ctc-true-repetition-validation-v2/results.json"

    with open(r16_path) as f:
        r16 = json.load(f)
    with open(r17_path) as f:
        r17 = json.load(f)
    with open(r17v2_path) as f:
        r17v2 = json.load(f)

    r17_samples = {s["sample_id"]: s for s in r17.get("samples", [])}
    r17v2_samples = {s["sample_id"]: s for s in r17v2.get("samples", [])}

    for r16_cand in r16.get("candidates", []):
        cand_id = r16_cand["candidate_id"]
        repeat_target = r16_cand["repeat_target"]

        sample_key = f"candidate_{cand_id}"
        r17_sample = r17_samples.get(sample_key, {})
        r17v2_sample = r17v2_samples.get(sample_key, {})

        stage_04 = r17_sample.get("stage_04", {})
        if not stage_04 and r17v2_sample:
            stage_04 = r17v2_sample.get("stage_04", {})

        stage_01_data = r17_sample.get("stage_01", {})
        audio_window = r17_sample.get("audio_window", {}) or r17v2_sample.get("audio_window", {})
        human_ann = r17_sample.get("human_annotation", {}) or r17v2_sample.get("human_annotation", {})

        source_audio = r16_cand.get("audio_source", "")
        context_audio = r16_cand.get("audio_file", "")

        control = {
            "sample_id": f"true_rep_{cand_id}",
            "sample_type": "true_repetition_control",
            "stable_id": r17_sample.get("stable_id", ""),
            "recording": r16_cand.get("recording", ""),
            "source_audio": to_relative(source_audio) if source_audio else "",
            "context_audio": to_relative(context_audio) if context_audio else "",
            "repeat_target": repeat_target,
            "left_text": r16_cand.get("left_text", ""),
            "right_text": r16_cand.get("right_text", ""),
            "text_decision": "keep",
            "target_occurrence_count": 2,
            "speaker_relation": "same",
            "expected_timing_action": "unknown",
            "actually_pronounced_twice": human_ann.get("actually_pronounced_twice", True),
            "same_speaker": human_ann.get("same_speaker", True),
            "stage_01": stage_01_data,
            "stage_02": None,
            "stage_02_note": "Round17 does not provide stage_02 data",
            "stage_04": stage_04,
            "audio_window": audio_window,
            "evidence_paths": [
                to_relative("experiments/round16-true-repetition-controls/results.json"),
                to_relative("experiments/round17-ctc-true-repetition-validation/results.json"),
            ],
            "source_rounds": ["round16", "round17"],
            "human_confirmation_status": "confirmed",
            "evaluation_group": "exploratory",
        }

        if r17v2_sample and "it_transformation" in r17v2_sample:
            control["it_transformation_note"] = "IT→アイティー for CTC scoring only"
            control["source_rounds"].append("round17-v2")
            control["evidence_paths"].append(
                to_relative("experiments/round17-ctc-true-repetition-validation-v2/results.json")
            )

        controls.append(control)

    return controls


def main():
    print("=" * 70)
    print("Round 25B: Incremental Benchmark Manifest Update")
    print("=" * 70)

    # Step 1: Read existing manifest
    print("\n[1] Reading existing benchmark_manifest.json...")
    with open(MANIFEST_V1) as f:
        manifest_v1 = json.load(f)
    print(f"    Loaded {len(manifest_v1['samples'])} samples, "
          f"{manifest_v1['statistics']['total_candidates']} candidates")

    # Deep copy for modification
    manifest_v2 = json.loads(json.dumps(manifest_v1))
    manifest_v2["benchmark_name"] = "Round 25B: LocalAcousticRealigner Core Evaluation Dataset (v2)"
    manifest_v2["round"] = "25B"
    manifest_v2["description"] = "Updated benchmark with stage data, true repetition controls, and label normalization"
    manifest_v2["updated_at"] = datetime.now().isoformat()

    # Step 2: Add stage_01/stage_02 from historical runs
    print("\n[2] Loading stage_01/stage_02 from historical run directories...")
    for sample in manifest_v2["samples"]:
        sid = sample["sample_id"]
        if sid not in SAMPLE_CONFIG:
            print(f"    Skipping {sid}: not in SAMPLE_CONFIG")
            continue

        config = SAMPLE_CONFIG[sid]
        print(f"    Processing {sid} ({config['recording']})...")

        stage_01, stage_02 = extract_stage_segments(sid, config)
        sample["stage_01"] = stage_01
        sample["stage_02"] = stage_02
        sample["source_audio"] = to_relative(sample["source_audio"])

        print(f"      stage_01: {len(stage_01)} segments, stage_02: {len(stage_02)} segments")

    # Step 3: Fix original text and labels
    print("\n[3] Fixing original text and labels...")
    for sample in manifest_v2["samples"]:
        sid = sample["sample_id"]
        if sid not in LABEL_FIXES:
            continue

        fix = LABEL_FIXES[sid]
        sample["text_decision"] = fix["text_decision"]
        sample["expected_timing_action"] = fix["expected_timing_action"]
        sample["target_occurrence_count"] = 1
        sample["original_text_note"] = fix["original_text_note"]
        sample["evaluation_group"] = "exploratory"

        if sid == "028":
            sample["target_text"] = "2"
            sample["ctc_target_text"] = "二"

        sample["legacy_original_ranges"] = sample.pop("original_ranges", None)
        sample["legacy_original_ranges_note"] = "Legacy ranges with errors/gaps. Use stage_01 and stage_02 as primary input."

        print(f"    {sid}: text_decision={fix['text_decision']}, "
              f"expected_timing_action={fix['expected_timing_action']}")

    # Step 4: Add true repetition controls
    print("\n[4] Adding true repetition controls...")
    controls = load_true_repetition_controls()
    for ctrl in controls:
        print(f"    Adding control: {ctrl['repeat_target']} "
              f"({ctrl['left_text'][:20]}...)")
        manifest_v2["samples"].append(ctrl)
    print(f"    Added {len(controls)} true repetition controls")

    # Step 5: Normalize labels
    print("\n[5] Normalizing labels...")
    fix_count = 0
    for sample in manifest_v2["samples"]:
        if "candidates" not in sample:
            continue
        for cand in sample["candidates"]:
            old_label = cand.get("span_completeness")
            if old_label:
                new_label = normalize_label(old_label)
                if new_label != old_label:
                    cand["span_completeness"] = new_label
                    fix_count += 1
                    print(f"    {sample['sample_id']}/{cand['candidate_id']}: "
                          f"{old_label} -> {new_label}")

            old_extra = cand.get("extra_speech")
            if old_extra:
                new_extra = normalize_label(old_extra)
                if new_extra != old_extra:
                    cand["extra_speech"] = new_extra
                    fix_count += 1

            if "audio_path" in cand:
                cand["audio_path"] = to_relative(cand["audio_path"])

    print(f"    Fixed {fix_count} label(s)")

    # Normalize evidence paths
    for sample in manifest_v2["samples"]:
        if "evidence_paths" in sample:
            sample["evidence_paths"] = [to_relative(p) for p in sample["evidence_paths"]]

    # Set evaluation_group for all samples
    for sample in manifest_v2["samples"]:
        sample["evaluation_group"] = "exploratory"

    # Step 6: Recalculate SHA256 and validate WAV records
    print("\n[6] Recalculating SHA256 and validating WAV records...")
    sha_map = {}
    total_wavs = 0
    distinct_audio_contents = set()
    validation_issues = []

    for sample in manifest_v2["samples"]:
        if "candidates" not in sample:
            continue
        for cand in sample["candidates"]:
            audio_path = cand.get("audio_path")
            if not audio_path:
                continue

            abs_path = PROJECT_ROOT / audio_path
            if not abs_path.exists():
                print(f"    WARNING: {audio_path} not found, skipping")
                continue

            total_wavs += 1
            new_sha = sha256_file(str(abs_path))
            old_sha = cand.get("sha256")

            if old_sha and new_sha != old_sha:
                print(f"    SHA256 mismatch for {audio_path}: "
                      f"old={old_sha[:16]}..., new={new_sha[:16]}...")
                validation_issues.append(f"SHA256 mismatch: {audio_path}")

            cand["sha256"] = new_sha
            sha_map[new_sha] = sha_map.get(new_sha, [])
            sha_map[new_sha].append(f"{sample['sample_id']}/{cand['candidate_id']}")
            distinct_audio_contents.add(new_sha)

            try:
                info = wav_info(str(abs_path))
                cand["validated_audio_info"] = info

                if "start_time" in cand and "end_time" in cand:
                    expected_dur = cand["end_time"] - cand["start_time"]
                    actual_dur = info["duration_seconds"]
                    if abs(expected_dur - actual_dur) > 0.01:
                        validation_issues.append(
                            f"Duration mismatch: {audio_path} "
                            f"expected={expected_dur:.4f}s actual={actual_dur:.4f}s"
                        )
            except Exception as e:
                print(f"    ERROR reading WAV {audio_path}: {e}")
                validation_issues.append(f"WAV read error: {audio_path}: {e}")

    print(f"    Processed {total_wavs} WAV records")
    print(f"    Distinct audio contents (unique SHA256): {len(distinct_audio_contents)}")

    shared = {sha: refs for sha, refs in sha_map.items() if len(refs) > 1}
    if shared:
        print(f"    Shared audio files (same SHA256): {len(shared)}")
        for sha, refs in shared.items():
            print(f"      {sha[:16]}... -> {refs}")

    # Record shared relationships in manifest
    manifest_v2["shared_audio_relationships"] = [
        {"sha256": sha, "candidates": refs} for sha, refs in sha_map.items() if len(refs) > 1
    ]

    if validation_issues:
        print(f"\n    Validation issues ({len(validation_issues)}):")
        for issue in validation_issues:
            print(f"      - {issue}")

    # Update statistics
    all_candidates = []
    all_samples = []
    for sample in manifest_v2["samples"]:
        if sample.get("sample_type") == "true_repetition_control":
            all_samples.append(sample)
        else:
            all_samples.append(sample)
            if "candidates" in sample:
                all_candidates.extend(sample["candidates"])

    manifest_v2["statistics"] = {
        "total_samples": len(manifest_v2["samples"]),
        "total_candidates": len(all_candidates),
        "total_wav_records_validated": total_wavs,
        "distinct_audio_contents": len(distinct_audio_contents),
        "validation_issues": len(validation_issues),
        "source_experiments": manifest_v1.get("statistics", {}).get("source_experiments", []),
        "source_experiments_added": ["round16", "round17", "round17-v2"],
    }

    # Step 7: Write v2 manifest
    print(f"\n[7] Writing {MANIFEST_V2}...")
    with open(MANIFEST_V2, "w", encoding="utf-8") as f:
        json.dump(manifest_v2, f, ensure_ascii=False, indent=2)
    print(f"    Written {MANIFEST_V2}")

    # Verification
    print("\n" + "=" * 70)
    print("VERIFICATION")
    print("=" * 70)

    with open(MANIFEST_V2) as f:
        v2_check = json.load(f)

    sample_count = len(v2_check["samples"])
    print(f"\n  Independent samples: {sample_count} (expected: 6)")
    assert sample_count == 6, f"Expected 6 samples, got {sample_count}"

    sample_ids = [s.get("sample_id") for s in v2_check["samples"]]
    assert all(sid is not None for sid in sample_ids), "Found None sample_id"
    assert len(set(sample_ids)) == len(sample_ids), f"Duplicate sample_ids: {sample_ids}"
    print(f"  Sample IDs: {sample_ids}")
    print(f"  All sample_ids non-empty and unique: PASS")

    original_wav_count = 0
    core_samples_with_stages = []
    for s in v2_check["samples"]:
        if "candidates" in s:
            original_wav_count += len(s["candidates"])
        sid = s.get("sample_id")
        if sid in SAMPLE_CONFIG:
            has_s01 = bool(s.get("stage_01"))
            has_s02 = bool(s.get("stage_02"))
            s01_count = len(s.get("stage_01", []))
            s02_count = len(s.get("stage_02", []))
            core_samples_with_stages.append((sid, has_s01, has_s02))
            print(f"  {sid}: stage_01={s01_count} segs, stage_02={s02_count} segs")
            assert has_s01 and has_s02, f"Sample {sid} missing stage data"

    print(f"\n  Original WAV records: {original_wav_count} (expected: 20)")
    assert original_wav_count == 20, f"Expected 20 WAV records, got {original_wav_count}"

    for s in v2_check["samples"]:
        if s.get("sample_type") == "true_repetition_control":
            sid = s.get("sample_id")
            has_s01 = bool(s.get("stage_01"))
            has_s04 = bool(s.get("stage_04"))
            s01_count = len(s.get("stage_01", {}))
            s04_count = len(s.get("stage_04", {}))
            print(f"  {sid} (control): stage_01={s01_count} keys, stage_04={s04_count} keys")
            assert has_s01, f"Control {sid} missing stage_01"
            assert has_s04, f"Control {sid} missing stage_04"

    wav_validated = v2_check["statistics"]["total_wav_records_validated"]
    distinct_sha = v2_check["statistics"]["distinct_audio_contents"]
    issues = v2_check["statistics"]["validation_issues"]
    print(f"\n  WAV validated: {wav_validated} (expected: 20)")
    print(f"  Distinct SHA256: {distinct_sha} (expected: 19)")
    print(f"  Validation issues: {issues}")
    assert wav_validated == 20
    assert distinct_sha == 19
    assert issues == 0

    extra_speech_vals = set()
    for s in v2_check["samples"]:
        for c in s.get("candidates", []):
            es = c.get("extra_speech")
            if es:
                extra_speech_vals.add(es)
    print(f"\n  extra_speech values: {sorted(extra_speech_vals)}")
    assert extra_speech_vals.issubset({"yes", "no", "unknown"}), f"Invalid extra_speech: {extra_speech_vals}"

    print("\n  Label statistics:")
    label_dist = {}
    for s in v2_check["samples"]:
        for c in s.get("candidates", []):
            lbl = c.get("span_completeness", "N/A")
            label_dist[lbl] = label_dist.get(lbl, 0) + 1
    for lbl, cnt in sorted(label_dist.items()):
        print(f"    {lbl}: {cnt}")

    decision_dist = {}
    for s in v2_check["samples"]:
        td = s.get("text_decision", "N/A")
        decision_dist[td] = decision_dist.get(td, 0) + 1
    print("\n  Text decision distribution:")
    for td, cnt in sorted(decision_dist.items()):
        print(f"    {td}: {cnt}")

    timing_dist = {}
    for s in v2_check["samples"]:
        ta = s.get("expected_timing_action", "N/A")
        timing_dist[ta] = timing_dist.get(ta, 0) + 1
    print("\n  Expected timing action distribution:")
    for ta, cnt in sorted(timing_dist.items()):
        print(f"    {ta}: {cnt}")

    print("\n" + "=" * 70)
    print("ALL CHECKS PASSED")
    print("=" * 70)


if __name__ == "__main__":
    main()