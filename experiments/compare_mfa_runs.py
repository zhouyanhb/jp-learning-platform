"""Measure MFA onset reproducibility across launch conditions on one fixed corpus.

Read-only with respect to the corpus and every subtitle artifact: the corpus is
copied into a new, exclusively created output directory for each run. Nothing is
tuned, no threshold is changed and no verdict is produced; the report only shows
how much the raw first-phone onset moves within a condition (repeat runs) and
between conditions, and which gate decisions flip.

Conditions (each repeated ``--repeats`` times):
  A  plain ``mfa align``, current MFA_ROOT_DIR
  B  plain ``mfa align``, per-run local root (config copied, models symlinked to the same files)
  C  the current preloaded worker (one fresh forked batch job per repetition).
     This exercises the alignment backend; it does not benchmark v2's multi-request session protocol.
  D  as A with the thread variables below set in the environment. MFA may rewrite them at import,
     so the effective values are probed and recorded; D is reported as ineffective if they are not 1.

What the report can and cannot say: it records raw onsets, per-file differences, signed direction
and gate flips. It defines no allowed jitter and attributes nothing. "Not observed outside A's range"
is an observation from few repeats, not evidence of no regression. B vs C differs by more than a
fork (preload, local root, worker process), so a B/C difference is not attributed to forking.

Inputs
  --corpus          directory holding ``<id>.wav`` and ``<id>.lab`` (one line of space-separated tokens)
  --left-counts     JSON ``{id: number of tokens belonging to the left cue}`` (needed for onsets)
  --original-starts optional JSON ``{id: {"origin": s, "old_start": s, "previous_end": s}}``
                    (origin = window start used for the wav; enables the gate comparison)
Every expected output file is recorded (with its SHA-256) when its run finishes; a later missing or changed
output makes --compare-only report the run as incomplete. Files for which MFA wrote nothing at run time
are listed as ``no_output_at_run`` (with counts, frozen at run time) and are an observation, not
incompleteness; an output added afterwards is ``unexpected_outputs``, is never read, and makes the run incomplete. A --left-counts or
--original-starts file that does not cover the corpus exactly is an input error (exit 2).
Exit codes: 0 report written and the run is complete, 2 input problem (including inputs that differ
from the original run in --compare-only), 3 MFA not available, 4 report written but the run is incomplete.
"""
import argparse
from collections import defaultdict
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import sys
import time

CONDITIONS = ("A", "B", "C", "D")
THREAD_VARIABLES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
SPREAD_BINS_MS = (0, 5, 10, 20)
NEAR_GATE_MS = 5          # descriptive column only; changes no admission behaviour
MODEL_FILES = ("acoustic/japanese_mfa.zip", "dictionary/japanese_mfa.dict", "g2p/japanese_mfa.zip")
PROBE = (
    "import json, os\n"
    "import montreal_forced_aligner.command_line.mfa  # what the CLI imports\n"
    "out = {k: os.environ.get(k) for k in %r}\n"
    "try:\n"
    "    from threadpoolctl import threadpool_info\n"
    "    out['threadpools'] = threadpool_info()\n"
    "except Exception as error:\n"
    "    out['threadpools'] = 'unavailable: %%s' %% error\n"
    "try:\n"
    "    import torch\n"
    "    out['torch_threads'] = torch.get_num_threads()\n"
    "except Exception as error:\n"
    "    out['torch_threads'] = 'unavailable: %%s' %% error\n"
    "print(json.dumps(out, default=str))\n"
)


def corpus_digest(corpus):
    digest = hashlib.sha256()
    for path in sorted(Path(corpus).glob("*")):
        if path.is_file():
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def model_digests(root):
    models = Path(root) / "pretrained_models"
    return {name: (sha256_file(models / name) if (models / name).is_file() else None) for name in MODEL_FILES}


def mfa_config(root):
    path = Path(root) / "global_config.yaml"
    return {"path": str(path), "sha256": sha256_file(path), "text": path.read_text(encoding="utf-8", errors="replace")} \
        if path.is_file() else None


def probe_threads(executable, env):
    """Effective thread settings seen by the interpreter that runs MFA (a separate probe process)."""
    import subprocess
    python = Path(executable).resolve().with_name("python")
    if not python.is_file():
        return {"error": "no python beside mfa"}
    try:
        result = subprocess.run([str(python), "-c", PROBE % (THREAD_VARIABLES,)], env=env,
                                capture_output=True, text=True, timeout=300)
        return json.loads(result.stdout.strip().splitlines()[-1]) if result.returncode == 0 else {
            "error": (result.stderr or result.stdout)[-1000:]}
    except Exception as error:
        return {"error": str(error)}


def thread_effective(probe):
    """True / False / None (unknown). Environment variables alone are not evidence: MFA may rewrite them
    at import, so the measured thread counts (threadpoolctl, torch) decide when they are available."""
    if not probe or "error" in probe:
        return None
    if any(probe.get(name) != "1" for name in THREAD_VARIABLES):
        return False
    counts = []
    pools = probe.get("threadpools")
    if isinstance(pools, list):
        counts += [pool.get("num_threads") for pool in pools if isinstance(pool, dict)]
    if isinstance(probe.get("torch_threads"), int):
        counts.append(probe["torch_threads"])
    known = [c for c in counts if isinstance(c, int)]
    if any(c > 1 for c in known):
        return False                              # a measured multi-thread value is decisive
    if len(known) != len(counts):
        return None                               # some pool reported no number
    return True if known else None               # all-"1" environment with no measured count: unknown


def phone_starts(payload):
    """All non-empty phone (label, start) pairs, in order."""
    entries = payload.get("tiers", {}).get("phones", {}).get("entries", [])
    return [(entry[2], entry[0]) for entry in entries if entry[2]]


def onset_of(payload, tokens, left_count):
    from jp_learning_platform.workflow.automatic_subtitle_onset_stage import AutomaticSubtitleOnsetStage
    return AutomaticSubtitleOnsetStage._onset(payload, tokens[:left_count], tokens[left_count:])


def load_run(aligned, labs, left_counts, registered=None):
    """{id: {"onset": s|None, "phones": [...]}} for one run; missing output -> None."""
    result = {}
    for file_id, tokens in labs.items():
        path = Path(aligned) / f"{file_id}.json"
        if (registered is not None and file_id not in registered) or not path.is_file():
            result[file_id] = None
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        onset = onset_of(payload, tokens, left_counts[file_id]) if file_id in (left_counts or {}) else None
        result[file_id] = {"onset": onset, "phones": phone_starts(payload)}
    return result


def _delta_ms(a, b):
    if a is None or b is None:
        return None
    return abs(a - b) * 1000


def compare_pair(run_a, run_b):
    """Per-file onset and all-phone differences between two runs."""
    rows = {}
    for file_id in run_a:
        a, b = run_a[file_id], run_b.get(file_id)
        if a is None or b is None:
            rows[file_id] = {"status": "missing" if (a is None) != (b is None) else "both missing"}
            continue
        same = [x[0] for x in a["phones"]] == [x[0] for x in b["phones"]]
        rows[file_id] = {
            "status": "ok" if same else "phone sequence differs",
            "onset_ms": _delta_ms(a["onset"], b["onset"]),
            "onset_defined": (a["onset"] is not None, b["onset"] is not None),
            "max_phone_ms": max((abs(x[1] - y[1]) * 1000 for x, y in zip(a["phones"], b["phones"])),
                                default=0.0) if same else None,
        }
    return rows


def histogram(values):
    values = [v for v in values if v is not None]
    return {"n": len(values), "max_ms": round(max(values, default=0.0), 3),
            **{f">{b}ms": sum(v > b + 1e-6 for v in values) for b in SPREAD_BINS_MS}}


def gate(onset, spec):
    from jp_learning_platform.workflow.automatic_subtitle_onset_stage import AutomaticSubtitleOnsetStage
    if onset is None:
        return None
    start = round(spec["origin"] + onset, 6)
    advance = round((spec["old_start"] - start) * 1000)
    gap = round((start - spec["previous_end"]) * 1000)
    near = any(abs(value - edge) <= NEAR_GATE_MS for value, edge in ((advance, 100), (advance, 450), (gap, 100)))
    return {"start": start, "advance_ms": advance, "gap_ms": gap, "near_gate": near,
            "eligible": AutomaticSubtitleOnsetStage._eligible(start, spec["old_start"], spec["previous_end"])}


def _labelled(runs):
    """{condition: {label: run|None}}. Lists are labelled by position (A1, A2, ...); dicts keep their labels,
    and a None run is an absent run that keeps its place."""
    result = {}
    for name, value in runs.items():
        items = value.items() if isinstance(value, dict) else ((f"{name}{i + 1}", r) for i, r in enumerate(value))
        result[name] = dict(items)
    return result


def _onsets(runs, file_id):
    return [r[file_id]["onset"] for r in runs if r is not None and r.get(file_id) and r[file_id]["onset"] is not None]


def summarize(runs, starts=None):
    """runs: {condition: [run, ...] | {label: run|None}}, run = {id: {...}|None}. Original run labels are kept."""
    labelled = _labelled(runs)
    report = {"within": {}, "between": {}, "gate_flips": []}
    names = [c for c in CONDITIONS if labelled.get(c)]
    present = {c: [r for r in labelled[c].values() if r is not None] for c in names}
    file_ids = []
    for c in names:
        for r in present[c]:
            file_ids += [f for f in r if f not in file_ids]
    for name in names:
        pairs = [compare_pair(a, b) for a, b in itertools.combinations(present[name], 2)]
        report["within"][name] = {
            "pairs": len(pairs),
            "onset": histogram([row.get("onset_ms") for p in pairs for row in p.values()]),
            "all_phones": histogram([row.get("max_phone_ms") for p in pairs for row in p.values()]),
            "structure_differs": sorted({f for p in pairs for f, r in p.items() if r["status"] != "ok"}),
        }
    for first, second in itertools.combinations(names, 2):
        pairs = [compare_pair(a, b) for a in present[first] for b in present[second]]
        report["between"][f"{first}-{second}"] = {
            "pairs": len(pairs),
            "onset": histogram([row.get("onset_ms") for p in pairs for row in p.values()]),
            "all_phones": histogram([row.get("max_phone_ms") for p in pairs for row in p.values()]),
            "structure_differs": sorted({f for p in pairs for f, r in p.items() if r["status"] != "ok"}),
        }
    report["direction"] = {}
    for name in names:
        for other in names:
            if name >= other:
                continue
            later = earlier = equal = 0
            signed = []
            for file_id in file_ids:
                a, b = _onsets(present[name], file_id), _onsets(present[other], file_id)
                if not a or not b:
                    continue
                delta = (sum(b) / len(b) - sum(a) / len(a)) * 1000        # other minus name; positive = other later
                signed.append(delta)
                later += delta > 1e-6
                earlier += delta < -1e-6
                equal += abs(delta) <= 1e-6
            report["direction"][f"{other}-minus-{name}"] = {
                "later": later, "earlier": earlier, "equal": equal,
                "mean_signed_ms": round(sum(signed) / len(signed), 4) if signed else None}
    report["outside_A_range"] = {}
    if "A" in names:
        for name in names:
            if name == "A":
                continue
            counts = {"within": 0, "later": 0, "earlier": 0, "both": 0, "undefined": 0}
            for file_id in file_ids:
                a, b = _onsets(present["A"], file_id), _onsets(present[name], file_id)
                if not a or not b:
                    counts["undefined"] += 1
                else:
                    below, above = min(b) < min(a) - 1e-6, max(b) > max(a) + 1e-6
                    counts["both" if below and above else "earlier" if below else "later" if above else "within"] += 1
            report["outside_A_range"][name] = {
                **counts, "note": "observation over few repeats; 'within' is not evidence of no regression"}
    report["per_file"] = {
        file_id: {label: (None if run is None or not run.get(file_id) else run[file_id]["onset"])
                  for name in names for label, run in labelled[name].items()}
        for file_id in file_ids}
    if starts:
        report["gate_missing"] = []
        for file_id, spec in sorted(starts.items()):
            row = []
            for name in names:
                for label, run in labelled[name].items():
                    entry = None if run is None else run.get(file_id)
                    if run is None:
                        row.append((label, {"status": "run_missing", "eligible": None}))
                    elif entry is None:
                        row.append((label, {"status": "missing", "eligible": None}))
                    elif entry["onset"] is None:
                        # target located and parsed, no first phone: the stage keeps the original start
                        row.append((label, {"status": "no_onset", "eligible": False}))
                    else:
                        row.append((label, {"status": "ok", **gate(entry["onset"], spec)}))
            info = report["per_file"].setdefault(file_id, {})
            info["gate"] = {label: dict(g) for label, g in row}
            info["near_gate"] = any(g.get("near_gate") for _, g in row)
            absent = [label for label, g in row if g["status"] == "missing"]
            if absent:
                report["gate_missing"].append({"id": file_id, "missing_runs": absent})
            valid = [(label, g) for label, g in row if g["eligible"] is not None]
            if len({g["eligible"] for _, g in valid}) > 1:          # only valid True <-> False counts
                report["gate_flips"].append({
                    "id": file_id,
                    "runs": {label: dict(g) for label, g in row},
                    "same_condition": any(
                        len({g["eligible"] for l, g in valid if l[0] == c}) > 1 for c in names),
                })
    return report


def _align_worker(executable, corpus, aligned, temporary):
    """Use the existing one-shot worker even for this single batch job.

    The production singleton dispatcher uses a plain CLI for a one-job request;
    condition C explicitly requires the preloaded parent and fresh child.
    """
    import subprocess
    from jp_learning_platform.workflow import automatic_subtitle_onset_stage as stage

    python = Path(executable).resolve().with_name("python")
    if os.name != "posix" or not python.is_file():
        raise RuntimeError("worker unavailable for condition C: POSIX and python beside mfa required")
    worker = Path(stage.__file__).with_name("_mfa_onset_worker.py")
    request = temporary.parent / "worker-request.json"
    request.write_text(json.dumps([dict(corpus=str(corpus.resolve()), output=str(aligned.resolve()),
                                        temporary=str(temporary.resolve()))]), encoding="utf-8")
    result = subprocess.run(
        [str(python), str(worker), str(request)], capture_output=True, text=True,
        env={**os.environ, "PYTHONHASHSEED": stage.MFA_PYTHON_HASH_SEED},
    )
    if result.returncode:
        log = temporary / "worker.log"
        details = log.read_text(encoding="utf-8", errors="replace")[-4000:] if log.is_file() else ""
        raise RuntimeError("condition C alignment failed:\n" + (result.stderr or result.stdout) + details)


def run_conditions(corpus, out, conditions, repeats, executable, after_run=None):
    from jp_learning_platform.workflow import automatic_subtitle_onset_stage as stage
    timings = {}
    root = Path(os.environ.get("MFA_ROOT_DIR") or "~/Documents/MFA").expanduser()
    for condition in conditions:
        for repeat in range(1, repeats + 1):
            directory = out / "runs" / f"{condition}{repeat}"
            directory.mkdir(parents=True)
            work = directory / "corpus"
            shutil.copytree(corpus, work)
            aligned, temporary = directory / "aligned", directory / "mfa"
            saved = dict(os.environ)
            try:
                if condition == "B":
                    local = directory / "model-root"
                    local.mkdir()
                    if (root / "global_config.yaml").is_file():
                        shutil.copyfile(root / "global_config.yaml", local / "global_config.yaml")
                    (local / "pretrained_models").symlink_to(root / "pretrained_models")
                    if model_digests(local) != model_digests(root):
                        raise RuntimeError("condition B does not see the same model files")
                    os.environ["MFA_ROOT_DIR"] = str(local)
                if condition == "D":
                    os.environ.update({name: "1" for name in THREAD_VARIABLES})
                started = time.perf_counter()
                if condition == "C":
                    _align_worker(executable, work, aligned, temporary)
                else:
                    stage.AutomaticSubtitleOnsetStage._align(executable, work, aligned, temporary)
                timings[f"{condition}{repeat}"] = round(time.perf_counter() - started, 3)
            finally:
                os.environ.clear()
                os.environ.update(saved)
            if after_run is not None:
                after_run(f"{condition}{repeat}", timings[f"{condition}{repeat}"])
    return timings


MANIFEST = "run-manifest.json"


def digest_or_none(path):
    return sha256_file(path) if path else None


def write_manifest(out, manifest):
    target = Path(out) / MANIFEST
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)


def expected_runs(manifest):
    return [f"{c}{i}" for c in manifest["conditions"] for i in range(1, manifest["repeats"] + 1)]


def output_snapshot(directory, lab_ids):
    """Digest of every output present now, plus the ids for which MFA wrote nothing (an observation)."""
    outputs, absent = {}, []
    for file_id in lab_ids:
        path = Path(directory) / "aligned" / f"{file_id}.json"
        if path.is_file():
            outputs[file_id] = sha256_file(path)
        else:
            absent.append(file_id)
    return outputs, absent


def check_completeness(out, manifest):
    """Expected runs, expected outputs (as recorded when each run finished) and saved-corpus integrity.

    ``no_output_at_run`` (MFA wrote nothing for a file) is an observation made at run time and does not
    make the run incomplete; a recorded output that is now missing or changed, or an output that was not
    recorded (added later), does; later files never change the recorded observation."""
    done = manifest.get("runs_done", {})
    missing, altered_corpus, missing_outputs, altered_outputs, no_output, unexpected = [], [], {}, {}, {}, {}
    for name in expected_runs(manifest):
        directory = Path(out) / "runs" / name
        if name not in done or not (directory / "aligned").is_dir():
            missing.append(name)
            continue
        if corpus_digest(directory / "corpus") != manifest["inputs"]["corpus_sha256"]:
            altered_corpus.append(name)
        for file_id, digest in done[name]["outputs"].items():
            path = directory / "aligned" / f"{file_id}.json"
            if not path.is_file():
                missing_outputs.setdefault(name, []).append(file_id)
            elif sha256_file(path) != digest:
                altered_outputs.setdefault(name, []).append(file_id)
        registered = set(done[name]["outputs"])
        extra = sorted(path.stem for path in (directory / "aligned").glob("*.json") if path.stem not in registered)
        if extra:
            unexpected[name] = extra          # appeared after the run was recorded: not evidence of that run
        if done[name].get("no_output_at_run"):
            no_output[name] = list(done[name]["no_output_at_run"])      # frozen at run time
    finished = bool(manifest.get("finished"))
    return {"expected_runs": expected_runs(manifest), "missing_runs": missing,
            "runs_with_altered_corpus": altered_corpus, "missing_outputs": missing_outputs,
            "altered_outputs": altered_outputs, "unexpected_outputs": unexpected, "no_output_at_run": no_output,
            "no_output_at_run_counts": {name: len(ids) for name, ids in no_output.items()},
            "run_finished": finished,
            "complete": finished and not (missing or altered_corpus or missing_outputs or altered_outputs or unexpected)}


def validate_targets(labs, left_counts, starts):
    """Problems that would silently turn a configuration gap into a measured result."""
    problems = []
    if left_counts is not None:
        problems += [f"left-counts missing for {i}" for i in labs if i not in left_counts]
        problems += [f"left-counts has unknown id {i}" for i in left_counts if i not in labs]
        problems += [f"left-counts for {i} must be between 1 and {len(labs[i]) - 1}"
                     for i in left_counts if i in labs and not 1 <= left_counts[i] < len(labs[i])]
    if starts is not None:
        problems += [f"original-starts missing for {i}" for i in labs if i not in starts]
        problems += [f"original-starts has unknown id {i}" for i in starts if i not in labs]
        for i, spec in starts.items():
            if not isinstance(spec, dict) or not all(
                    isinstance(spec.get(k), (int, float)) and not isinstance(spec.get(k), bool)
                    for k in ("origin", "old_start", "previous_end")):
                problems.append(f"original-starts for {i} needs numeric origin, old_start, previous_end")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new directory; must not exist")
    parser.add_argument("--left-counts", type=Path)
    parser.add_argument("--original-starts", type=Path)
    parser.add_argument("--conditions", default="ABCD")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--compare-only", action="store_true",
                        help="re-read a finished or interrupted run under --out; conditions, repeats and "
                             "metadata come from its run-manifest.json, never from the current arguments")
    args = parser.parse_args(argv)
    conditions = [c for c in args.conditions.upper() if c in CONDITIONS]
    if not args.corpus.is_dir() or (not args.compare_only and (not conditions or args.repeats < 2)):
        print("need a corpus directory, valid conditions and --repeats >= 2", file=sys.stderr)
        return 2
    labs = {}
    for lab in sorted(args.corpus.glob("*.lab")):
        if not lab.with_suffix(".wav").is_file():
            print(f"missing wav for {lab.name}", file=sys.stderr)
            return 2
        labs[lab.stem] = lab.read_text(encoding="utf-8").split()
    if not labs:
        print("corpus has no .lab files", file=sys.stderr)
        return 2
    left_counts = ({k: int(v) for k, v in json.loads(args.left_counts.read_text()).items()}
                   if args.left_counts else None)       # None = not provided; {} = provided but empty
    starts = json.loads(args.original_starts.read_text()) if args.original_starts else None
    if starts is not None and left_counts is None:
        print("--original-starts needs --left-counts", file=sys.stderr)
        return 2
    problems = validate_targets(labs, left_counts, starts)
    if problems:
        print("target configuration problems:\n" + "\n".join(problems[:50]), file=sys.stderr)
        return 2
    inputs = {"corpus_sha256": corpus_digest(args.corpus), "left_counts_sha256": digest_or_none(args.left_counts),
              "original_starts_sha256": digest_or_none(args.original_starts), "files": len(labs)}
    root = Path(os.environ.get("MFA_ROOT_DIR") or "~/Documents/MFA").expanduser()
    if args.compare_only:
        try:
            manifest = json.loads((args.out / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"--compare-only needs a readable {args.out / MANIFEST}", file=sys.stderr)
            return 2
        mismatched = sorted(k for k, v in manifest["inputs"].items() if inputs.get(k) != v)
        if mismatched:
            print("inputs differ from the original run: " + ", ".join(mismatched), file=sys.stderr)
            return 2
        conditions = manifest["conditions"]
    else:
        from jp_learning_platform.workflow import automatic_subtitle_onset_stage as stage
        try:
            executable = stage.check_automatic_subtitle_onset_dependencies()
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 3
        try:
            args.out.mkdir(parents=True)                  # exclusive: never reuse an output directory
        except FileExistsError:
            print(f"{args.out} already exists", file=sys.stderr)
            return 2
        metadata = {"conditions": conditions, "repeats": args.repeats, "thread_variables_in_D": THREAD_VARIABLES,
                    "mfa_root_dir": os.environ.get("MFA_ROOT_DIR"), "mfa_executable": executable,
                    "mfa_python_hash_seed": stage.MFA_PYTHON_HASH_SEED,
                    "condition_C_backend": "current one-shot preloaded worker with one fresh forked batch job",
                    "gate": "100-450 ms advance, >=100 ms after previous end",
                    "near_gate_description_ms": NEAR_GATE_MS,
                    "model_sha256_before": model_digests(root), "mfa_global_config": mfa_config(root)}
        probes = {"A": probe_threads(executable, dict(os.environ))}
        pinned = dict(os.environ, **{name: "1" for name in THREAD_VARIABLES})
        probes["D"] = probe_threads(executable, pinned)
        effective = thread_effective(probes["D"])
        metadata["effective_threads_probe"] = {
            **probes, "D_effective": "unknown" if effective is None else effective,
            "note": "separate probe process importing the MFA CLI with each condition's environment; "
                    "environment variables alone are not treated as proof; the real runs are not instrumented"}
        manifest = {"conditions": conditions, "repeats": args.repeats, "inputs": inputs,
                    "metadata": metadata, "finished": False, "timings_seconds": {}, "runs_done": {}}
        write_manifest(args.out, manifest)                # a run that dies midway stays marked unfinished

        def record(name, seconds):
            outputs, absent = output_snapshot(args.out / "runs" / name, labs)
            manifest["runs_done"][name] = {"outputs": outputs, "no_output_at_run": absent}
            manifest["timings_seconds"][name] = seconds
            write_manifest(args.out, manifest)

        run_conditions(args.corpus, args.out, conditions, args.repeats, executable, after_run=record)
        metadata["model_sha256_after"] = model_digests(root)
        metadata["models_unchanged"] = metadata["model_sha256_before"] == metadata["model_sha256_after"]
        manifest["finished"] = True
        write_manifest(args.out, manifest)
        if effective is not True:
            print("warning: condition D is not confirmed single-threaded; see effective_threads_probe",
                  file=sys.stderr)
    completeness = check_completeness(args.out, manifest)
    runs = {}
    for condition in conditions:
        runs[condition] = {          # original labels; an absent run keeps its place as None
            n: (None if n in completeness["missing_runs"] or n in completeness["runs_with_altered_corpus"]
                else load_run(args.out / "runs" / n / "aligned", labs, left_counts,
                              registered=set(manifest["runs_done"][n]["outputs"])))
            for n in expected_runs(manifest) if n[0] == condition}
    report = {"complete": completeness["complete"], "completeness": completeness,
              "metadata": {**manifest["metadata"], "inputs": manifest["inputs"]},
              "timings_seconds": manifest["timings_seconds"], **summarize(runs, starts)}
    if args.compare_only:
        report["compare_only"] = {"verified_inputs_match_manifest": True}
    target = args.out / ("report-compare.json" if args.compare_only else "report.json")
    with target.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(f"wrote {target}")
    if not completeness["complete"]:
        print("INCOMPLETE: " + json.dumps(completeness, ensure_ascii=False), file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
