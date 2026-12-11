"""Read-only replay: what does the planner choose when a hand-marked quotation range is protected?

For each case the SAME sentence is rebuilt three times through the real
``WordSubtitleBuilder._display_cues``, with the builder's safety filter wrapped:

  baseline      nothing excluded
  range_only    cuts strictly inside the hand-marked range are removed
  range_extra   range_only, plus the extra offsets named in the case

Each step reports, from the builder's own helper calls (via the display-boundary
probe), the cuts that survive the safety filter, the priority the planner was
given, the chosen cuts, and each cue's length and duration. Nothing is re-derived.

Limits, stated so the output is not over-read:
* Diagnostic of the CURRENT code and default configuration, not a reconstruction
  of the run that produced the artifact. No audio is read.
* The planner does not expose which of its rounds produced a path. The report
  gives ``cue_exceeds_max_chars`` / ``cue_exceeds_max_seconds`` per cue instead;
  an exceeding cue means the path was accepted either as a bounded complete clause
  or by the overflow round. It does not say which.
* A removed or surviving cut is not a naturalness judgement. ``human_judgment`` is
  ``null`` unless the case file gives one for that offset, in which case it must be
  ``natural``, ``unnatural`` or ``unjudged``. Even when every step looks right this
  shows only what the planner does under these hand-set constraints.
* The extra excluded offsets are diagnostic input, not a rule.

Case file (JSON list). A case names its sentence explicitly (recording, segment
position, sentence index); the stage-06 artifact of each recording is taken from
the registration file and its digest is verified. ``contains`` is an optional
check that the located sentence is the intended one::

    [{"label": "2021-12", "recording": "2021-12", "segment": 176, "sentence_index": 0,
      "contains": "買い物をするときは", "range": [0, 37], "extra_excluded_offsets": [38],
      "expected_range_only_cuts": [38], "judgments": {"32": "unnatural"}}]

Control check: every extra excluded offset must be a cut that ``range_only`` itself
chose, and ``expected_range_only_cuts`` (optional) must equal ``range_only``'s cuts.
Otherwise the case is reported as ``control_deviated`` (exit status 1): an exclusion
that removed nothing is not evidence.

``safe`` is the builder's own filter result (after the replay's exclusions);
``candidate_for_plan`` is what reached the dynamic programme and is ``null`` when
the planner was not called (``planner_called`` is false), so "no candidate" and
"planner not run" stay distinct.

Real Sudachi and GiNZA are required. Output is created exclusively and never
replaces an input.

    PYTHONPATH=src python3 experiments/replay_manual_quote_range_plan.py CASES.json --output OUT.json
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import probe_display_boundaries as probe  # noqa: E402

STEPS = ("baseline", "range_only", "range_extra")
JUDGMENTS = {"natural", "unnatural", "unjudged"}
REGISTRATION = Path("docs/cut-review-current-cuts-preparation-2026-11-10/registration.json")
EXIT_OK, EXIT_DEVIATED, EXIT_INPUT, EXIT_ERROR = 0, 1, 2, 3


class CaseError(ValueError):
    """The case file or the selected sentence is unusable."""


def load_cases(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise CaseError("the case file must be a non-empty JSON list")
    seen = set()
    for case in data:
        label = case.get("label")
        if not label or label in seen:
            raise CaseError(f"each case needs a unique label: {label!r}")
        seen.add(label)
        if not case.get("recording") or not all(
                isinstance(case.get(k), int) and case[k] >= 0 for k in ("segment", "sentence_index")):
            raise CaseError(f"{label}: 'recording', integer 'segment' and 'sentence_index' are required")
        if "contains" in case and not case["contains"]:
            raise CaseError(f"{label}: 'contains', when given, must not be empty")
        expected = case.get("expected_range_only_cuts")
        if expected is not None and not (isinstance(expected, list)
                                         and all(isinstance(o, int) for o in expected)):
            raise CaseError(f"{label}: expected_range_only_cuts must be a list of integers")
        bounds = case.get("range")
        start, end = bounds if isinstance(bounds, list) and len(bounds) == 2 else (None, None)
        if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end):
            raise CaseError(f"{label}: 'range' must be [start, end] with 0 <= start < end")
        for offset in case.get("extra_excluded_offsets", []):
            if not isinstance(offset, int):
                raise CaseError(f"{label}: extra_excluded_offsets must be integers")
        for offset, value in case.get("judgments", {}).items():
            if not str(offset).isdigit() or value not in JUDGMENTS:
                raise CaseError(f"{label}: judgments map an offset to one of {sorted(JUDGMENTS)}")
    return data


def excluded_offsets(case: dict, step: str) -> frozenset[int]:
    if step == "baseline":
        return frozenset()
    start, end = case["range"]
    covered = set(range(start + 1, end))  # strictly inside, as the fixture's coverage rule
    if step == "range_extra":
        covered |= set(case.get("extra_excluded_offsets", []))
    return frozenset(covered)


@contextlib.contextmanager
def _excluding(module, offsets):
    """Wrap the builder's safety filter so cuts at ``offsets`` are never candidates."""
    original = module._safe_display_boundary_indexes

    def filtered(sentence, boundaries, analyzer, *args, **kwargs):
        result = original(sentence, boundaries, analyzer, *args, **kwargs)
        last = len(boundaries) - 1
        return tuple(i for i in result if i in (0, last) or boundaries[i][0] not in offsets)

    module._safe_display_boundary_indexes = filtered
    try:
        yield
    finally:
        module._safe_display_boundary_indexes = original


def _step_report(sentence, builder, syntax, case, step):
    from jp_learning_platform.infrastructure import word_subtitle_builder as w

    offsets = excluded_offsets(case, step)
    with _excluding(w, offsets):
        report = probe.probe_sentence(sentence, builder, syntax)
    judgments = {int(k): v for k, v in case.get("judgments", {}).items()}
    max_chars, max_seconds = report["max_chars"], report["max_seconds"]
    rows = report.get("boundaries", ())
    planner_called = report["branch"] == "dynamic_programming"
    remaining = [
        {"offset": row["offset"], "left": row["left"], "right": row["right"],
         "safe": row["safe"], "candidate_for_plan": row["candidate_for_plan"],
         "priority": row["priority"], "plan_priority": row["plan_priority"],
         "complete_clause": row["complete_clause"], "chosen_cut": row["chosen_cut"],
         "human_judgment": judgments.get(row["offset"])}
        for row in rows if (row["safe"] or row["candidate_for_plan"])
        and 0 < row["index"] < len(rows) - 1]
    chosen, cues = [], []
    for cue in report["cues"]:
        chars = len(cue["text"])
        seconds = round(cue["end"] - cue["start"], 3)
        cues.append({"text": cue["text"], "chars": chars, "seconds": seconds,
                     "cue_exceeds_max_chars": chars > max_chars,
                     "cue_exceeds_max_seconds": seconds > max_seconds})
    position = 0
    for cue in cues[:-1]:
        position += len(cue["text"])
        chosen.append(position)
    return {"step": step, "excluded_offsets": sorted(offsets), "branch": report["branch"],
            "planner_called": planner_called, "boundaries_after_filter": remaining, "chosen_cuts": chosen, "cues": cues,
            "whole_sentence_kept": len(cues) == 1}


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def registered_artifacts(registration: Path, recordings) -> dict[str, Path]:
    """Stage-06 artifact path per recording, taken from the registration, digest verified."""
    entries = {e["recording"]: e for e in json.loads(Path(registration).read_text(encoding="utf-8"))["inputs"]}
    paths = {}
    for recording in sorted(set(recordings)):
        if recording not in entries:
            raise CaseError(f"recording {recording!r} is not in the registration")
        path = Path(entries[recording]["prebuilder_input"])
        if _sha(path) != entries[recording]["sha256"]:
            raise CaseError(f"registered input digest differs: {path}")
        paths[recording] = path
    return paths


def _locate(sentences_by_recording, case):
    found = [(p, n, s) for p, n, s in sentences_by_recording[case["recording"]]
             if (p, n) == (case["segment"], case["sentence_index"])]
    if len(found) != 1:
        raise CaseError(f"{case['label']}: segment {case['segment']} sentence {case['sentence_index']} "
                        f"matched {len(found)} sentences in {case['recording']}, need exactly 1")
    if "contains" in case and case["contains"] not in found[0][2].text:
        raise CaseError(f"{case['label']}: the located sentence does not contain {case['contains']!r}")
    return found[0]


def control_check(case, steps) -> dict:
    """Did the planned control actually happen? An exclusion that removed nothing proves nothing."""
    range_only = steps[1]["chosen_cuts"]
    extras = case.get("extra_excluded_offsets", [])
    selected = {str(o): o in range_only for o in extras}
    expected = case.get("expected_range_only_cuts")
    problems = [f"extra offset {o} is not a cut chosen by range_only" for o in extras
                if o not in range_only]
    if expected is not None and sorted(expected) != sorted(range_only):
        problems.append(f"range_only chose {sorted(range_only)}, expected {sorted(expected)}")
    return {"extra_offsets_selected_by_range_only": selected,
            "expected_range_only_cuts": expected, "range_only_cuts": range_only,
            "status": "control_deviated" if problems else "as_planned", "problems": problems}


def run(sentences_by_recording, cases, builder, syntax) -> list[dict]:
    results = []
    for case in cases:
        position, number, sentence = _locate(sentences_by_recording, case)
        start, end = case["range"]
        if end > len(sentence.text):
            raise CaseError(f"{case['label']}: range end {end} is past the sentence length "
                            f"{len(sentence.text)}")
        steps = [_step_report(sentence, builder, syntax, case, step) for step in STEPS]
        baseline = steps[0]["chosen_cuts"]
        for item in steps:
            item["cuts_removed_vs_baseline"] = sorted(set(baseline) - set(item["chosen_cuts"]))
            item["cuts_added_vs_baseline"] = sorted(set(item["chosen_cuts"]) - set(baseline))
        results.append({"label": case["label"], "recording": case["recording"],
                        "control": control_check(case, steps), "segment_position": position,
                        "sentence_number": number, "text": sentence.text, "range": [start, end],
                        "extra_excluded_offsets": case.get("extra_excluded_offsets", []),
                        "steps": steps})
    return results


def write_report(report, path: Path, protected=()) -> None:
    path = Path(path)
    for other in protected:
        if path.resolve() == Path(other).resolve():
            raise FileExistsError(f"refusing to replace an input: {path}")
    with open(path, "x", encoding="utf-8") as handle:  # exclusive: never overwrites
        json.dump(report, handle, ensure_ascii=False, indent=1)


def _print(results):
    for result in results:
        print(f"\n=== {result['label']}  range {result['range']}")
        print(result["text"])
        for step in result["steps"]:
            print(f"-- {step['step']}: cuts {step['chosen_cuts']} "
                  f"(removed {step['cuts_removed_vs_baseline']}, added {step['cuts_added_vs_baseline']})"
                  f"{'  [whole sentence kept]' if step['whole_sentence_kept'] else ''}")
            for cue in step["cues"]:
                flags = ("  >chars" if cue["cue_exceeds_max_chars"] else "") + (
                    "  >seconds" if cue["cue_exceeds_max_seconds"] else "")
                print(f"     {cue['chars']:>3}字 {cue['seconds']:>6.2f}s  {cue['text']}{flags}")
            shown = ", ".join(
                f"{c['offset']}({'plan' if c['candidate_for_plan'] else 'safe-only' if c['safe'] else '-'}"
                f" {c['plan_priority']}|{c['human_judgment'] or 'pending'})"
                for c in step["boundaries_after_filter"])
            print(f"     planner_called={step['planner_called']}; safe/candidates "
                  f"offset(role priority|judgment): {shown or 'none'}")
        control = result["control"]
        print(f"-- control: {control['status']}" + "".join(f"\n     ! {p}" for p in control["problems"]))


def main(argv=None, *, builder=None, syntax=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases", type=Path)
    parser.add_argument("--registration", type=Path, default=REGISTRATION)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.cases)
        if args.output.exists():
            raise CaseError(f"output already exists: {args.output}")
        for other in (args.cases, args.registration):
            if args.output.resolve() == other.resolve():
                raise CaseError(f"--output must not be an input: {args.output}")
        if builder is None:
            from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
            builder = WordSubtitleBuilder()
        if syntax is None:
            from jp_learning_platform.infrastructure.japanese_display_syntax import (
                GinzaDisplaySyntaxAnalyzer)
            syntax = builder.syntax_analyzer or GinzaDisplaySyntaxAnalyzer()
        if builder.analyzer is None:
            from dataclasses import replace
            from jp_learning_platform.infrastructure.japanese_word_normalizer import (
                SudachiMorphologicalAnalyzer)
            builder = replace(builder, analyzer=SudachiMorphologicalAnalyzer())
        artifacts = registered_artifacts(args.registration, [c["recording"] for c in cases])
        sentences = {rec: list(probe._load_sentences(path)) for rec, path in artifacts.items()}
        results = run(sentences, cases, builder, syntax)
    except (CaseError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_INPUT
    except Exception as error:  # missing parser or dictionary: not a result
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_ERROR
    try:
        write_report(results, args.output)
    except FileExistsError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_INPUT
    _print(results)
    return EXIT_DEVIATED if any(r["control"]["status"] == "control_deviated" for r in results) else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
