import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments import compare_mfa_runs as cmp
from jp_learning_platform.workflow import automatic_subtitle_onset_stage as stage


def payload(start, left="前", right="次", label="ts"):
    return {"tiers": {
        "words": {"entries": [[0, 1, left], [start, 3, right]]},
        "phones": {"entries": [[0, .5, "a"], [start, start + .1, label]]},
    }}


def run(onsets, label="ts"):
    labs = {k: ["前", "次"] for k in onsets}
    return {k: ({"onset": v, "phones": cmp.phone_starts(payload(v, label=label))} if v is not None else None)
            for k, v in onsets.items()}


def test_phone_starts_and_onset_follow_the_stage_rule():
    assert cmp.phone_starts(payload(1.8)) == [("a", 0), ("ts", 1.8)]
    assert cmp.onset_of(payload(1.8), ["前", "次"], 1) == 1.8
    assert cmp.onset_of(payload(1.8), ["前", "X"], 1) is None          # words differ
    assert cmp.onset_of(payload(1.8, label="spn"), ["前", "次"], 1) is None


def test_within_and_between_spread_are_reported_separately():
    runs = {"A": [run({"1": 1.800}), run({"1": 1.810})],
            "C": [run({"1": 1.800}), run({"1": 1.800})]}
    report = cmp.summarize(runs)
    assert report["within"]["A"]["onset"] == {"n": 1, "max_ms": 10.0, ">0ms": 1, ">5ms": 1, ">10ms": 0, ">20ms": 0}
    assert report["within"]["C"]["onset"]["max_ms"] == 0
    assert report["between"]["A-C"]["pairs"] == 4
    assert report["between"]["A-C"]["onset"]["n"] == 4 and report["between"]["A-C"]["onset"][">5ms"] == 2


def test_gate_flip_is_listed_with_whether_it_happens_inside_one_condition():
    spec = {"1": {"origin": 0.0, "old_start": 2.0, "previous_end": 1.0}}
    runs = {"A": [run({"1": 1.898}), run({"1": 1.908})], "C": [run({"1": 1.898})]}   # 102 ms vs 92 ms
    flips = cmp.summarize(runs, spec)["gate_flips"]
    assert [f["id"] for f in flips] == ["1"]
    assert flips[0]["runs"]["A1"]["eligible"] is True and flips[0]["runs"]["A2"]["eligible"] is False
    assert flips[0]["same_condition"] is True
    runs = {"A": [run({"1": 1.898}), run({"1": 1.898})], "C": [run({"1": 1.908})]}
    assert cmp.summarize(runs, spec)["gate_flips"][0]["same_condition"] is False
    runs = {"A": [run({"1": 1.898}), run({"1": 1.899})]}
    assert cmp.summarize(runs, spec)["gate_flips"] == []


def test_structure_difference_and_missing_output_are_flagged_not_averaged():
    runs = {"A": [run({"1": 1.8, "2": 1.8}), run({"1": 1.8, "2": None})]}
    runs["A"][1]["1"] = {"onset": 1.8, "phones": [("x", 0), ("ts", 1.8)]}
    report = cmp.summarize(runs)
    assert report["within"]["A"]["structure_differs"] == ["1", "2"]
    assert report["within"]["A"]["onset"]["n"] == 1


def make_corpus(tmp_path, ids=("1", "2")):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for i in ids:
        (corpus / f"{i}.wav").write_bytes(b"w" + i.encode())
        (corpus / f"{i}.lab").write_text("前 次\n", encoding="utf-8")
    (tmp_path / "counts.json").write_text(json.dumps({i: 1 for i in ids}))
    (tmp_path / "starts.json").write_text(json.dumps(
        {i: {"origin": 0.0, "old_start": 2.0, "previous_end": 1.0} for i in ids}))
    return corpus


@pytest.fixture
def fake_mfa(monkeypatch):
    seen = []

    def align(executable, corpus, output, temporary):
        # 1.898 normally; the thread-pinned condition D lands one frame later
        start = 1.908 if os.environ.get("OMP_NUM_THREADS") == "1" else 1.898
        seen.append((os.environ.get("MFA_ROOT_DIR"), Path(corpus).name))
        local = os.environ.get("MFA_ROOT_DIR", "")
        if local.endswith("model-root"):
            assert (Path(local) / "pretrained_models").is_dir()     # models must resolve in the local root
        Path(output).mkdir(parents=True)
        for lab in Path(corpus).glob("*.lab"):
            (Path(output) / f"{lab.stem}.json").write_text(json.dumps(payload(start)))

    monkeypatch.setattr(stage, "check_automatic_subtitle_onset_dependencies", lambda: "/x/mfa")
    monkeypatch.setattr(stage.AutomaticSubtitleOnsetStage, "_align", staticmethod(align))
    monkeypatch.setattr(cmp, "_align_worker", align)
    monkeypatch.setenv("MFA_ROOT_DIR", "/orig/root")
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)
    return seen


def test_end_to_end_runs_all_conditions_leaves_corpus_and_environment_untouched(tmp_path, fake_mfa, monkeypatch):
    corpus = make_corpus(tmp_path)
    before = cmp.corpus_digest(corpus)
    root = tmp_path / "mfa-root"
    (root / "pretrained_models").mkdir(parents=True)
    monkeypatch.setenv("MFA_ROOT_DIR", str(root))
    out = tmp_path / "out"
    code = cmp.main(["--corpus", str(corpus), "--out", str(out), "--repeats", "2",
                     "--left-counts", str(tmp_path / "counts.json"),
                     "--original-starts", str(tmp_path / "starts.json")])
    assert code == 0
    assert cmp.corpus_digest(corpus) == before
    assert os.environ["MFA_ROOT_DIR"] == str(root) and "OMP_NUM_THREADS" not in os.environ
    report = json.loads((out / "report.json").read_text())
    assert report["metadata"]["inputs"]["corpus_sha256"] == before and report["complete"] is True
    assert set(report["timings_seconds"]) == {f"{c}{i}" for c in "ABCD" for i in (1, 2)}
    assert report["within"]["A"]["onset"]["max_ms"] == 0
    assert report["between"]["A-D"]["onset"]["max_ms"] == 10.0
    assert {f["id"] for f in report["gate_flips"]} == {"1", "2"}
    assert all(f["same_condition"] is False for f in report["gate_flips"])
    # B used a per-run local root, A did not
    used = [r for r, _ in fake_mfa]
    assert sum(bool(r) and r.endswith("model-root") for r in used) == 2        # condition B, two repeats
    assert sum(r == str(root) for r in used) == 6                              # A, C and D keep the original root
    assert cmp.main(["--corpus", str(corpus), "--out", str(out), "--repeats", "2"]) == 2   # no reuse of out


def test_compare_only_reads_existing_runs_without_running_mfa(tmp_path, fake_mfa, monkeypatch):
    corpus = make_corpus(tmp_path)
    out = tmp_path / "out"
    args = ["--corpus", str(corpus), "--out", str(out), "--repeats", "2", "--conditions", "AC",
            "--left-counts", str(tmp_path / "counts.json")]
    assert cmp.main(args) == 0
    calls = len(fake_mfa)
    assert cmp.main(args + ["--compare-only"]) == 0
    assert len(fake_mfa) == calls and (out / "report-compare.json").is_file()


def test_input_and_dependency_problems_have_distinct_exit_codes(tmp_path, monkeypatch):
    corpus = make_corpus(tmp_path)
    assert cmp.main(["--corpus", str(corpus), "--out", str(tmp_path / "o"), "--repeats", "1"]) == 2
    assert cmp.main(["--corpus", str(tmp_path / "nope"), "--out", str(tmp_path / "o")]) == 2
    assert cmp.main(["--corpus", str(corpus), "--out", str(tmp_path / "o"),
                     "--original-starts", str(tmp_path / "starts.json")]) == 2
    (corpus / "2.wav").unlink()
    assert cmp.main(["--corpus", str(corpus), "--out", str(tmp_path / "o")]) == 2
    (tmp_path / "x").mkdir()
    corpus = make_corpus(tmp_path / "x")

    def missing():
        raise RuntimeError("no mfa")

    monkeypatch.setattr(stage, "check_automatic_subtitle_onset_dependencies", missing)
    assert cmp.main(["--corpus", str(corpus), "--out", str(tmp_path / "o2")]) == 3


def test_condition_c_refuses_to_silently_fall_back(tmp_path, fake_mfa, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("worker unavailable for condition C: no python beside mfa")

    monkeypatch.setattr(cmp, "_align_worker", unavailable)
    with pytest.raises(RuntimeError, match="no python beside mfa"):
        cmp.main(["--corpus", str(make_corpus(tmp_path)), "--out", str(tmp_path / "o"),
                  "--conditions", "C", "--repeats", "2"])


def test_direction_is_signed_and_a_range_is_an_observation_not_a_verdict():
    runs = {"A": [run({"1": 1.800, "2": 1.800, "3": 1.800}), run({"1": 1.810, "2": 1.800, "3": 1.800})],
            "C": [run({"1": 1.805, "2": 1.830, "3": 1.790}), run({"1": 1.805, "2": 1.830, "3": 1.790})]}
    report = cmp.summarize(runs)
    direction = report["direction"]["C-minus-A"]
    assert (direction["later"], direction["earlier"], direction["equal"]) == (1, 1, 1)
    assert direction["mean_signed_ms"] == pytest.approx((30 - 10) / 3, abs=1e-3)   # +30, -10, 0 ms
    assert report["outside_A_range"]["C"]["within"] == 1
    assert report["outside_A_range"]["C"]["later"] == 1 and report["outside_A_range"]["C"]["earlier"] == 1
    assert "not evidence" in report["outside_A_range"]["C"]["note"]
    assert report["per_file"]["1"] == {"A1": 1.8, "A2": 1.81, "C1": 1.805, "C2": 1.805}


def test_near_gate_is_descriptive_and_does_not_change_eligibility():
    specs = {"1": {"origin": 0.0, "old_start": 2.0, "previous_end": 1.0},      # advance 98 -> near, ineligible
             "2": {"origin": 0.0, "old_start": 2.0, "previous_end": 1.0},      # advance 200 -> not near
             "3": {"origin": 0.0, "old_start": 2.0, "previous_end": 1.80}}     # gap 102 -> near
    runs = {"A": [run({"1": 1.902, "2": 1.800, "3": 1.902}), run({"1": 1.902, "2": 1.800, "3": 1.902})]}
    per_file = cmp.summarize(runs, specs)["per_file"]
    assert [per_file[i]["near_gate"] for i in "123"] == [True, False, True]
    assert per_file["1"]["gate"]["A1"]["eligible"] is False
    assert per_file["3"]["gate"]["A1"]["gap_ms"] == 102


def test_model_digests_config_and_probe(tmp_path):
    root = tmp_path / "root"
    models = root / "pretrained_models"
    (models / "acoustic").mkdir(parents=True)
    (models / "acoustic" / "japanese_mfa.zip").write_bytes(b"model")
    digests = cmp.model_digests(root)
    assert digests["acoustic/japanese_mfa.zip"] is not None and digests["dictionary/japanese_mfa.dict"] is None
    (root / "global_config.yaml").write_text("num_jobs: 3\n")
    assert cmp.mfa_config(root)["text"] == "num_jobs: 3\n" and cmp.mfa_config(tmp_path) is None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "mfa").touch()
    assert "error" in cmp.probe_threads(str(bin_dir / "mfa"), {})
    python = bin_dir / "python"
    python.write_text("#!/bin/sh\necho '{\"OMP_NUM_THREADS\": \"8\"}'\n")
    python.chmod(0o755)
    probe = cmp.probe_threads(str(bin_dir / "mfa"), {})
    assert probe == {"OMP_NUM_THREADS": "8"} and not cmp.thread_effective(probe)
    assert cmp.thread_effective({name: "1" for name in cmp.THREAD_VARIABLES}) is None


def test_metadata_records_models_config_and_whether_thread_pinning_took_effect(tmp_path, fake_mfa, monkeypatch):
    corpus = make_corpus(tmp_path)
    root = tmp_path / "mfa-root"
    (root / "pretrained_models" / "g2p").mkdir(parents=True)
    (root / "pretrained_models" / "g2p" / "japanese_mfa.zip").write_bytes(b"g2p")
    (root / "global_config.yaml").write_text("num_jobs: 1\n")
    monkeypatch.setenv("MFA_ROOT_DIR", str(root))
    monkeypatch.setattr(cmp, "probe_threads", lambda executable, env: {"OMP_NUM_THREADS": "4"})
    out = tmp_path / "out"
    assert cmp.main(["--corpus", str(corpus), "--out", str(out), "--repeats", "2", "--conditions", "AD"]) == 0
    meta = json.loads((out / "report.json").read_text())["metadata"]
    assert meta["effective_threads_probe"]["D_effective"] is False
    assert meta["models_unchanged"] is True and meta["model_sha256_before"]["g2p/japanese_mfa.zip"]
    assert meta["mfa_global_config"]["text"] == "num_jobs: 1\n"


def test_condition_b_fails_if_it_does_not_see_the_same_models(tmp_path, fake_mfa, monkeypatch):
    corpus = make_corpus(tmp_path)
    root = tmp_path / "mfa-root"
    (root / "pretrained_models").mkdir(parents=True)
    monkeypatch.setenv("MFA_ROOT_DIR", str(root))
    real = cmp.model_digests
    monkeypatch.setattr(cmp, "model_digests",
                        lambda r: {"x": "other"} if str(r).endswith("model-root") else real(r))
    with pytest.raises(RuntimeError, match="same model files"):
        cmp.main(["--corpus", str(corpus), "--out", str(tmp_path / "o"), "--conditions", "B", "--repeats", "2"])


ONES = {name: "1" for name in cmp.THREAD_VARIABLES}


def test_thread_effectiveness_uses_measured_counts_and_admits_unknown():
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": 8}], "torch_threads": 8}) is False
    assert cmp.thread_effective({**ONES, "threadpools": "unavailable: x", "torch_threads": 8}) is False
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": 1}], "torch_threads": 1}) is True
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": 1}, {"num_threads": 1}],
                                 "torch_threads": "unavailable: y"}) is True
    assert cmp.thread_effective({**ONES, "threadpools": "unavailable: x", "torch_threads": "unavailable: y"}) is None
    assert cmp.thread_effective({**ONES, "threadpools": [], "torch_threads": "unavailable"}) is None
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": None}], "torch_threads": 1}) is None
    assert cmp.thread_effective({"error": "boom"}) is None and cmp.thread_effective(None) is None
    assert cmp.thread_effective({**ONES, "OMP_NUM_THREADS": "4", "torch_threads": 1}) is False


def test_a_range_reports_both_sides_when_both_are_exceeded():
    runs = {"A": [run({"1": 1.800, "2": 1.800}), run({"1": 1.810, "2": 1.810})],
            "C": [run({"1": 1.790, "2": 1.805}), run({"1": 1.820, "2": 1.806})]}
    counts = cmp.summarize(runs)["outside_A_range"]["C"]
    assert (counts["both"], counts["within"], counts["earlier"], counts["later"]) == (1, 1, 0, 0)


SPEC = {"1": {"origin": 0.0, "old_start": 2.0, "previous_end": 1.0}}


def test_missing_output_is_listed_separately_and_never_counted_as_a_flip():
    runs = {"A": [run({"1": 1.8}), run({"1": None})]}                 # second run produced no output
    report = cmp.summarize(runs, SPEC)
    assert report["gate_flips"] == []
    assert report["gate_missing"] == [{"id": "1", "missing_runs": ["A2"]}]
    assert report["per_file"]["1"]["gate"]["A2"] == {"status": "missing", "eligible": None}


def test_only_valid_true_false_pairs_flip_and_no_onset_keeps_its_reason():
    no_onset = {"1": {"onset": None, "phones": []}}
    runs = {"A": [run({"1": 1.8}), no_onset]}                          # eligible vs valid "no onset" -> flip
    report = cmp.summarize(runs, SPEC)
    assert [f["id"] for f in report["gate_flips"]] == ["1"]
    assert report["gate_flips"][0]["runs"]["A2"]["status"] == "no_onset"
    runs = {"A": [run({"1": 1.8}), run({"1": 1.95}), run({"1": None})]}   # True, False and missing
    report = cmp.summarize(runs, SPEC)
    assert len(report["gate_flips"]) == 1 and report["gate_missing"][0]["missing_runs"] == ["A3"]
    runs = {"A": [run({"1": 1.8}), run({"1": 1.8}), run({"1": None})]}     # True, True, missing: no flip
    assert cmp.summarize(runs, SPEC)["gate_flips"] == []


def finished_run(tmp_path, fake_mfa, conditions="AC", extra=()):
    corpus = make_corpus(tmp_path)
    out = tmp_path / "out"
    base = ["--corpus", str(corpus), "--out", str(out), "--left-counts", str(tmp_path / "counts.json")]
    assert cmp.main(base + ["--repeats", "3", "--conditions", conditions, *extra]) == 0
    return corpus, out, base


def test_compare_only_inherits_the_original_run_not_the_current_arguments(tmp_path, fake_mfa):
    corpus, out, base = finished_run(tmp_path, fake_mfa)
    assert cmp.main(base + ["--compare-only", "--repeats", "2", "--conditions", "D"]) == 0
    report = json.loads((out / "report-compare.json").read_text())
    assert report["metadata"]["repeats"] == 3 and report["metadata"]["conditions"] == ["A", "C"]
    assert report["within"]["A"]["pairs"] == 3 and "D" not in report["within"]
    assert report["complete"] is True and report["compare_only"]["verified_inputs_match_manifest"] is True


def test_compare_only_without_a_manifest_or_with_empty_runs_is_not_a_success(tmp_path, fake_mfa):
    corpus = make_corpus(tmp_path)
    out = tmp_path / "out"
    (out / "runs").mkdir(parents=True)
    base = ["--corpus", str(corpus), "--out", str(out), "--compare-only"]
    assert cmp.main(base) == 2                                          # no manifest: identity unknown
    cmp.write_manifest(out, {"conditions": ["A"], "repeats": 3, "finished": True,
                             "inputs": {"corpus_sha256": cmp.corpus_digest(corpus), "left_counts_sha256": None,
                                        "original_starts_sha256": None, "files": 2},
                             "metadata": {"conditions": ["A"], "repeats": 3}, "timings_seconds": {}})
    assert cmp.main(base) == 4                                          # manifest says 3 runs, none exist
    report = json.loads((out / "report-compare.json").read_text())
    assert report["complete"] is False and report["completeness"]["missing_runs"] == ["A1", "A2", "A3"]


def test_compare_only_reports_a_missing_round_and_an_interrupted_run_as_incomplete(tmp_path, fake_mfa):
    import shutil
    corpus, out, base = finished_run(tmp_path, fake_mfa)
    shutil.rmtree(out / "runs" / "C3")
    assert cmp.main(base + ["--compare-only"]) == 4
    report = json.loads((out / "report-compare.json").read_text())
    assert report["complete"] is False and report["completeness"]["missing_runs"] == ["C3"]


def test_unfinished_manifest_is_incomplete_even_when_every_run_directory_exists(tmp_path, fake_mfa):
    corpus, out, base = finished_run(tmp_path, fake_mfa)
    manifest = json.loads((out / cmp.MANIFEST).read_text())
    manifest["finished"] = False                                        # as left by a run that died midway
    cmp.write_manifest(out, manifest)
    assert cmp.main(base + ["--compare-only"]) == 4
    completeness = json.loads((out / "report-compare.json").read_text())["completeness"]
    assert completeness["run_finished"] is False and completeness["missing_runs"] == []


def test_compare_only_rejects_changed_inputs_and_altered_saved_corpus(tmp_path, fake_mfa):
    corpus, out, base = finished_run(tmp_path, fake_mfa)
    (tmp_path / "counts.json").write_text(json.dumps({"1": 1, "2": 2}))
    assert cmp.main(base + ["--compare-only"]) == 2                     # counts file differs from the original run
    (tmp_path / "counts.json").write_text(json.dumps({"1": 1, "2": 1}))
    assert cmp.main(base + ["--compare-only"]) == 0
    (out / "report-compare.json").unlink()
    (corpus / "1.lab").write_text("前 次 次\n", encoding="utf-8")
    assert cmp.main(base + ["--compare-only"]) == 2                     # corpus differs from the original run
    (corpus / "1.lab").write_text("前 次\n", encoding="utf-8")
    (out / "runs" / "A2" / "corpus" / "1.wav").write_bytes(b"tampered")
    assert cmp.main(base + ["--compare-only"]) == 4
    assert json.loads((out / "report-compare.json").read_text())["completeness"]["runs_with_altered_corpus"] == ["A2"]


def test_d_effective_is_unknown_when_probe_has_no_measured_counts(tmp_path, fake_mfa, monkeypatch):
    corpus = make_corpus(tmp_path)
    monkeypatch.setattr(cmp, "probe_threads", lambda executable, env: dict(ONES))
    out = tmp_path / "out"
    assert cmp.main(["--corpus", str(corpus), "--out", str(out), "--repeats", "2", "--conditions", "AD"]) == 0
    probe = json.loads((out / "report.json").read_text())["metadata"]["effective_threads_probe"]
    assert probe["D_effective"] == "unknown"


def test_a_known_multithread_value_is_not_hidden_by_an_unknown_one():
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": None}, {"num_threads": 8}]}) is False
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": None}], "torch_threads": 1}) is None
    assert cmp.thread_effective({**ONES, "threadpools": [{"num_threads": 8}], "torch_threads": "unavailable"}) is False


def test_original_run_labels_survive_a_missing_middle_run():
    runs = {"A": {"A1": run({"1": 1.800}), "A2": None, "A3": run({"1": 1.830})}}
    report = cmp.summarize(runs, SPEC)
    assert report["per_file"]["1"]["A1"] == 1.8 and report["per_file"]["1"]["A2"] is None
    assert report["per_file"]["1"]["A3"] == 1.83
    assert report["per_file"]["1"]["gate"]["A2"] == {"status": "run_missing", "eligible": None}
    assert report["gate_flips"] == [] and report["within"]["A"]["pairs"] == 1
    assert report["gate_missing"] == []            # a missing run is reported by completeness, not as a missing file
    omitted = cmp.summarize({"A": {"A1": run({"1": 1.800}), "A3": run({"1": 1.830})}})   # A2 not listed at all
    assert set(omitted["per_file"]["1"]) == {"A1", "A3"} and omitted["per_file"]["1"]["A3"] == 1.83


def test_compare_only_keeps_a3_as_a3_when_a2_is_deleted(tmp_path, fake_mfa):
    import shutil
    corpus, out, base = finished_run(tmp_path, fake_mfa, conditions="A")
    shutil.rmtree(out / "runs" / "A2")
    assert cmp.main(base + ["--compare-only"]) == 4
    report = json.loads((out / "report-compare.json").read_text())
    assert set(report["per_file"]["1"]) == {"A1", "A2", "A3"} and report["per_file"]["1"]["A2"] is None
    assert report["per_file"]["1"]["A3"] is not None and report["completeness"]["missing_runs"] == ["A2"]


def test_a_deleted_or_changed_output_file_makes_the_run_incomplete(tmp_path, fake_mfa):
    corpus, out, base = finished_run(tmp_path, fake_mfa, conditions="A")
    (out / "runs" / "A2" / "aligned" / "1.json").unlink()
    assert cmp.main(base + ["--compare-only"]) == 4
    completeness = json.loads((out / "report-compare.json").read_text())["completeness"]
    assert completeness["complete"] is False and completeness["missing_outputs"] == {"A2": ["1"]}
    (out / "report-compare.json").unlink()
    (out / "runs" / "A2" / "aligned" / "1.json").write_text(json.dumps(payload(1.5)))
    assert cmp.main(base + ["--compare-only"]) == 4
    completeness = json.loads((out / "report-compare.json").read_text())["completeness"]
    assert completeness["altered_outputs"] == {"A2": ["1"]} and completeness["missing_outputs"] == {}


def test_a_file_mfa_never_wrote_is_an_observation_not_incompleteness(tmp_path, fake_mfa, monkeypatch):
    real = stage.AutomaticSubtitleOnsetStage._align

    def align(executable, corpus, output, temporary):
        real(executable, corpus, output, temporary)
        (Path(output) / "2.json").unlink()

    monkeypatch.setattr(stage.AutomaticSubtitleOnsetStage, "_align", staticmethod(align))
    corpus, out, base = finished_run(tmp_path, fake_mfa, conditions="A")        # exit 0
    assert cmp.main(base + ["--compare-only"]) == 0
    report = json.loads((out / "report-compare.json").read_text())
    assert report["complete"] is True and report["completeness"]["no_output_at_run"]["A1"] == ["2"]


@pytest.mark.parametrize("counts, starts, message", [
    ({"1": 1}, None, "left-counts missing for 2"),
    ({"1": 1, "2": 1, "9": 1}, None, "unknown id 9"),
    ({"1": 1, "2": 2}, None, "must be between 1 and 1"),
    ({"1": 1, "2": 1}, {"1": {"origin": 0, "old_start": 2, "previous_end": 1}}, "original-starts missing for 2"),
    ({"1": 1, "2": 1}, {"1": {"origin": 0, "old_start": 2, "previous_end": 1},
                        "2": {"origin": "0", "old_start": 2, "previous_end": 1}}, "needs numeric"),
])
def test_incomplete_target_configuration_is_an_input_error_not_a_measured_rejection(
        tmp_path, fake_mfa, capsys, counts, starts, message):
    corpus = make_corpus(tmp_path)
    (tmp_path / "counts.json").write_text(json.dumps(counts))
    args = ["--corpus", str(corpus), "--out", str(tmp_path / "out"), "--repeats", "2", "--conditions", "A",
            "--left-counts", str(tmp_path / "counts.json")]
    if starts is not None:
        (tmp_path / "starts.json").write_text(json.dumps(starts))
        args += ["--original-starts", str(tmp_path / "starts.json")]
    assert cmp.main(args) == 2
    assert message in capsys.readouterr().err
    assert not (tmp_path / "out").exists()                    # nothing was run


def test_validation_also_guards_compare_only(tmp_path, fake_mfa):
    corpus, out, base = finished_run(tmp_path, fake_mfa, conditions="A")
    (tmp_path / "counts.json").write_text(json.dumps({"1": 1}))
    assert cmp.main(base + ["--compare-only"]) == 2


def test_output_added_after_the_run_is_flagged_never_read_and_leaves_the_observation_frozen(
        tmp_path, fake_mfa, monkeypatch):
    real = stage.AutomaticSubtitleOnsetStage._align

    def align(executable, corpus, output, temporary):
        real(executable, corpus, output, temporary)
        (Path(output) / "2.json").unlink()                 # MFA wrote nothing for file 2 in every run

    monkeypatch.setattr(stage.AutomaticSubtitleOnsetStage, "_align", staticmethod(align))
    extra = ["--original-starts", str(tmp_path / "starts.json")]
    corpus, out, base = finished_run(tmp_path, fake_mfa, conditions="A", extra=extra)
    base += extra
    assert cmp.main(base + ["--compare-only"]) == 0
    first = json.loads((out / "report-compare.json").read_text())
    assert first["completeness"]["no_output_at_run_counts"] == {"A1": 1, "A2": 1, "A3": 1}
    (out / "report-compare.json").unlink()
    (out / "runs" / "A1" / "aligned" / "2.json").write_text(json.dumps(payload(1.8)))     # added later
    assert cmp.main(base + ["--compare-only"]) == 4
    report = json.loads((out / "report-compare.json").read_text())
    completeness = report["completeness"]
    assert completeness["complete"] is False and completeness["unexpected_outputs"] == {"A1": ["2"]}
    assert completeness["no_output_at_run"]["A1"] == ["2"]                  # the historical observation is unchanged
    assert completeness["no_output_at_run_counts"] == {"A1": 1, "A2": 1, "A3": 1}
    assert report["per_file"]["2"]["A1"] is None                            # the late file was not used as evidence
    assert report["per_file"]["2"]["gate"]["A1"]["status"] == "missing"


def test_explicitly_empty_mappings_are_validated_as_missing_ids(tmp_path, fake_mfa, capsys):
    corpus = make_corpus(tmp_path)
    (tmp_path / "empty.json").write_text("{}")
    base = ["--corpus", str(corpus), "--out", str(tmp_path / "out"), "--repeats", "2", "--conditions", "A"]
    assert cmp.main(base + ["--left-counts", str(tmp_path / "empty.json")]) == 2
    assert "left-counts missing for 1" in capsys.readouterr().err
    assert cmp.main(base + ["--left-counts", str(tmp_path / "counts.json"),
                            "--original-starts", str(tmp_path / "empty.json")]) == 2
    assert "original-starts missing for 1" in capsys.readouterr().err
    assert cmp.main(base + ["--original-starts", str(tmp_path / "empty.json")]) == 2     # starts without counts
    assert not (tmp_path / "out").exists()
    assert cmp.main(base) == 0                                                           # omitted files remain fine


@pytest.mark.skipif(os.name != "posix", reason="Condition C requires fork workers")
def test_condition_c_uses_existing_worker_and_pinned_seed(tmp_path, monkeypatch):
    import subprocess

    executable = tmp_path / "mfa"
    executable.touch()
    (tmp_path / "python").touch()
    monkeypatch.setenv("PYTHONHASHSEED", "731")
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert Path(command[1]) == Path(stage.__file__).with_name("_mfa_onset_worker.py")
        jobs = json.loads(Path(command[2]).read_text())
        assert jobs == [dict(corpus=str((tmp_path / "corpus").resolve()),
                             output=str((tmp_path / "aligned").resolve()),
                             temporary=str((tmp_path / "mfa-work").resolve()))]
        assert kwargs["env"]["PYTHONHASHSEED"] == stage.MFA_PYTHON_HASH_SEED
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", run)
    cmp._align_worker(str(executable), tmp_path / "corpus", tmp_path / "aligned", tmp_path / "mfa-work")
    assert len(calls) == 1
    assert os.environ["PYTHONHASHSEED"] == "731"


@pytest.mark.skipif(os.name != "posix", reason="Condition C requires fork workers")
def test_condition_c_worker_failure_is_reported_with_job_log(tmp_path, monkeypatch):
    import subprocess

    executable = tmp_path / "mfa"
    executable.touch()
    (tmp_path / "python").touch()
    temporary = tmp_path / "mfa-work"
    temporary.mkdir()
    (temporary / "worker.log").write_text("alignment traceback")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw:
                        SimpleNamespace(returncode=1, stderr="child failed", stdout=""))
    with pytest.raises(RuntimeError, match="child failed.*alignment traceback"):
        cmp._align_worker(str(executable), tmp_path / "corpus", tmp_path / "aligned", temporary)
