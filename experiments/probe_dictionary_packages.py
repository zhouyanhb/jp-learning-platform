"""Read-only structure probe for the two Chinese dictionary packages.

Reports file size, SHA-256 and the structure found inside each package so the
coverage report can be written against real field names. It does not match any
learning word, does not judge glosses and does not touch the network.

Samples are truncated and limited in number; they quote CC BY-SA text, so keep
them out of anything redistributed without attribution.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

PUBLISHED_JITENDEX_SHA256 = "9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678"
JAPANESE_NAMES = {"ja", "日语", "日語", "Japanese"}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clip(value, limit=300):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "...(truncated)"


def probe_kaikki(path: Path, sample_count: int) -> dict:
    top_keys = Counter()
    languages = Counter()
    japanese_keys = Counter()
    japanese_pos = Counter()
    nested_keys = {name: Counter() for name in ("senses", "sounds", "forms", "redirects")}
    nested_types = {name: Counter() for name in nested_keys}
    words = Counter()
    samples = []
    total = japanese = bad_lines = with_senses = with_glosses = 0
    with gzip.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            if not isinstance(entry, dict):
                bad_lines += 1
                continue
            top_keys.update(entry.keys())
            code = entry.get("lang_code")
            name = entry.get("lang")
            languages[f"{code}|{name}"] += 1
            if code in JAPANESE_NAMES or name in JAPANESE_NAMES:
                japanese += 1
                japanese_keys.update(entry.keys())
                japanese_pos[str(entry.get("pos"))] += 1
                if isinstance(entry.get("word"), str):
                    words[entry["word"]] += 1
                for field in nested_keys:
                    value = entry.get(field)
                    if value is not None:
                        nested_types[field][type(value).__name__] += 1
                    if isinstance(value, list):
                        for item in value:
                            if isinstance(item, dict):
                                nested_keys[field].update(item.keys())
                            else:
                                nested_types[field]["item:" + type(item).__name__] += 1
                senses = entry.get("senses")
                if isinstance(senses, list) and senses:
                    with_senses += 1
                    if any(isinstance(s, dict) and s.get("glosses") for s in senses):
                        with_glosses += 1
                if len(samples) < sample_count:
                    samples.append(clip(entry, 600))
    return {
        "lines": total,
        "undecodable_lines": bad_lines,
        "top_level_keys": top_keys.most_common(40),
        "top_level_keys_all": dict(top_keys),
        "language_values_top": languages.most_common(15),
        "japanese_entries": japanese,
        "japanese_record_note": "Records can share a headword; this is not a unique lexeme count.",
        "japanese_distinct_headwords": len(words),
        "japanese_headwords_with_multiple_records": sum(n > 1 for n in words.values()),
        "japanese_nested_field_keys": {k: dict(v) for k, v in nested_keys.items()},
        "japanese_nested_field_types": {k: dict(v) for k, v in nested_types.items()},
        "japanese_entry_keys": japanese_keys.most_common(40),
        "japanese_entry_keys_all": dict(japanese_keys),
        "japanese_pos_top": japanese_pos.most_common(20),
        "japanese_with_senses": with_senses,
        "japanese_with_senses_glosses": with_glosses,
        "gloss_count_note": "Nonempty glosses fields only; language and content not validated.",
        "japanese_detection_note": "Observed lang_code/lang aliases only; unknown aliases remain in the language distribution, not silently counted as Japanese.",
        "language_values_all": dict(languages),
        "japanese_samples_truncated": samples,
    }


def walk_structured(node, tags: Counter, data_keys: Counter, strings: list, cap=40, *, object_keys=None):
    if isinstance(node, dict):
        if object_keys is not None:
            object_keys.update(node.keys())
        if "tag" in node:
            tags[str(node["tag"])] += 1
        data = node.get("data")
        if isinstance(data, dict):
            data_keys.update(data.keys())
        for value in node.values():
            walk_structured(value, tags, data_keys, strings, cap, object_keys=object_keys)
    elif isinstance(node, list):
        for value in node:
            walk_structured(value, tags, data_keys, strings, cap, object_keys=object_keys)
    elif isinstance(node, str) and len(strings) < cap:
        strings.append(node)


def probe_jitendex(path: Path, sample_count: int, expected_sha: str) -> dict:
    digest = sha256_of(path)
    result: dict = {"sha256": digest, "published_sha256": expected_sha,
                    "sha256_matches_published": digest == expected_sha}
    if digest != expected_sha:
        result["inspection_status"] = "not_inspected_sha256_mismatch"
        return result
    result["inspection_status"] = "inspected"
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate ZIP member names; structure is ambiguous")
        result["uncompressed_member_bytes"] = sum(info.file_size for info in infos)
        result["file_count"] = len(names)
        result["file_name_kinds"] = Counter(
            n.rsplit("/", 1)[-1].rsplit("_", 1)[0] for n in names).most_common(12)
        if "index.json" in names:
            index = json.loads(archive.read("index.json").decode("utf-8"))
            result["index_json"] = {k: index.get(k) for k in
                                    ("title", "revision", "format", "version", "author",
                                     "description", "sequenced", "attribution")}
        banks = sorted(n for n in names if n.rsplit("/", 1)[-1].startswith("term_bank_"))
        result["term_bank_files"] = len(banks)
        entries = field_counts = 0
        shapes = Counter()
        sequences = Counter()
        zero_sequences = 0
        tags: Counter = Counter()
        data_keys: Counter = Counter()
        object_keys: Counter = Counter()
        strings: list = []
        samples = []
        for name in banks:
            for row in json.loads(archive.read(name).decode("utf-8")):
                entries += 1
                shapes[len(row) if isinstance(row, list) else -1] += 1
                if isinstance(row, list) and len(row) >= 7:
                    sequence = row[6]
                    if isinstance(sequence, int) and not isinstance(sequence, bool) and sequence > 0:
                        sequences[sequence] += 1
                    else:
                        zero_sequences += 1
                    for item in row[5] if isinstance(row[5], list) else []:
                        walk_structured(item, tags, data_keys, strings, cap=40 if sample_count else 0, object_keys=object_keys)
                if len(samples) < sample_count:
                    samples.append(clip(row, 500))
        result.update({
            "entries": entries,
            "row_lengths": dict(shapes),
            "distinct_positive_sequences": len(sequences),
            "entries_without_positive_sequence": zero_sequences,
            "sequence_shared_by_multiple_entries": sum(1 for c in sequences.values() if c > 1),
            "structured_content_tags": dict(tags),
            "structured_content_data_keys_all": dict(data_keys),
            "structured_content_object_keys": dict(object_keys),
            "structured_content_observation_note": "Observed tag/data keys, not proof of per-sense provenance or its absence elsewhere.",
            "sequence_note": "Repeated sequence IDs can represent spelling/reading variants; positivity or uniqueness does not verify JMdict identity.",
            "structured_content_tags_top": tags.most_common(25),
            "structured_content_data_keys": data_keys.most_common(40),
            "first_text_strings_truncated": [s[:80] for s in strings[:15]],
            "samples_truncated": samples,
        })
    digest = sha256_of(path)
    result["sha256"] = digest
    result["published_sha256"] = expected_sha
    result["sha256_matches_published"] = digest == expected_sha
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kaikki", type=Path, help="raw-wiktextract-data.jsonl.gz")
    parser.add_argument("--jitendex", type=Path, help="jitendex-yomitan-zh-...zip")
    parser.add_argument("--jitendex-sha256", default=PUBLISHED_JITENDEX_SHA256)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True, help="new JSON file; never overwritten")
    args = parser.parse_args(argv)
    if args.samples < 0:
        parser.error("samples must be non-negative")
    if not args.kaikki and not args.jitendex:
        parser.error("give at least one of --kaikki / --jitendex")
    if args.output.exists():
        parser.error("output already exists; choose a new path")
    for given in (args.kaikki, args.jitendex):
        if given is not None and not given.is_file():
            parser.error(f"not a file: {given}")
    report: dict = {"note": "structure probe only; no matching, no gloss judgement, no network"}
    if args.kaikki:
        report["kaikki"] = {"path": str(args.kaikki), "size_bytes": args.kaikki.stat().st_size,
                            "sha256_local_copy": sha256_of(args.kaikki),
                            "sha256_note": "computed locally; not published by the source",
                            **probe_kaikki(args.kaikki, args.samples)}
    if args.jitendex:
        report["jitendex"] = {"path": str(args.jitendex), "size_bytes": args.jitendex.stat().st_size,
                              **probe_jitendex(args.jitendex, args.samples, args.jitendex_sha256)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as destination:
        json.dump(report, destination, ensure_ascii=False, indent=2)
        destination.write("\n")
    print(f"Wrote {args.output}")
    if args.jitendex and not report["jitendex"]["sha256_matches_published"]:
        print("WARNING: Jitendex SHA-256 does not match the published value", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
