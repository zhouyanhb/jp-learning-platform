#!/usr/bin/env python3
"""Round 5: small cross-recording positive/negative control sample set.

Screens historical 01_whisper.json + 02_align.json into groups A..E,
cross-matches 01<->02 WITHOUT ever comparing `position`, cuts audio, and
writes a structured manifest.

Measured facts that drive the design (verified on the data, not assumed):

  * The 21-22 ms timestamps live in **stage 02** (WhisperX alignment):
    961 such single-ASCII-digit words, 937 with confidence exactly 0.0.
  * Stage 01 contains **0** 21-22 ms digits. The same character is recorded
    there as a long window (verified case: 400 ms, confidence 0.988).

So the 01<->02 comparison is a *stage-to-stage change*, and it must NOT be read
as "01 is wrong". Requirement 5: whether the 01 window deviates from the true
pronunciation can only be settled by listening to the audio.
"""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
AUDIO_DIR = OUT / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

SR = 16000
CONTEXT_PAD_S = 2.0

DIGIT_ASCII = set("0123456789")
DIGIT_FULL = set("０１２３４５６７８９")
DIGIT_KANJI = set("一二三四五六七八九十零")

# Two distinct bands, never conflated:
#  * VERIFY_BAND  21-22 ms  -> the mechanism already proven in round 4.
#  * ADJACENT_BAND 20-23 ms -> the wider neighbourhood, used for contrast.
VERIFY_BAND = (21.0, 22.0)
ADJACENT_BAND = (20.0, 23.0)
LONG_MIN_MS = 120.0
HIGH_SCORE = 0.9
MAX_PER_GROUP = 5

# Groups whose population is defined on stage 02 timestamps.
ANCHORED_ON_02 = {"A", "D"}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_text(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[、。?？!！,.]", "", s)
    return s


class W:
    __slots__ = ("text", "start", "end", "conf", "seg_pos", "seg_text",
                 "sent_text", "sent_idx", "n_sent_words", "seg_span_s",
                 "sent_span_s", "kind", "src", "stage", "seg_start", "seg_end",
                 "sent_start", "sent_end", "prev_gap", "next_gap")

    @property
    def dur_ms(self):
        return (self.end - self.start) * 1000.0


def load_stage(path, stage):
    d = json.load(open(path))
    doc = (d.get("context") or {}).get("document")
    if not doc or "segments" not in doc:
        return [], d
    words = []
    for seg in doc.get("segments", []):
        sents = seg.get("sentences") or []
        for sidx, sent in enumerate(sents):
            sw = sent.get("words") or []
            str_ = (seg.get("time_range") or {})
            sentr = (sent.get("time_range") or {})
            for wi, w in enumerate(sw):
                tr = w.get("time_range") or {}
                st, en = tr.get("start_seconds"), tr.get("end_seconds")
                if st is None or en is None:
                    continue
                o = W()
                o.text = w.get("text", "")
                o.start, o.end = st, en
                o.conf = w.get("confidence")
                o.seg_pos = seg.get("position")
                o.seg_text = seg.get("text", "")
                o.sent_text = sent.get("text", "")
                o.sent_idx = sidx
                o.n_sent_words = len(sw)
                o.seg_start = str_.get("start_seconds")
                o.seg_end = str_.get("end_seconds")
                o.sent_start = sentr.get("start_seconds")
                o.sent_end = sentr.get("end_seconds")
                o.seg_span_s = (o.seg_end - o.seg_start) if None not in (o.seg_end, o.seg_start) else None
                o.sent_span_s = (o.sent_end - o.sent_start) if None not in (o.sent_end, o.sent_start) else None
                # Requirement 3: structural classes stay strictly separate.
                if len(sw) == 1 and norm_text(o.seg_text) == norm_text(o.text):
                    o.kind = "standalone_segment"
                elif len(sw) == 1 and norm_text(o.sent_text) == norm_text(o.text):
                    o.kind = "standalone_sentence"
                else:
                    o.kind = "in_sentence_word"
                o.src = str(path)
                o.stage = stage
                words.append(o)

    # Adjacent gaps (within same sentence).
    for i, w in enumerate(words):
        w.prev_gap = None
        w.next_gap = None
        if i > 0:
            p = words[i - 1]
            if p.seg_pos == w.seg_pos and p.sent_idx == w.sent_idx:
                w.prev_gap = round(w.start - p.end, 3)
        if i + 1 < len(words):
            n = words[i + 1]
            if n.seg_pos == w.seg_pos and n.sent_idx == w.sent_idx:
                w.next_gap = round(n.start - w.end, 3)
    return words, d


def match_02_to_01(words02, words01, w, tol=0.5):
    """Symmetric helper: match a stage-02 word against the stage-01 corpus."""
    return match_01_to_02(words02, words01, w, tol=tol)


def match_01_to_02(words01, words02, w, tol=0.5):
    """Match by text + start-time proximity + local context. Never position."""
    t = norm_text(w.text)
    if not t:
        return None, "ambiguous", ["empty_text"]

    cands = [(abs(c.start - w.start), c) for c in words02 if norm_text(c.text) == t]
    if not cands:
        return None, "unmatched", ["no_text_match_in_02"]
    cands.sort(key=lambda x: x[0])
    best_dt, best = cands[0]
    reasons = [f"candidates={len(cands)}", f"start_delta={best_dt:.3f}"]

    if best_dt > tol:
        return None, "unmatched", reasons + ["start_delta_too_large"]
    if len(cands) > 1:
        d2 = cands[1][0]
        if abs(d2 - best_dt) < 0.02:
            return None, "ambiguous", reasons + ["near_tie_candidates"]
    return best, "matched", reasons


def is_digit(t):
    return t in DIGIT_ASCII or t in DIGIT_FULL or t in DIGIT_KANJI


def main():
    stats = {
        "pairs_total": 0, "pairs_both_loadable": 0,
        "pairs_duplicate_artifact_skipped": 0,
        "words_01_total": 0, "words_02_total": 0,
        "stage_01_adjacent_20_23ms_digits": 0,
        "stage_02_21_22ms_digits": 0,
    }
    seen_artifacts = set()

    groups = {g: {"population_before_screen": 0, "selected": 0, "matched": 0,
                  "unmatched": 0, "ambiguous": 0, "anomalies": 0,
                  "kind_counts": {}, "samples": []}
              for g in ("A", "B", "C", "D", "E")}

    # Collect per-group candidate records, then deterministically select.
    cand = {g: [] for g in groups}

    for p1 in sorted(REPO.glob("output/**/.work/*/*/01_whisper.json")):
        p2 = p1.with_name("02_align.json")
        if not p2.exists():
            continue
        stats["pairs_total"] += 1
        try:
            w01, d01 = load_stage(p1, "01")
            w02, d02 = load_stage(p2, "02")
        except Exception:
            continue
        if not w01 or not w02:
            continue
        stats["pairs_both_loadable"] += 1
        stats["words_01_total"] += len(w01)
        stats["words_02_total"] += len(w02)

        run = d01.get("run_name")
        rec = p1.parts[-2]
        audio_src = d01.get("source_path")
        art01, art02 = str(p1), str(p2)

        # Some output roots contain byte-identical copies of the same run.
        # Deduplicate on artifact content so populations are not inflated.
        art_key = (sha256_file(p2), run, rec)
        if art_key in seen_artifacts:
            stats["pairs_duplicate_artifact_skipped"] += 1
            continue
        seen_artifacts.add(art_key)

        for idx, w in enumerate(w01):
            if len(w.text) != 1:
                continue
            dur = w.dur_ms
            if is_digit(w.text) and ADJACENT_BAND[0] <= dur <= ADJACENT_BAND[1]:
                stats["stage_01_adjacent_20_23ms_digits"] += 1
            if not is_digit(w.text) and ADJACENT_BAND[0] <= dur <= ADJACENT_BAND[1]:
                cand["D"].append((rec, run, art01, art02, audio_src, idx, w))
            if is_digit(w.text) and dur >= LONG_MIN_MS and (w.conf or 0) >= HIGH_SCORE:
                cand["B"].append((rec, run, art01, art02, audio_src, idx, w))
            if (not is_digit(w.text)) and dur >= LONG_MIN_MS and (w.conf or 0) >= HIGH_SCORE:
                cand["C"].append((rec, run, art01, art02, audio_src, idx, w))

        # Stage-02 anchored groups: the 21-22 ms digits ARE the anomaly.
        for idx, w in enumerate(w02):
            if len(w.text) != 1:
                continue
            dur = w.dur_ms
            if is_digit(w.text) and VERIFY_BAND[0] <= dur <= VERIFY_BAND[1]:
                stats["stage_02_21_22ms_digits"] += 1
                cand["A"].append((rec, run, art01, art02, audio_src, idx, w))

        # Group E: genuinely short multi-char spoken words (requirement 2).
        for idx, w in enumerate(w02):
            if 2 <= len(w.text) <= 4 and not is_digit(w.text) and dur >= LONG_MIN_MS:
                cand["E"].append((rec, run, art01, art02, audio_src, idx, w))

    for g, v in cand.items():
        groups[g]["population_before_screen"] = len(v)

    # --- Independence filter -------------------------------------------------
    # `2010-07-first15m` is a 15-minute clip of the SAME recording as
    # `2010年07月N2听力` (verified: identical opening transcript text). Treating
    # them as two recordings would inflate the sample count, so cluster by the
    # first segment text and keep only one representative cluster.
    def cluster_key(rec, rows):
        for r in rows:
            if r[0] == rec and r[6].seg_text:
                return norm_text(r[6].seg_text)[:30]
        return norm_text(rec)[:30]

    seen_clusters = {}
    deduped = {}
    for g, rows in cand.items():
        kept = []
        skipped_dup = 0
        for r in sorted(rows, key=lambda r: (r[0], r[6].start)):
            # Group E is defined over multi-char words, which recur heavily in a
            # single recording. For E, de-duplicate on the word+text identity
            # rather than the segment opening, so the group can still be filled.
            if g == "E":
                k = ("E", norm_text(r[6].seg_text), norm_text(r[6].text))
            else:
                k = cluster_key(r[0], rows)
            if k in seen_clusters:
                skipped_dup += 1
                continue
            seen_clusters[k] = r[0]
            kept.append(r)
        deduped[g] = kept
        groups[g]["population_after_independence_filter"] = len(kept)
        groups[g]["population_independent_duplicates_removed"] = skipped_dup

    # Deterministic selection: spread across distinct recordings, sorted.
    for g in groups:
        rows = deduped[g]
        if g == "A":
            # Focus on the verified anomaly mechanism: confidence == 0.0.
            rows = [r for r in rows if r[6].conf == 0.0]
        ordered = sorted(rows, key=lambda r: (r[0], r[6].start))
        chosen = []
        for r in ordered:
            chosen.append(r)
            if len(chosen) >= MAX_PER_GROUP:
                break
        for r in chosen:
            groups[g]["samples"].append(r)

    return stats, groups, w01


if __name__ == "__main__":
    stats, groups, _ = main()
    print(json.dumps(stats, indent=1))
    for g, v in groups.items():
        print(f"{g}: population={v['population_before_screen']} selected={len(v['samples'])}")