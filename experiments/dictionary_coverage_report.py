"""Descriptive coverage report v3: lookup states of two Chinese dictionary sources
for the learning words of one finished listening JSON (schema 1.8).

Counts lookup states only. Does not judge gloss correctness or usability, does not
choose senses, stores no gloss text, never uses the network, never changes inputs,
never overwrites outputs.

Definitions (also written into the report):
  entry        A: one Kaikki record (headword, ordinal). Same headword reached twice
               is one entry; different headwords cannot be merged (no cross-word id).
               B: positive sequence -> one entry per sequence (shared across terms);
               negative sequence -> one redirect record per row; no sequence -> one
               record per row. Records are NOT senses.
  redirect     B records with a negative sequence. They never count toward full coverage;
               a word whose only full hits are redirects gets status "redirect_only".
               A keeps Kaikki records classified as redirect-only or no-gloss in its
               full-record counts and reports their structure separately.
  full hit     lemma candidate that is not a proper substring of the surface text.
               (Conservative filter: a proper substring can be a legitimate lemma, so
               whole-word coverage may be understated.)
  suspected    candidate is a proper substring of the surface text (may be a
  partial hit  conjugation stem such as 食べた->食べ). Never counted as full coverage.
  status       decided on the de-duplicated entries of ALL full-hit candidates.
  reading      "surface-form reading": compared only among non-redirect entries reached
               through a candidate equal to the surface text. "Narrowed" means the entry
               count of that surface-form subset decreased; other full-hit candidates are
               not touched. Not applicable splits into: no input reading / no surface-form hit.
  A->B link    compared per written form (headword): A readings of that headword vs B
               non-redirect rows of the same headword; then summarized per word.
               "reading_intersect" means at least one identical written form shares
               a reading. Other forms in that query can still have conflicting readings.
  scope        Measures lookup and gloss structure. Before selecting a production source,
               sample Chinese senses for suitability in the learning-word display.
  denominators all learning-word occurrences; clickable positions
               (source_sentence_index, clickable_learning_word_index); unique query keys
               (text, reading_hiragana, tuple(lemma_candidates)).
Run: python3 -I experiments/dictionary_coverage_report.py --help
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import platform
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

PUBLISHED_JITENDEX_SHA256 = "9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678"
EXPECTED_INPUT_SHA256 = "926fdfe823cfbcd81853fc217a303a65e3d1e310c86aaeb01ed56a9459e11b03"
A_PRIORITY = ["gloss", "form_or_alt_only", "redirect_only", "no_gloss"]
STATUSES = ["full_unique", "full_multiple", "redirect_only", "partial_only_unique", "partial_only_multiple",
            "partial_redirect_only", "not_found", "no_candidate", "unavailable"]
LINK_PRIORITY = ["reading_intersect", "reading_conflict", "A_reading_missing_written_form_only",
                 "B_reading_missing_written_form_only", "B_redirect_only_same_written_form", "B_no_same_written_form"]


def cov(entries: dict) -> dict:
    return {k: e for k, e in entries.items() if e["kind"] != "redirect"}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hira(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in (text or ""))


# ------------------------------------------------------------------ input
def load_input(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    occurrences = []
    sentence_words = {}
    for seg in data.get("segments", []):
        for sentence in seg.get("sentences", []):
            idx = sentence.get("index")
            if idx in sentence_words:
                raise ValueError(f"duplicate sentence index {idx}")
            sentence_words[idx] = sentence.get("learning_words", [])
            for wi, word in enumerate(sentence_words[idx]):
                pos = word.get("part_of_speech") or []
                occurrences.append({
                    "sentence": idx, "word_index": wi, "text": word.get("text", ""),
                    "reading": hira(word.get("reading") or ""), "pos_major": pos[0] if pos else "",
                    "candidates": [c for c in (word.get("lemma_candidates") or []) if c]})
    clickable = set()
    for cue in data.get("subtitles", []):
        s = cue.get("source_sentence_index")
        for j in cue.get("clickable_learning_word_indexes", []):
            if s not in sentence_words or not (0 <= j < len(sentence_words[s])):
                raise ValueError(f"clickable index out of range: {(s, j)}")
            clickable.add((s, j))
    for o in occurrences:
        o["clickable"] = (o["sentence"], o["word_index"]) in clickable
        o["key"] = (o["text"], o["reading"], tuple(o["candidates"]))
    return occurrences, {"schema_version": data.get("schema_version"), "cues": len(data.get("subtitles", []))}


# ------------------------------------------------------------------ source A
def kaikki_class(entry: dict) -> str:
    senses = [s for s in (entry.get("senses") or []) if isinstance(s, dict)]
    real = [s for s in senses if any(isinstance(g, str) and g.strip() for g in (s.get("glosses") or []))]
    if not real:
        return "redirect_only" if (entry.get("pos") == "soft-redirect" or entry.get("redirects")) else "no_gloss"
    if all(s.get("form_of") or s.get("alt_of") for s in real):
        return "form_or_alt_only"
    return "gloss"


def kaikki_readings(entry: dict) -> set:
    out = set()
    for sound in entry.get("sounds") or []:
        other = sound.get("other") if isinstance(sound, dict) else None
        if isinstance(other, str) and other.strip():
            out.add(hira(other.strip()))
    for form in entry.get("forms") or []:
        if isinstance(form, dict) and form.get("form") == entry.get("word") and form.get("ruby"):
            try:
                out.add(hira("".join(pair[1] for pair in form["ruby"])))
            except (TypeError, IndexError):
                pass
    return out


def load_kaikki(path: Path, needed: set):
    index = defaultdict(list)
    stats = Counter()
    with gzip.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            if '"ja"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                stats["undecodable_lines"] += 1
                continue
            if not isinstance(entry, dict) or entry.get("lang_code") != "ja":
                continue
            stats["japanese_records_seen"] += 1
            word = entry.get("word")
            if word in needed:
                ordinal = len(index[word])
                index[word].append({"id": ("A", word, ordinal), "term": word, "readings": kaikki_readings(entry),
                                    "cls": kaikki_class(entry), "kind": "record"})
                stats["records_kept"] += 1
    return index, stats


# ------------------------------------------------------------------ source B
def _strings(node, out):
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for item in node:
            _strings(item, out)
    elif isinstance(node, dict):
        _strings(node.get("content"), out)


def _walk(node, state, values, keys):
    if isinstance(node, list):
        for item in node:
            _walk(item, state, values, keys)
    elif isinstance(node, dict):
        data = node.get("data")
        if isinstance(data, dict):
            keys.update(data.keys())
            marker = data.get("content")
            if isinstance(marker, str):
                values[marker] += 1
            if marker == "glossary":
                texts = []
                _strings(node.get("content"), texts)
                if any(t.strip() for t in texts):
                    state["gloss"] = True
        _walk(node.get("content"), state, values, keys)


def load_jitendex(path: Path, needed: set):
    index = defaultdict(list)
    stats = Counter()
    values, keys = Counter(), Counter()
    with zipfile.ZipFile(path) as archive:
        for name in sorted(n for n in archive.namelist() if n.rsplit("/", 1)[-1].startswith("term_bank_")):
            for row in json.loads(archive.read(name).decode("utf-8")):
                stats["rows_seen"] += 1
                if not isinstance(row, list) or len(row) < 7:
                    stats["malformed_rows"] += 1
                    continue
                term = row[0]
                if term not in needed:
                    continue
                seq = row[6] if isinstance(row[6], int) and not isinstance(row[6], bool) else None
                state = {"gloss": False}
                _walk(row[5], state, values, keys)
                ordinal = len(index[term])
                if seq is not None and seq > 0:
                    eid, kind = ("B", "seq", seq), "sequence"
                elif seq is not None and seq < 0:
                    eid, kind = ("B", "redirect", term, ordinal), "redirect"
                else:
                    eid, kind = ("B", "row", term, ordinal), "no_sequence_row"
                index[term].append({"id": eid, "term": term, "readings": {hira(row[1])} if row[1] else set(),
                                    "gloss": state["gloss"], "kind": kind, "sequence": seq})
                stats["rows_kept"] += 1
    return index, stats, values, keys


# ------------------------------------------------------------------ lookup (shared)
def merge_entries(records):
    """De-duplicate rows into entries by id; readings/gloss are unioned per entry."""
    entries = {}
    for r in records:
        e = entries.setdefault(r["id"], {"id": r["id"], "kind": r["kind"], "readings": set(), "terms": set(),
                                         "gloss": False, "cls": None})
        e["readings"] |= r["readings"]
        e["terms"].add(r["term"])
        e["gloss"] = e["gloss"] or r.get("gloss", False)
        if "cls" in r:
            e["cls"] = r["cls"] if e["cls"] is None else min(e["cls"], r["cls"], key=A_PRIORITY.index)
    return entries


def lookup(word, index):
    text, cands = word["text"], word["candidates"]
    if not cands:
        return {"status": "no_candidate"}
    seen, hits = set(), []
    for rank, cand in enumerate(cands, start=1):
        if cand in seen:
            continue
        seen.add(cand)
        if index.get(cand):
            partial = cand != text and cand in text
            hits.append({"rank": rank, "cand": cand, "partial": partial, "records": index[cand]})
    if not hits:
        return {"status": "not_found"}
    full_recs = [r for h in hits if not h["partial"] for r in h["records"]]
    part_recs = [r for h in hits if h["partial"] for r in h["records"]]
    full_all = merge_entries(full_recs)
    full = cov(full_all)
    full_redirect = {k: v for k, v in full_all.items() if k not in full}
    part_all = {k: v for k, v in merge_entries(part_recs).items() if k not in full_all}
    part = cov(part_all)
    allh = cov(merge_entries(full_recs + part_recs))
    first = cov(merge_entries(hits[0]["records"]))
    res = {"hits": [(h["rank"], h["cand"], "partial_suspect" if h["partial"] else "full") for h in hits],
           "full_n": len(full), "redirect_n": len(full_redirect), "partial_n": len(part),
           "first_hit_unique_all_candidates_multiple": len(first) == 1 and len(allh) > 1}
    if full:
        res["status"] = "full_unique" if len(full) == 1 else "full_multiple"
    elif full_redirect:
        res["status"] = "redirect_only"
    elif part:
        res["status"] = "partial_only_unique" if len(part) == 1 else "partial_only_multiple"
    else:
        res["status"] = "partial_redirect_only"
    res["full"] = full
    # surface-form reading: non-redirect entries reached through a candidate equal to the surface text
    own = cov(merge_entries([r for h in hits if h["cand"] == text for r in h["records"]]))
    if not word["reading"]:
        res["reading"], res["narrowed"] = "not_applicable_no_input_reading", False
    elif not own:
        res["reading"], res["narrowed"] = "not_applicable_no_surface_form_hit", False
    else:
        agree = {k for k, e in own.items() if word["reading"] in e["readings"]}
        if agree:
            res["reading"], res["narrowed"] = "agree", len(agree) < len(own)
        elif all(not e["readings"] for e in own.values()):
            res["reading"], res["narrowed"] = "source_missing", False
        else:
            res["reading"], res["narrowed"] = "conflict", False
    return res


def structure(res, letter):
    if "full" not in res or not res["full"]:
        return None
    es = list(res["full"].values())
    if letter == "A":
        classes = [e["cls"] for e in es]
        return next(c for c in A_PRIORITY if c in classes)
    return "glossary_structure" if any(e["gloss"] for e in es) else "no_glossary_structure"


def a_to_b(word, a_res, b_index):
    if not a_res.get("full"):
        return None
    per_head = {}
    for t in {t for e in a_res["full"].values() for t in e["terms"]}:
        a_read = set().union(*(e["readings"] for e in a_res["full"].values() if t in e["terms"]))
        rows = b_index.get(t, [])
        live = [r for r in rows if r["kind"] != "redirect"]
        b_read = set().union(*(r["readings"] for r in live)) if live else set()
        if not rows:
            per_head[t] = "B_no_same_written_form"
        elif not live:
            per_head[t] = "B_redirect_only_same_written_form"
        elif not a_read:
            per_head[t] = "A_reading_missing_written_form_only"
        elif not b_read:
            per_head[t] = "B_reading_missing_written_form_only"
        else:
            per_head[t] = "reading_intersect" if a_read & b_read else "reading_conflict"
    return min(per_head.values(), key=LINK_PRIORITY.index)


def summarize(items, a_on, b_on):
    out = {"n": len(items)}
    for letter, on in (("A", a_on), ("B", b_on)):
        if not on:
            continue
        key = letter
        statuses = Counter(i[key]["status"] for i in items)
        block = {"status": {s: statuses.get(s, 0) for s in STATUSES if statuses.get(s, 0)},
                 "status_sum_equals_n": (sum(v for k, v in statuses.items() if k in STATUSES) == len(items)
                                         and set(statuses) <= set(STATUSES)),
                 "structure_among_full_hits": dict(Counter(structure(i[key], letter) for i in items if structure(i[key], letter))),
                 "surface_form_reading_status": dict(Counter(i[key].get("reading", "n/a") for i in items if "status" in i[key] and i[key]["status"] not in ("no_candidate", "not_found"))),
                 "surface_form_reading_narrowed": sum(1 for i in items if i[key].get("narrowed")),
                 "first_hit_unique_all_candidates_multiple": sum(1 for i in items if i[key].get("first_hit_unique_all_candidates_multiple")),
                 "full_hit_by_pos_major": {}}
        by_pos = defaultdict(Counter)
        for i in items:
            by_pos[i["w"]["pos_major"]][i[key]["status"]] += 1
        block["full_hit_by_pos_major"] = {p: dict(c) for p, c in sorted(by_pos.items())}
        out[letter] = block
    if a_on and b_on:
        out["A_to_B_link"] = dict(Counter(i["link"] for i in items if i["link"]))
        out["A_to_B_link_sum_equals_A_full_hits"] = (
            sum(out["A_to_B_link"].values()) == sum(1 for i in items if i["A"].get("full"))
            and set(out["A_to_B_link"]) <= set(LINK_PRIORITY))
        both = Counter()
        for i in items:
            a_has = structure(i["A"], "A") == "gloss"
            b_has = structure(i["B"], "B") == "glossary_structure"
            both["both" if a_has and b_has else "only_A" if a_has else "only_B" if b_has else "neither"] += 1
        out["structure_hit_cross"] = dict(both)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listening-json", type=Path, required=True)
    ap.add_argument("--expected-input-sha256", default=EXPECTED_INPUT_SHA256)
    ap.add_argument("--kaikki", type=Path)
    ap.add_argument("--kaikki-sha256")
    ap.add_argument("--jitendex", type=Path)
    ap.add_argument("--jitendex-sha256", default=PUBLISHED_JITENDEX_SHA256)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--csv-output", type=Path)
    args = ap.parse_args(argv)
    if not args.kaikki and not args.jitendex:
        ap.error("give at least one of --kaikki / --jitendex")
    for out in (args.output, args.csv_output):
        if out is not None and out.exists():
            ap.error(f"output already exists: {out}")
    for p in (args.listening_json, args.kaikki, args.jitendex):
        if p is not None and not p.is_file():
            ap.error(f"not a file: {p}")

    t0 = time.time()
    identity = {"listening_json_sha256": sha256_of(args.listening_json), "script_sha256": sha256_of(Path(__file__))}
    bad = []
    if identity["listening_json_sha256"] != args.expected_input_sha256:
        bad.append("listening JSON SHA-256 differs from expected")
    if args.jitendex:
        identity["jitendex_sha256"] = sha256_of(args.jitendex)
        if identity["jitendex_sha256"] != args.jitendex_sha256:
            bad.append("Jitendex SHA-256 differs from expected")
    if args.kaikki:
        identity["kaikki_sha256_local_copy"] = sha256_of(args.kaikki)
        if args.kaikki_sha256 and identity["kaikki_sha256_local_copy"] != args.kaikki_sha256:
            bad.append("Kaikki local-copy SHA-256 differs from expected")
    if bad:
        for b in bad:
            print("IDENTITY PROBLEM:", b, file=sys.stderr)
        return 2

    try:
        occ, meta = load_input(args.listening_json)
        needed = {c for o in occ for c in o["candidates"]}
        a_idx = a_stats = b_idx = b_stats = values = keys = None
        if args.kaikki:
            a_idx, a_stats = load_kaikki(args.kaikki, needed)
        if args.jitendex:
            b_idx, b_stats, values, keys = load_jitendex(args.jitendex, needed)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"DATA ERROR: {error}", file=sys.stderr)
        return 3

    cache = {}
    items = []
    for o in occ:
        k = o["key"]
        if k not in cache:
            a = lookup(o, a_idx) if a_idx is not None else {"status": "unavailable"}
            b = lookup(o, b_idx) if b_idx is not None else {"status": "unavailable"}
            link = a_to_b(o, a, b_idx) if (a_idx is not None and b_idx is not None) else None
            cache[k] = (a, b, link)
        a, b, link = cache[k]
        items.append({"w": o, "A": a, "B": b, "link": link})

    a_on, b_on = a_idx is not None, b_idx is not None
    clickable_items = [i for i in items if i["w"]["clickable"]]
    unique_items = [next(i for i in items if i["w"]["key"] == k) for k in cache]
    report = {
        "note": "descriptive lookup counts; structure hit != usable Chinese sense; no gloss text stored",
        "definitions": __doc__.split("Definitions", 1)[1].split("Run:", 1)[0].strip(),
        "identity": identity, "input": meta,
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "scan": {"kaikki": dict(a_stats) if a_stats is not None else None,
                 "jitendex": dict(b_stats) if b_stats is not None else None},
        "denominators": {"all_occurrences": len(items), "clickable_positions": len(clickable_items),
                         "unique_query_keys": len(unique_items),
                         "unique_query_key_composition": "(text, reading_hiragana, tuple(lemma_candidates)); POS and position are not part of the key"},
        "tables": {"all_occurrences": summarize(items, a_on, b_on),
                   "clickable_positions": summarize(clickable_items, a_on, b_on),
                   "unique_query_keys": summarize(unique_items, a_on, b_on)},
    }
    if b_on:
        report["B_entry_kinds_in_matched_rows"] = dict(Counter(r["kind"] for rows in b_idx.values() for r in rows))
        report["B_observed_structure"] = {"data_content_values_top": values.most_common(25),
                                          "data_keys_top": keys.most_common(25),
                                          "note": "observed keys only; says nothing about per-sense provenance"}
    ok = all(t.get(l, {}).get("status_sum_equals_n", True) for t in report["tables"].values() for l in ("A", "B"))
    ok = ok and all(t.get("A_to_B_link_sum_equals_A_full_hits", True) for t in report["tables"].values())
    report["reconciles"] = bool(ok)
    report["elapsed_seconds"] = round(time.time() - t0, 1)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    if args.csv_output:
        args.csv_output.parent.mkdir(parents=True, exist_ok=True)
        with args.csv_output.open("x", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["sentence", "word_index", "clickable", "text", "reading", "pos_major", "candidates",
                        "hits(rank:cand:class)", "A_status", "A_full_entries", "A_redirect_entries", "A_partial_entries", "A_structure",
                        "A_surface_reading", "A_surface_narrowed", "B_status", "B_full_entries", "B_redirect_entries", "B_partial_entries", "B_structure",
                        "B_surface_reading", "B_surface_narrowed", "A_to_B_link"])
            for i in items:
                o, a, b = i["w"], i["A"], i["B"]
                hits = ";".join(f"{r}:{c}:{k}" for r, c, k in (a.get("hits") or b.get("hits") or []))
                w.writerow([o["sentence"], o["word_index"], int(o["clickable"]), o["text"], o["reading"], o["pos_major"],
                            "|".join(o["candidates"]), hits, a["status"], a.get("full_n"), a.get("redirect_n"), a.get("partial_n"),
                            structure(a, "A"), a.get("reading"), a.get("narrowed"), b["status"], b.get("full_n"), b.get("redirect_n"),
                            b.get("partial_n"), structure(b, "B"), b.get("reading"), b.get("narrowed"), i["link"]])
    print(f"Wrote {args.output}; reconciles={ok}")
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(main())
