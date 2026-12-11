"""Read-only: do Whisper word timestamps give a different, checkable view of a subtitle boundary?

For each fixed boundary pair the script transcribes the SAME three windows the local
WhisperX re-alignment used (cue union, +350 ms left, +350 ms right) with faster-whisper
word timestamps, maps the transcript onto the registered left/right text, and reports
what the words around the boundary say. It decides nothing:

* no suggested time, no pass/fail, no threshold, no change to any subtitle or artifact;
* a result that cannot be tied to the registered text is recorded as such, not forced;
* distances to listening-verified points are labelled "worth listening", never "passed".

Input: the cases file of the earlier replay (``results[]`` with ``id``, ``group``,
``audio``, ``left_text``, ``right_text``, ``saved_left_end``, ``saved_right_start`` and
``variants[].input.start/end`` giving the three windows) or a plain list of the same
objects.

That file carries no registered audio digest and no listening points, so a frozen run
also needs ``--registry``: a JSON file keyed by case id::

    {"cases": {"2025年07-62": {
        "audio_sha256": "…",
        "listening_points": [
          {"side": "left_end", "time": 298.300, "version_id": "…",
           "play_interval": [295.3, 298.3], "usable": true},
          {"side": "right_start", "time": 2339.246, "version_id": "…",
           "play_interval": [2339.246, 2340.6], "usable": false}]}}}

Only ``usable: true`` points are used for the signed distances ("worth listening", never a
pass); unusable versions (e.g. a start shifted 40 ms that was heard clipped) are listed
apart and never used. A case without a registry entry is reported as unconfirmed.

Statuses per window (exactly one):
  mapped                  boundary characters map onto two different words
  word_crosses_boundary   one word's TEXT covers the last left and the first right character:
                          no independent end/start exists, recorded as "cannot assign"
                          (different from a mapped word whose TIME interval crosses the old
                          boundary; that keeps its raw times, see ``*_spans_saved_boundary``)
  boundary_unmappable     the boundary anchor (last K characters of the left text followed by the
                          first K of the right text, K = --anchor-chars) is not found in the
                          transcript, or is found more than once (``reason`` says which)
  no_words                the transcript has no word timestamps
Each window is transcribed ``--repeat`` times (default 2) with the same settings; if the
word lists differ the case is flagged ``repeat_differs`` and the exit status is 1.

Exit status: 0 finished and wrote the report (not "a rule passed"); 1 repeat or replay
differences; 2 input or audio-identity problem; 3 dependency or runtime error.

    python3 experiments/compare_whisper_word_timestamps.py CASES.json --root . \
        --registry REGISTRY.json --model /path/to/cached/model-dir --output OUT.json

``--model`` must be an existing local model directory; the model is loaded with
``local_files_only=True`` and ``HF_HUB_OFFLINE=1``, so nothing is downloaded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from pathlib import Path

EXIT_OK, EXIT_DIFFERENCES, EXIT_INPUT, EXIT_ERROR = 0, 1, 2, 3
DEFAULT_ANCHOR_CHARS = 4
SAMPLE_RATE = 16000
WINDOW_NAMES = ("cue_union", "left_padding", "right_padding")
SETTINGS = {
    "language": "ja",
    "beam_size": 5,
    "temperature": 0.0,
    "condition_on_previous_text": False,
    "word_timestamps": True,
    "vad_filter": False,       # a VAD filter would move the very edges being compared
}


class CaseError(ValueError):
    """The case file, an audio file or its recorded identity is unusable."""


def finite_time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize(text: str) -> str:
    """Compact comparison form: NFKC, no whitespace, no punctuation or symbols."""
    kept = []
    for char in unicodedata.normalize("NFKC", text):
        if char.isspace() or unicodedata.category(char)[0] in {"P", "S"}:
            continue
        kept.append(char)
    return "".join(kept)


def load_cases(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data.get("results") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        raise CaseError("the case file must hold a non-empty list (or a 'results' list)")
    seen, cases = set(), []
    for row in rows:
        label = row.get("id")
        if not label or label in seen:
            raise CaseError(f"each case needs a unique id: {label!r}")
        seen.add(label)
        for key in ("audio", "left_text", "right_text", "saved_left_end", "saved_right_start"):
            if key not in row:
                raise CaseError(f"{label}: missing '{key}'")
        if not normalize(row["left_text"]) or not normalize(row["right_text"]):
            raise CaseError(f"{label}: left and right text must both be non-empty")
        windows = {}
        for variant in row.get("variants", []):
            if variant.get("name") in WINDOW_NAMES:
                windows[variant["name"]] = (variant["input"]["start"], variant["input"]["end"])
        for name, value in (row.get("windows") or {}).items():
            windows[name] = tuple(value)
        missing = [n for n in WINDOW_NAMES if n not in windows]
        if missing:
            raise CaseError(f"{label}: no window for {', '.join(missing)}")
        for name, (start, end) in windows.items():
            if not (finite_time(start) and finite_time(end) and start < end):
                raise CaseError(f"{label}: invalid window {name}: {start!r}-{end!r}")
        cases.append({**row, "_windows": {n: windows[n] for n in WINDOW_NAMES}})
    return cases


def map_boundary(transcript_words, left_text, right_text, anchor_chars=DEFAULT_ANCHOR_CHARS):
    """Tie the boundary of the registered text to the transcript words around it.

    The anchor is the last ``anchor_chars`` characters of the left text followed by the first
    ``anchor_chars`` of the right text (normalised, shortened for very short texts). The
    boundary is mapped only when the anchor occurs in the transcript exactly once; a missing
    or repeated anchor, or a rewrite next to the boundary, is ``boundary_unmappable``.
    Text further away from the boundary may differ freely.
    """
    if not transcript_words:
        return {"status": "no_words"}
    spans, transcript = [], ""
    for index, word in enumerate(transcript_words):
        text = normalize(word["word"])
        spans.append((len(transcript), len(transcript) + len(text), index))
        transcript += text
    left_anchor = normalize(left_text)[-anchor_chars:]
    right_anchor = normalize(right_text)[:anchor_chars]
    anchor = left_anchor + right_anchor
    base = {"transcript": transcript, "anchor": anchor, "anchor_left": left_anchor,
            "anchor_right": right_anchor}
    found, at = [], transcript.find(anchor)
    while at != -1:
        found.append(at)
        at = transcript.find(anchor, at + 1)
    if len(found) != 1:
        return {**base, "status": "boundary_unmappable",
                "reason": "anchor_not_found" if not found else "anchor_not_unique",
                "anchor_matches": len(found)}
    left_pos = found[0] + len(left_anchor) - 1
    right_pos = left_pos + 1

    def word_at(position):
        for start, end, index in spans:
            if start <= position < end:
                return index
        return None

    left_index, right_index = word_at(left_pos), word_at(right_pos)
    if left_index is None or right_index is None:
        return {**base, "status": "boundary_unmappable", "reason": "anchor_outside_words",
                "anchor_matches": 1}
    left_word, right_word = transcript_words[left_index], transcript_words[right_index]
    if left_index == right_index:
        return {**base, "status": "word_crosses_boundary", "word": left_word["word"],
                "word_start": left_word["start"], "word_end": left_word["end"]}
    return {**base, "status": "mapped",
            "left_word": left_word["word"], "left_word_start": left_word["start"],
            "left_word_end": left_word["end"], "left_word_probability": left_word.get("probability"),
            "right_word": right_word["word"], "right_word_start": right_word["start"],
            "right_word_end": right_word["end"], "right_word_probability": right_word.get("probability"),
            "signed_gap": round(right_word["start"] - left_word["end"], 3)}


def compare_with_saved(mapped, case):
    """Signed differences to the saved times and to listening-verified points (no verdict)."""
    if mapped.get("status") != "mapped":
        return {}
    out = {
        "left_end_minus_saved": round(mapped["left_word_end"] - case["saved_left_end"], 3),
        "right_start_minus_saved": round(mapped["right_word_start"] - case["saved_right_start"], 3),
    }
    usable = case.get("listening_usable") or {}
    for key, value in (("left_end", mapped["left_word_end"]), ("right_start", mapped["right_word_start"])):
        points = usable.get(key) or []
        if points:
            nearest = min(points, key=lambda point: abs(value - point["time"]))
            out[f"{key}_minus_nearest_usable"] = {
                "usable_point": nearest["time"], "version_id": nearest.get("version_id"),
                "difference": round(value - nearest["time"], 3),
                "note": "worth listening, not a pass"}
    # A word that maps to one side but whose interval runs across the OLD boundary is kept
    # with its raw times: it may be exactly the phenomenon under review.
    for side, opposite in (("left", "saved_right_start"), ("right", "saved_left_end")):
        start, end = mapped[f"{side}_word_start"], mapped[f"{side}_word_end"]
        edge = case[opposite]
        out[f"{side}_word_spans_saved_boundary"] = start < edge < end
        out[f"{side}_word_relative_to_{opposite}"] = (
            "before" if end <= edge else "after" if start >= edge else "spans"
        )
    return out


def load_registry(path: Path, cases: list[dict], *, require_all=False) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise CaseError("the registry must be an object with a 'cases' mapping")
    known = {case["id"] for case in cases}
    unknown = sorted(set(entries) - known)
    if unknown:
        raise CaseError(f"registry ids that are not cases: {', '.join(unknown)}")
    if require_all and (missing := sorted(known - set(entries))):
        raise CaseError(f"missing registry cases: {', '.join(missing)}")
    for label, entry in entries.items():
        digest = entry.get("audio_sha256")
        if (digest is not None or require_all) and (
            not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise CaseError(f"{label}: a registered audio SHA-256 is required")
        for point in entry.get("listening_points", []):
            if point.get("side") not in {"left_end", "right_start"}:
                raise CaseError(f"{label}: a listening point needs side left_end or right_start")
            if not finite_time(point.get("time")) or not isinstance(point.get("usable"), bool):
                raise CaseError(f"{label}: a listening point needs a numeric time and a boolean usable")
            if not point.get("version_id"):
                raise CaseError(f"{label}: a listening point needs a version_id")
            interval = point.get("play_interval")
            edge_index = 1 if point["side"] == "left_end" else 0
            if (not isinstance(interval, list) or len(interval) != 2
                    or not all(map(finite_time, interval)) or interval[0] >= interval[1]
                    or interval[edge_index] != point["time"]):
                raise CaseError(f"{label}: listening point must match its playback interval endpoint")
    return entries


def apply_registry(case, entry):
    """Attach the registered digest and the listening points to one case (no entry: unchanged)."""
    if entry is None:
        return {**case, "_registry": "no_entry", "listening_usable": {}, "_excluded_points": []}
    usable = {"left_end": [], "right_start": []}
    excluded = []
    for point in entry.get("listening_points", []):
        record = {"time": point["time"], "version_id": point["version_id"],
                  "play_interval": point.get("play_interval")}
        if point["usable"]:
            usable[point["side"]].append(record)
        else:
            excluded.append({**record, "side": point["side"]})
    merged = {**case, "_registry": "entry", "listening_usable": usable, "_excluded_points": excluded}
    if entry.get("audio_sha256"):
        if case.get("audio_sha256") and case["audio_sha256"] != entry["audio_sha256"]:
            raise CaseError(f"{case['id']}: conflicting registered audio digests")
        merged["audio_sha256"] = entry["audio_sha256"]
    return merged


def _repeat_difference(runs):
    """Which parts differ across repeats: the words, their times, or their probabilities."""
    first = runs[0]
    return {
        "text": any([w["word"] for w in run] != [w["word"] for w in first] for run in runs[1:]),
        "times": any([(w["start"], w["end"]) for w in run] != [(w["start"], w["end"]) for w in first]
                     for run in runs[1:]),
        "probability": any([w["probability"] for w in run] != [w["probability"] for w in first]
                           for run in runs[1:]),
    }


def _words_of(segments, window_start):
    words = []
    for segment in segments:
        for word in getattr(segment, "words", None) or []:
            words.append({"word": word.word, "start": round(window_start + float(word.start), 3),
                          "end": round(window_start + float(word.end), 3),
                          "probability": None if getattr(word, "probability", None) is None
                          else round(float(word.probability), 4)})
    return words


def run_window(case, name, audio, transcribe, repeat, anchor_chars=DEFAULT_ANCHOR_CHARS):
    start, end = case["_windows"][name]
    first, last = round(start * SAMPLE_RATE), round(end * SAMPLE_RATE)
    if not 0 <= first < last <= len(audio):
        raise CaseError(f"{case['id']}: window {name} exceeds decoded audio or is empty")
    clip = audio[first:last]
    runs = [_words_of(transcribe(clip), first / SAMPLE_RATE) for _ in range(repeat)]
    mappings = [map_boundary(run, case["left_text"], case["right_text"], anchor_chars) for run in runs]
    differs = any(run != runs[0] for run in runs[1:]) or any(m != mappings[0] for m in mappings[1:])
    result = {"name": name, "window": [start, end], "sample_range": [first, last],
              "words": runs[0], "repeat_differs": differs}
    if differs:
        # keep every run so the source of the difference (text, time or probability) can be read
        result["repeat_difference"] = _repeat_difference(runs)
        result["repeat_runs"] = runs
    mapped = mappings[0]
    result.update(mapped)
    result["against_saved"] = compare_with_saved(mapped, case)
    return result


def write_report(report, path: Path, protected=()):
    path = Path(path)
    for other in protected:
        if path.resolve() == Path(other).resolve():
            raise FileExistsError(f"refusing to replace an input: {path}")
    content = json.dumps(report, ensure_ascii=False, indent=1, allow_nan=False)
    with open(path, "x", encoding="utf-8") as handle:  # exclusive: never overwrites
        handle.write(content)


def _print(report):
    for case in report["cases"]:
        print(f"\n=== {case['id']} [{case['group']}] saved {case['saved_left_end']} | {case['saved_right_start']}"
              f"  audio={case['audio_identity']} registry={case['registry']}")
        for window in case["windows"]:
            line = f"  {window['name']:<13} {window['status']}"
            if window["status"] == "mapped":
                line += (f"  {window['left_word']}→{window['left_word_end']}  "
                         f"{window['right_word']}←{window['right_word_start']}  gap={window['signed_gap']}")
            elif window["status"] == "word_crosses_boundary":
                line += f"  {window['word']} {window['word_start']}-{window['word_end']}"
            if window["repeat_differs"]:
                line += "  REPEAT_DIFFERS"
            print(line)


def main(argv=None, *, transcribe_factory=None, load_audio=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("."), help="base of the audio paths")
    parser.add_argument("--registry", type=Path, help="registered audio digests and listening points")
    parser.add_argument("--allow-unregistered", action="store_true",
                        help="real run without --registry (every case then reports identity unconfirmed)")
    parser.add_argument("--model", type=Path, help="existing local model directory (no downloads)")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--anchor-chars", type=int, default=DEFAULT_ANCHOR_CHARS)
    args = parser.parse_args(argv)
    try:
        if args.repeat < 1 or args.anchor_chars < 1:
            raise CaseError("--repeat and --anchor-chars must be at least 1")
        real_run = transcribe_factory is None
        if real_run:
            if args.model is None or not args.model.is_dir():
                raise CaseError("a real run needs --model pointing at an existing local model directory")
            if args.registry is None and not args.allow_unregistered:
                raise CaseError("a real run needs --registry (or --allow-unregistered)")
        cases = load_cases(args.cases)
        if args.registry is not None:
            entries = load_registry(args.registry, cases, require_all=real_run and not args.allow_unregistered)
            cases = [apply_registry(case, entries.get(case["id"])) for case in cases]
        else:
            cases = [apply_registry(case, None) for case in cases]
        if args.output.exists():
            raise CaseError(f"output already exists: {args.output}")
        if args.output.resolve() == args.cases.resolve():
            raise CaseError("--output must not be the case file")
        audio_info = {}
        for case in cases:
            path = (args.root / case["audio"]).resolve()
            if not path.is_file():
                raise CaseError(f"{case['id']}: audio file not found: {path}")
            if path not in audio_info:
                audio_info[path] = sha256_of(path)
            expected = case.get("audio_sha256")
            if expected and expected != audio_info[path]:
                raise CaseError(f"{case['id']}: audio digest differs from the registered one (identity error)")
    except (ValueError, OSError, AttributeError, KeyError, TypeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_INPUT

    try:
        versions = {}
        if real_run:
            os.environ["HF_HUB_OFFLINE"] = "1"      # set before the library is imported
            import faster_whisper
            import ctranslate2
            versions = {"faster_whisper": faster_whisper.__version__,
                        "ctranslate2": ctranslate2.__version__}
            model = faster_whisper.WhisperModel(str(args.model), device=args.device,
                                                compute_type=args.compute_type,
                                                local_files_only=True)

            def transcribe_factory():
                def transcribe(clip):
                    segments, _ = model.transcribe(clip, **SETTINGS)
                    return list(segments)  # consume the generator inside the run
                return transcribe
            load_audio = load_audio or (lambda p: faster_whisper.decode_audio(str(p), sampling_rate=SAMPLE_RATE))
        transcribe = transcribe_factory()
        if load_audio is None:
            raise RuntimeError("no audio loader")
        loaded = {}
        report_cases = []
        for case in cases:
            path = (args.root / case["audio"]).resolve()
            if path not in loaded:
                loaded[path] = load_audio(path)
            windows = [run_window(case, name, loaded[path], transcribe, args.repeat, args.anchor_chars)
                       for name in WINDOW_NAMES]
            report_cases.append({
                "id": case["id"], "group": case.get("group"), "audio": case["audio"],
                "audio_sha256": audio_info[path],
                "audio_identity": "verified" if case.get("audio_sha256") else "unconfirmed",
                "registry": case["_registry"],
                "listening_points_used": case["listening_usable"],
                "listening_points_excluded": case["_excluded_points"],
                "saved_left_end": case["saved_left_end"], "saved_right_start": case["saved_right_start"],
                "windows": windows})
    except CaseError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_INPUT
    except Exception as error:  # missing dependency, model or decode failure: not a result
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_ERROR

    differs = any(w["repeat_differs"] for c in report_cases for w in c["windows"])
    model_files = None
    if args.model is not None and args.model.is_dir():
        model_files = {f.name: sha256_of(f) for f in sorted(args.model.iterdir()) if f.is_file()}
    report = {
        "tool": "compare_whisper_word_timestamps",
        "script_sha256": sha256_of(Path(__file__)),
        "cases_file": str(args.cases), "cases_sha256": sha256_of(args.cases),
        "registry_file": None if args.registry is None else str(args.registry),
        "registry_sha256": None if args.registry is None else sha256_of(args.registry),
        "model": None if args.model is None else str(args.model.resolve()),
        "model_files": model_files,
        "offline": {"local_files_only": True, "HF_HUB_OFFLINE": "1"} if real_run else "not applicable (injected transcriber)",
        "device": args.device, "compute_type": args.compute_type,
        "settings": SETTINGS, "repeat": args.repeat, "versions": versions,
        "frozen_rules": {
            "windows": "taken unchanged from the case file (cue_union, left_padding +350 ms, right_padding +350 ms)",
            "time_conversion": "clip = samples [round(start*16000), round(end*16000)); report relative word seconds plus the first sample's time, rounded to 3 decimals",
            "text_normalization": "NFKC, then drop whitespace and every Unicode P*/S* character",
            "mapping": f"anchor = last {args.anchor_chars} normalised characters of the left text + first {args.anchor_chars} of the right text; mapped only if the anchor occurs exactly once in the transcript, else boundary_unmappable (anchor_not_found / anchor_not_unique)",
            "repeat_check": "word text, times and probabilities (at the report's rounding: 3 decimals for times, 4 for probabilities) and the mapping must be identical across repeats; on a difference every run is kept and the differing part is named; identity shows reproducibility only"},
        "note": "descriptive only: no suggested time, no pass/fail, no subtitle changed",
        "cases": report_cases}
    try:
        write_report(report, args.output, protected=(args.cases,))
    except FileExistsError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_INPUT
    _print(report)
    return EXIT_DIFFERENCES if differs else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
