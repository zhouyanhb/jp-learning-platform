"""Public adapter integration and contract regressions.

The real historical fixture uses the frozen manifest path. Synthetic changes
are written only into pytest temporary files; historical evidence is read-only.
"""
import csv
import json
import re
import shutil
from pathlib import Path

import pytest

from historical_evidence_adapter import HistoricalEvidenceAdapter
from ctc_evidence_loader import CTCEvidenceLoader

ROOT = Path(__file__).resolve().parents[2]
HISTORY = ROOT / "experiments/round24-multichar-span-recovery/sample_103"
MANIFEST = ROOT / "experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json"


@pytest.fixture
def case(tmp_path):
    manifest = json.loads(MANIFEST.read_text())
    sample = next(s for s in manifest["samples"] if s["sample_id"] == "103")
    jp = tmp_path / "results.json"
    cp = tmp_path / "ctc_alignment.csv"
    lp = tmp_path / "run_log.txt"
    for src, dst in ((HISTORY / "results.json", jp),
                     (HISTORY / "ctc_alignment.csv", cp),
                     (HISTORY / "run_log.txt", lp)):
        shutil.copyfile(src, dst)
    adapter = HistoricalEvidenceAdapter(ROOT, output_dir=tmp_path / "normalized")
    kwargs = dict(sample_id=sample["sample_id"], target_text=sample["target_text"],
                  source_audio=sample["source_audio"], json_path=jp, csv_path=cp,
                  generator_path=HISTORY / "run_round24.py", run_log_path=lp)
    def run(**changes):
        return adapter.adapt_evidence(**(kwargs | changes))
    def mutate_json(fn):
        data = json.loads(jp.read_text())
        fn(data)
        jp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    def mutate_csv(fn):
        with cp.open(encoding="utf-8") as src:
            rows = list(csv.DictReader(src))
        fn(rows)
        with cp.open("w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=["char","frame","time","probability","token_id"])
            writer.writeheader()
            writer.writerows(rows)
    return run, mutate_json, mutate_csv, lp, adapter, kwargs


def assert_rejected(result, status, reason):
    assert result.status.status == status
    assert reason in result.status.reason
    assert result.anchors == []
    assert result.anchor_provenance == []


def test_bypass_1_real_json_csv_loader_invalid(case):
    run, change, *_ = case
    change(lambda d: d.update(source="WRONG_FILE.mp3"))
    assert_rejected(run(), "INVALID", "JSON source conflicts")


def test_bypass_2_csv_only_loader_blocked(case):
    assert_rejected(case[0](json_path=None), "BLOCKED", "Missing JSON")


@pytest.mark.parametrize("wrong", ["other/2016年07月N2听力.mp3", "2016年07月N2听力.mp3", "fake.wav"])
def test_bypass_3_wrong_recording_path(case, wrong):
    assert_rejected(case[0](source_audio=wrong), "INVALID", "Manifest recording path conflicts")


def test_bypass_4_token_id_conflict(case):
    run, _, change, *_ = case
    change(lambda rows: rows[0].update(token_id="1000"))
    assert_rejected(run(), "INVALID", "Cross-source validation failed")


def test_bypass_5_empty_csv(case):
    run, _, change, *_ = case
    change(lambda rows: rows.clear())
    assert_rejected(run(), "INVALID", "anchor count mismatch")


def test_bypass_6_alignment_success_false(case):
    run, change, *_ = case
    change(lambda d: d.update(alignment_success=False, char_alignments=None))
    assert_rejected(run(), "BLOCKED", "Historical alignment failed")


def test_bypass_7_out_of_window_anchor(case):
    run, change, *_ = case
    change(lambda d: d["char_alignments"][0].update(time=240.0))
    assert_rejected(run(), "INVALID", "outside diagnostic window")


def test_bypass_8_missing_diagnostic_window(case):
    run, change, *_ = case
    change(lambda d: d.pop("diagnostic_window"))
    assert_rejected(run(), "BLOCKED", "Missing diagnostic_window")


@pytest.mark.parametrize("fault,status", [("invalid", "INVALID"), ("missing", "BLOCKED")])
def test_loader_status_propagation(case, monkeypatch, fault, status):
    run, _, _, _, adapter, _ = case
    original = adapter.loader.load_evidence_for_sample
    # Inject a fault at the file handoff, then invoke the REAL frozen Loader.
    # Its result is not fabricated or mocked.
    calls = []
    def actual_loader(sample):
        path = Path(sample["evidence_paths"][0])
        if fault == "missing":
            path.unlink()
        else:
            data = json.loads(path.read_text())
            data["char_alignments"][0]["frame"] = 1.5
            path.write_text(json.dumps(data))
        result = original(sample)
        calls.append(result)
        return result
    monkeypatch.setattr(adapter.loader, "load_evidence_for_sample", actual_loader)
    result = run()
    assert len(calls) == 1 and calls[0].status.status == status
    assert result.loader_result is calls[0]
    assert result.status.status == status
    assert not result.anchors and not result.anchor_provenance


def test_real_standardized_output_passes_loader(case):
    run, _, _, _, _, kwargs = case
    result = run()
    assert result.status.status == "OK", result.status.reason
    assert result.loader_result.status.status == "OK"
    assert result.anchors is result.loader_result.anchors
    assert len(result.anchors) == len(result.anchor_provenance) == 10
    standardized = json.loads(result.standardized_evidence_path.read_text())
    assert Path(standardized["source"]) == (ROOT / kwargs["source_audio"]).resolve()
    loader_result = CTCEvidenceLoader(str(ROOT)).load_evidence_for_sample({
        "sample_id": kwargs["sample_id"], "source_audio": kwargs["source_audio"],
        "target_text": kwargs["target_text"],
        "evidence_paths": [str(result.standardized_evidence_path)]})
    assert loader_result.status.status == "OK"
    assert len(loader_result.anchors) == 10
    assert result.provenance["diagnostic_samples"] == 29440
    assert result.provenance["ctc_frames"] == 91
    assert result.provenance["total_pcm_samples"] == 40672536
    assert result.frame_duration == pytest.approx(29440 / 91 / 16000)
    assert result.provenance["ctc_frames_basis"] == "recorded_ctc_frames"
    for i, (a,p) in enumerate(zip(result.anchors, result.anchor_provenance)):
        assert a.target_index == p["target_index"] == i
        assert p["token_id"] == standardized["char_alignments"][i]["token_id"]
        assert p["global_sample"] == a.global_sample == round(a.global_time_seconds * 16000)
        assert set(result.evidence_paths).issubset(a.evidence_sources)
    assert len(result.provenance["evidence_sha256"]) == 4


@pytest.mark.parametrize("mutation,status,reason", [
    (lambda d: d.update(sample_rate=8000), "INVALID", "sample_rate"),
    (lambda d: d.update(sample_rate=16000.0), "INVALID", "sample_rate"),
    (lambda d: d.update(alignment_success="false"), "INVALID", "alignment_success"),
    (lambda d: d.update(char_alignments=[]), "BLOCKED", "Empty char_alignments"),
    (lambda d: d.update(target_text="wrong"), "INVALID", "target_text"),
    (lambda d: d["char_alignments"][0].pop("token_id"), "BLOCKED", "token_id"),
    (lambda d: d["char_alignments"][0].update(token_id=True), "INVALID", "token_id"),
    (lambda d: d["char_alignments"][0].update(probability=True), "INVALID", "probability"),
    (lambda d: d["char_alignments"][0].update(frame=1.5), "INVALID", "frame"),
    (lambda d: d["char_alignments"][0].update(global_sample=1), "INVALID", "global_sample"),
    (lambda d: d["diagnostic_window"].update(end=float("nan")), "INVALID", "Non-finite"),
])
def test_invalid_and_missing_fields(case, mutation, status, reason):
    run, change, *_ = case
    change(mutation)
    assert_rejected(run(), status, reason)


def test_matching_json_csv_wrong_frame_rejected_by_log(case):
    run, change_json, change_csv, *_ = case
    change_json(lambda d: d["char_alignments"][0].update(frame=20))
    change_csv(lambda rows: rows[0].update(frame="20"))
    assert_rejected(run(), "INVALID", "Run-log alignment mismatch")


def test_matching_json_csv_wrong_time_rejected_by_formula(case):
    run, change_json, change_csv, *_ = case
    # Perturb time inside the log's 3-decimal rounding bucket: log text and
    # CSV agree, but the precise frame/time formula must still reject it.
    t = 247.35417582417583 + 0.00001
    change_json(lambda d: d["char_alignments"][0].update(time=t))
    change_csv(lambda rows: rows[0].update(time=str(t)))
    assert_rejected(run(), "INVALID", "Frame/time formula mismatch")


def test_missing_recorded_frame_count_blocks(case):
    run, _, _, log, *_ = case
    log.write_text(re.sub(r"^\s*CTC frames:.*$", "", log.read_text(), flags=re.M))
    assert_rejected(run(), "BLOCKED", "Missing directly recorded")


def test_wrong_recorded_frame_count_invalid(case):
    run, _, _, log, *_ = case
    log.write_text(log.read_text().replace("CTC frames: 91", "CTC frames: 92"))
    assert_rejected(run(), "INVALID", "Logged frame duration conflicts")


def test_wrong_recorded_pcm_count_invalid(case):
    run, _, _, log, *_ = case
    log.write_text(log.read_text().replace("Diagnostic window samples: 29440", "Diagnostic window samples: 29441"))
    assert_rejected(run(), "INVALID", "Recorded PCM sample count")


def test_missing_generator_blocks(case, tmp_path):
    assert_rejected(case[0](generator_path=tmp_path / "not_found.py"), "BLOCKED", "Cannot read")


def test_sample_id_independence(case):
    a = case[0]()
    b = case[0](sample_id="true_rep_unrelated_identifier")
    assert a.status.status == b.status.status == "OK"
    assert [x.global_sample for x in a.anchors] == [x.global_sample for x in b.anchors]


def test_generic_recording_and_repeated_characters(tmp_path):
    # Same generator schema, different recording/target/window; no sample ID
    # or filename constant in the adapter. Synthetic evidence, not benchmark.
    experiment = tmp_path / "experiments" / "generic" / "case"
    experiment.mkdir(parents=True)
    script = (HISTORY / "run_round24.py").read_text()
    script = script.replace("2016年07月N2听力.mp3", "other.wav")
    script = script.replace("ありがとうございます", "ああ")
    gp = experiment / "run_round24.py"
    gp.write_text(script)
    base = json.loads((HISTORY / "results.json").read_text())
    a = base["char_alignments"][:2]
    a[1]["char"] = "あ"
    a[1]["token_id"] = a[0]["token_id"]
    base.update(source="other.wav", target_text="ああ", target_chars=["あ","あ"], char_alignments=a)
    jp = experiment / "results.json"
    jp.write_text(json.dumps(base))
    cp = experiment / "ctc_alignment.csv"
    with cp.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=["char","frame","time","probability","token_id"])
        writer.writeheader()
        writer.writerows(a)
    log = ("Diagnostic window: 246.970 ~ 248.810s\n"
           "Total samples: 40672536 (2542.034s)\n"
           "Diagnostic window samples: 29440 (1.840s)\n"
           "CTC frames: 91\nFrame duration: 20.220ms\nTarget text: ああ\n"
           "SUCCESS: Target characters found in CTC path\n")
    for i,row in enumerate(a):
        log += f"  [{i}] '{row['char']}' -> token ID {row['token_id']}\n"
        log += f"  '{row['char']}': frame {row['frame']}, time {row['time']:.3f}s, prob {row['probability']:.6f}\n"
    (experiment / "run_log.txt").write_text(log)
    result = HistoricalEvidenceAdapter(tmp_path, output_dir=tmp_path / "normalized").adapt_evidence(
        "arbitrary", "ああ", jp, cp, "input/source/other.wav")
    assert result.status.status == "OK", result.status.reason
    assert [x.target_index for x in result.anchors] == [0,1]
    assert result.anchors[0].global_sample < result.anchors[1].global_sample
    assert [p["token_id"] for p in result.anchor_provenance] == [22,22]
