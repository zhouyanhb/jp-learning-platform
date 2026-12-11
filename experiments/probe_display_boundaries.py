"""Current-version diagnostic: what did the subtitle builder see when it cut a sentence?

Input is a stage artifact whose ``context.document.segments`` hold sentences in
the pipeline-cache payload format (the artifact written just before subtitle
building). Each selected sentence is rebuilt and passed through the *real*
``WordSubtitleBuilder._display_cues`` once. While it runs, the probe records the
actual arguments and results of the builder's own helpers (priorities, safe
cuts, complete-clause set, the plan call), so nothing is re-derived. The
numbers shown are therefore whatever the code under ``src`` computes now.

Limits, stated so the output is not over-read:
* It is a diagnostic of the CURRENT code and CURRENT default configuration. It
  does not restore the configuration of the run that produced the artifact and
  does not claim to reproduce that run's decisions.
* ``gap`` is the gap between neighbouring aligned units, not a measured audio
  pause. The aligner can absorb a real pause into the preceding unit.
* No audio is read; cut timing and playback are not examined.
* Dependency tokens (``--tokens``) come from one extra parse made by the probe;
  they are not captured from the builder's own call.

Read-only: it writes nothing except the optional ``--json`` file, which may not
be the input file. Real Sudachi and GiNZA are required.

    python3 experiments/probe_display_boundaries.py ARTIFACT --contains 'そうですね' --tokens
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import inspect
import json
import os
import sys
from pathlib import Path

_HOOKED = ("_timed_boundaries", "_display_boundary_priorities", "_safe_display_boundary_indexes",
           "_complete_clause_boundary_indexes", "_short_main_clause_plan", "_select_display_plan")


def planner_source_sha256(module) -> str:
    return hashlib.sha256(inspect.getsource(module._select_display_plan).encode("utf-8")).hexdigest()


def _load_sentences(path: Path):
    from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
    data = json.loads(path.read_text(encoding="utf-8"))
    for segment in data["context"]["document"]["segments"]:
        for number, payload in enumerate(segment.get("sentences", ())):
            yield segment.get("position"), number, _sentence_from_payload(payload)


def _selected(sentences, contains, start, end, limit):
    chosen = []
    for position, number, sentence in sentences:
        text_ok = not contains or any(token in sentence.text for token in contains)
        time_ok = (start is None or end is None
                   or (sentence.time_range.end_seconds >= start
                       and sentence.time_range.start_seconds <= end))
        if text_ok and time_ok:
            chosen.append((position, number, sentence))
        if len(chosen) >= limit:
            break
    return chosen


@contextlib.contextmanager
def _recording(module, record):
    """Wrap the builder's helpers by name; record every call, change nothing.

    Every hooked name is checked before anything is replaced, and installation
    itself is inside the restore guard, so no failure leaves a wrapper behind.
    """
    missing = [name for name in _HOOKED if not callable(getattr(module, name, None))]
    if missing:
        raise RuntimeError("the builder no longer has the helper(s) this probe hooks: "
                           + ", ".join(missing))
    originals = {}
    try:
        for name in _HOOKED:
            original = getattr(module, name)

            def wrapper(*args, __original=original, __name=name, **kwargs):
                result = __original(*args, **kwargs)
                record.setdefault(__name, []).append(
                    {"args": args, "kwargs": kwargs, "result": result})
                return result
            setattr(module, name, wrapper)
            originals[name] = original  # only what was really replaced is restored
        yield
    finally:
        for name, original in originals.items():
            setattr(module, name, original)


def _plan_arguments(call):
    """(boundaries, priorities, safe, max_chars, max_seconds, complete) of a plan call."""
    names = ("boundaries", "priorities", "safe_indexes", "max_chars", "max_seconds",
             "complete_clause_indexes")
    values = dict(zip(names, call["args"]))
    values.update(call["kwargs"])
    values.setdefault("complete_clause_indexes", frozenset())
    return tuple(values[name] for name in names)


def probe_sentence(sentence, builder, syntax):
    """Plain-data description of what the current builder did with ``sentence``."""
    from jp_learning_platform.infrastructure import word_subtitle_builder as w

    record = {}
    with _recording(w, record):
        cues = builder._display_cues(sentence)
    config = builder.config
    report = {"text": sentence.text, "start_seconds": sentence.time_range.start_seconds,
              "end_seconds": sentence.time_range.end_seconds, "max_chars": config.max_chars,
              "max_seconds": config.max_duration_seconds,
              "display_revision": getattr(builder, "display_revision", None),
              "scope": "current code and default configuration; not a reconstruction of the "
                       "original run; aligned gaps are not measured audio pauses"}
    report["cues"] = [{"text": t, "start": round(r.start_seconds, 3), "end": round(r.end_seconds, 3)}
                      for t, r, _, _ in cues]
    boundary_calls = record.get("_timed_boundaries")
    if not boundary_calls or len(boundary_calls[0]["result"]) < 3:
        report.update(branch="no_plan_computed (too few timed boundaries or early return)",
                      boundaries=[])
        return report
    boundaries = boundary_calls[0]["result"]
    select = record.get("_select_display_plan")
    clause = record.get("_short_main_clause_plan")
    if select:
        branch = "dynamic_programming"
    elif len(cues) == 1:
        branch = "whole_sentence (early return or a preserve-whole branch)"
    else:
        branch = "short_main_clause_plan"
    report["branch"] = branch
    report["clause_plan_returned"] = None if not clause else list(clause[0]["result"] or ())
    priorities = (record.get("_display_boundary_priorities") or [{"result": {}}])[0]["result"]
    raw_safe = set((record.get("_safe_display_boundary_indexes") or [{"result": ()}])[0]["result"])
    plan_priorities, plan_safe, complete, plan = priorities, set(), set(), None
    if select:
        (_, plan_priorities, safe_arg, max_chars, max_seconds, complete_arg) = _plan_arguments(select[0])
        plan_safe, complete, plan = set(safe_arg), set(complete_arg), tuple(select[0]["result"])
    else:
        complete = set((record.get("_complete_clause_boundary_indexes") or [{"result": ()}])[0]["result"])
    units = sentence.learning_words or w._aligned_learning_units(sentence)
    asr_offsets = w._asr_boundary_offsets(sentence)
    cut_offsets = {end for _, _, _, end in cues[:-1]}
    rows = []
    for index, (offset, time) in enumerate(boundaries):
        gap = None
        if 0 < index < len(units):
            gap = max(0., units[index].time_range.start_seconds - units[index - 1].time_range.end_seconds)
        interior = 0 < index < len(boundaries) - 1
        rows.append({
            "index": index, "offset": offset, "time": round(time, 3),
            "aligned_gap_seconds": None if gap is None else round(gap, 3),
            "left": sentence.text[max(0, offset - 6):offset], "right": sentence.text[offset:offset + 6],
            "priority": round(priorities.get(index, 0.), 2) if interior else None,
            "plan_priority": round(plan_priorities.get(index, 0.), 2) if interior and select else None,
            "safe": index in raw_safe, "candidate_for_plan": index in plan_safe if select else None,
            "complete_clause": index in complete, "asr_boundary": offset in asr_offsets,
            "chosen_cut": offset in cut_offsets})
    report["boundaries"] = rows
    tokens = syntax.analyze_dependencies(sentence.text)
    report["tokens_extra_parse"] = [{"text": sentence.text[t.start:t.end], "relation": t.relation,
                         "pos": t.part_of_speech, "head": sentence.text[t.head_start:t.head_end]}
                        for t in tokens]
    return report


def _print(report, position, number, show_tokens):
    print(f"\n=== segment {position} sentence {number}  "
          f"{report['start_seconds']:.2f}-{report['end_seconds']:.2f}s  "
          f"(max {report['max_chars']} chars / {report['max_seconds']} s)  "
          f"revision {report.get('display_revision')}")
    print(report["text"])
    print("branch:", report["branch"])
    print("scope:", report["scope"])
    if report.get("boundaries"):
        print(f"{'idx':>3} {'off':>3} {'time':>8} {'gap':>6} {'prio':>6} {'plan':>6} safe cand cmpl asr cut  left|right")
        for r in report["boundaries"]:
            def f(v):
                return "" if v is None else f"{v:.1f}"
            flag = lambda v: " ? " if v is None else (" Y " if v else " - ")  # noqa: E731
            gap = "" if r["aligned_gap_seconds"] is None else f"{r['aligned_gap_seconds']:.2f}"
            print(f"{r['index']:>3} {r['offset']:>3} {r['time']:>8.2f} {gap:>6} {f(r['priority']):>6} "
                  f"{f(r['plan_priority']):>6} {flag(r['safe'])} {flag(r['candidate_for_plan'])} "
                  f"{flag(r['complete_clause'])} {flag(r['asr_boundary'])} "
                  f"{'CUT' if r['chosen_cut'] else '   '}  {r['left']}|{r['right']}")
    print("cues:")
    for cue in report["cues"]:
        print(f"   {cue['start']:.2f}-{cue['end']:.2f}  {cue['text']}")
    if show_tokens and report.get("tokens_extra_parse"):
        print("dependency tokens from an EXTRA parse by the probe (text relation pos -> head):")
        for t in report["tokens_extra_parse"]:
            print(f"   {t['text']}\t{t['relation']}\t{t['pos']}\t-> {t['head']}")


def _same_file(a: Path, b: Path) -> bool:
    try:
        if b.exists() and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    return a.resolve() == b.resolve()


def main(argv=None, *, builder=None, syntax=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--contains", action="append", default=[],
                        help="select sentences containing this text (repeatable)")
    parser.add_argument("--time", nargs=2, type=float, metavar=("START", "END"))
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--tokens", action="store_true",
                        help="print dependency tokens from one extra parse (not the builder's own)")
    parser.add_argument("--json", type=Path, help="also write the reports as JSON (never the input)")
    args = parser.parse_args(argv)
    if not args.contains and not args.time:
        parser.error("give --contains and/or --time to select sentences")
    if args.json and _same_file(args.artifact, args.json):
        parser.error("--json must not be the input artifact")
    if builder is None:
        from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
        builder = WordSubtitleBuilder()
    if syntax is None:
        from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
        syntax = builder.syntax_analyzer or GinzaDisplaySyntaxAnalyzer()
    if builder.analyzer is None:
        from dataclasses import replace
        from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
        builder = replace(builder, analyzer=SudachiMorphologicalAnalyzer())
    start, end = args.time if args.time else (None, None)
    chosen = _selected(_load_sentences(args.artifact), args.contains, start, end, args.limit)
    if not chosen:
        print("no sentence matched", file=sys.stderr)
        return 1
    reports = []
    for position, number, sentence in chosen:
        report = probe_sentence(sentence, builder, syntax)
        report.update(segment_position=position, sentence_number=number)
        reports.append(report)
        _print(report, position, number, args.tokens)
    if args.json:
        args.json.write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
