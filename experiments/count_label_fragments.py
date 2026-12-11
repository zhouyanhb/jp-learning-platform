"""Read-only count of numbering/label fragments in finished SRT files.

Counts, per file: (a) cues that are only a number, (b) cues that are only the
character 番, (c) cues whose text ends with a stray digit after a sentence,
(d) other single-character cues. It does not judge whether a match is an error:
every row is a candidate for human review. It reads the SRT files only, never
changes them, never touches the network, and never overwrites its output.
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

TIME = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")
TRAILING_DIGIT = re.compile(r"[぀-ヿ一-鿿？?。！!]\s*\d{1,2}$")
ONLY_NUMBER = re.compile(r"\d{1,2}")


def seconds(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def read_srt(path: Path):
    cues = []
    for block in path.read_text(encoding="utf-8-sig").strip().split("\n\n"):
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        match = TIME.match(lines[1])
        if not match or not lines[0].strip().isdigit():
            continue
        g = match.groups()
        cues.append({"cue": int(lines[0]), "start": seconds(*g[:4]), "end": seconds(*g[4:]),
                     "text": "".join(lines[2:]).strip()})
    return cues


def scan(path: Path):
    cues = read_srt(path)
    rows = []
    for i, cue in enumerate(cues):
        text = cue["text"]
        prev_gap = round(cue["start"] - cues[i - 1]["end"], 3) if i else None
        next_gap = round(cues[i + 1]["start"] - cue["end"], 3) if i + 1 < len(cues) else None
        kind = None
        if ONLY_NUMBER.fullmatch(text):
            kind = "only_number"
        elif text == "番":
            kind = "only_ban"
        elif TRAILING_DIGIT.search(text) and not text.startswith("問題"):
            kind = "trailing_digit"
        elif len(text) == 1:
            kind = "other_single_char"
        if kind:
            rows.append({"cue": cue["cue"], "kind": kind, "text": text,
                         "start": round(cue["start"], 3), "duration": round(cue["end"] - cue["start"], 3),
                         "gap_before": prev_gap, "gap_after": next_gap})
    counts = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {"file": str(path), "cues": len(cues), "counts": counts, "rows": rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("srt", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new JSON file; never overwritten")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("output already exists; choose a new path")
    for path in args.srt:
        if not path.is_file():
            parser.error(f"not a file: {path}")
    report = {"note": "candidates for human review only; no error judgement", "files": [scan(p) for p in args.srt]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    for item in report["files"]:
        print(item["file"], item["cues"], "cues", item["counts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
