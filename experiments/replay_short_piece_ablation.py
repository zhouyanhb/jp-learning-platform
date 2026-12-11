"""Read-only report: where does the short-piece character penalty decide a cut?

For every sentence in the given stage artifacts, the REAL ``WordSubtitleBuilder``
runs once and the arguments of its ``_select_display_plan`` call are recorded.
The production planner is then called again on the same arguments in two forms:

* unchanged (it must return the recorded plan, otherwise the sentence is listed
  as a harness mismatch and not interpreted), and
* with ONE edit made to the production source at run time: the character term
  ``max(0, 10 - chars) * 2`` of the short-piece cost is replaced by ``0``.

No copy of the cost formula is involved and nothing is rounded, so every term
the planner currently has (including ones added after this script was written)
stays in force. The edit is a single exact substring replacement of the live
source; if the substring is not found exactly once the planner has changed and
the script stops before analysing anything, naming the planner's source hash.

It is a development diagnostic. It names the cuts that one term moves; it does
not say which result is better, chooses no weight, and its output must not be
used to tune a weight on the same material and then call it validated.

Read-only; writes only the optional ``--json`` file (never an input). Real Sudachi
and GiNZA are required.

    python3 experiments/replay_short_piece_ablation.py ARTIFACT [ARTIFACT ...] --json out.json
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import probe_display_boundaries as probe  # noqa: E402

DEFAULT_NEEDLE = "max(0, 10 - chars) * 2"
DEFAULT_REPLACEMENT = "0"


class IncompatiblePlanner(RuntimeError):
    """The live planner source no longer contains the single edit point."""


def ablated_planner(module, needle=DEFAULT_NEEDLE, replacement=DEFAULT_REPLACEMENT):
    """The live ``_select_display_plan`` with ``needle`` replaced once; same globals."""
    source = inspect.getsource(module._select_display_plan)
    found = source.count(needle)
    if found != 1:
        raise IncompatiblePlanner(
            f"expected exactly one occurrence of {needle!r} in _select_display_plan, found {found} "
            f"(planner source sha256 {probe.planner_source_sha256(module)})")
    namespace = dict(module.__dict__)
    exec(compile(source.replace(needle, replacement), "<ablated _select_display_plan>", "exec"), namespace)
    return namespace["_select_display_plan"]


def _pieces(text, boundaries, plan):
    return [text[boundaries[a][0]:boundaries[b][0]] for a, b in zip(plan, plan[1:])]


def analyse_sentence(sentence, builder, ablated, module=None):
    """Return a status dict: not_planned / harness_mismatch / unchanged / changed."""
    from jp_learning_platform.infrastructure import word_subtitle_builder as w
    module = module or w
    live = module._select_display_plan
    record = {}
    with probe._recording(module, record):
        cues = builder._display_cues(sentence)
    select = record.get("_select_display_plan")
    if not select:
        if len(cues) == 1:
            reason = "whole sentence kept (early return or a preserve-whole branch)"
        else:
            reason = "cut by the short-main-clause plan, not by the planner"
        return {"status": "not_planned", "reason": reason}
    call = select[0]
    real = tuple(call["result"])
    again = tuple(live(*call["args"], **call["kwargs"]))
    if again != real:
        return {"status": "harness_mismatch",
                "reason": "re-running the unchanged planner on the recorded arguments gave a "
                          "different plan, so the comparison is not interpreted",
                "recorded_plan": list(real), "rerun_plan": list(again)}
    without = tuple(ablated(*call["args"], **call["kwargs"]))
    if without == real:
        return {"status": "unchanged"}
    boundaries, priorities = call["args"][0], call["args"][1]
    return {"status": "changed", "text": sentence.text,
            "start_seconds": sentence.time_range.start_seconds,
            "real_cuts": _pieces(sentence.text, boundaries, real),
            "without_term_cuts": _pieces(sentence.text, boundaries, without),
            "short_pieces_in_real_plan": [p for p in _pieces(sentence.text, boundaries, real)
                                          if len(p) < 10],
            "priorities_at_real_cuts": [round(priorities.get(i, 0.), 1) for i in real[1:-1]],
            "priorities_at_without_term_cuts": [round(priorities.get(i, 0.), 1) for i in without[1:-1]]}


def main(argv=None, *, builder=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("artifacts", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    if args.json and any(probe._same_file(a, args.json) for a in args.artifacts):
        parser.error("--json must not be an input artifact")
    from jp_learning_platform.infrastructure import word_subtitle_builder as w
    try:
        ablated = ablated_planner(w)
    except IncompatiblePlanner as error:
        print("stopped before analysis: " + str(error), file=sys.stderr)
        return 3
    planner_hash = probe.planner_source_sha256(w)
    if builder is None:
        from dataclasses import replace
        from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
        builder = replace(w.WordSubtitleBuilder(), analyzer=SudachiMorphologicalAnalyzer())
    report = []
    for artifact in args.artifacts:
        counts = {"sentences": 0, "not_planned": 0, "harness_mismatch": 0, "unchanged": 0, "changed": 0}
        changed, mismatched = [], []
        for position, number, sentence in probe._load_sentences(artifact):
            counts["sentences"] += 1
            result = analyse_sentence(sentence, builder, ablated, w)
            counts[result["status"]] += 1
            where = {"segment_position": position, "sentence_number": number,
                     "start_seconds": sentence.time_range.start_seconds}
            if result["status"] == "changed":
                changed.append({**where, **result})
            elif result["status"] == "harness_mismatch":
                mismatched.append({**where, "text": sentence.text, **result})
        report.append({"artifact": str(artifact), "planner_source_sha256": planner_hash,
                       "edit": {"replace": DEFAULT_NEEDLE, "with": DEFAULT_REPLACEMENT},
                       "counts": counts, "changed": changed, "harness_mismatch": mismatched})
        print(f"\n=== {artifact}   (planner source sha256 {planner_hash[:12]})")
        print("   ".join(f"{k}={v}" for k, v in counts.items()))
        for item in mismatched:
            print(f"  NOT INTERPRETED segment {item['segment_position']} at "
                  f"{item['start_seconds']:.1f}s: {item['reason']}")
        for item in changed:
            print(f"\n  segment {item['segment_position']} at {item['start_seconds']:.1f}s")
            print("   real:         " + " | ".join(item["real_cuts"]))
            print("   without term: " + " | ".join(item["without_term_cuts"]))
            print(f"   priorities at cuts: real {item['priorities_at_real_cuts']}, "
                  f"without term {item['priorities_at_without_term_cuts']}")
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
