"""Round 6: trace the 6 fixed manual-annotation samples through 01/02/04d.

Scope discipline (per acceptance criteria):
- NO generic cross-stage matching algorithm.
- NO same-position-across-stage matching. Positions differ per stage and are
  reported verbatim, never used as a join key.
- Evidence = full text order + char offsets + time + surrounding context.
- One-to-many / many-to-one / ambiguous are all allowed; nothing is forced
  into a 1:1 correspondence.
- No audio, no corpus-wide statistics, no new ASR/CTC run.
"""

import json
import unicodedata
from pathlib import Path

# Anchored to the repo root so the scripts work from any cwd.
ROOT = Path(__file__).resolve().parents[2]

RUN = str(ROOT / "output/jlpt-n2/.work/20261113_105032_585579")
MANIFEST = str(ROOT / "experiments/boundary-candidate-extraction-20251211-v2/"
                    "annotation_output_v3/samples_manifest.json")

# sample_id -> (recording, 04d left pos, 04d right pos, digit, human verdict)
FIXED = {
    26: ("2016年07月N2听力", 200, 201, "2", "duplicate"),
    27: ("2017年12月N2听力", 225, 226, "2", "duplicate"),
    28: ("2014年12月N2听力", 295, 296, "2", "keep"),
    30: ("2015年12月N2听力", 331, 332, "1", "duplicate"),
    31: ("2012年12月N2听力", 333, 334, "1", "keep"),
    38: ("2012年12月N2听力", 361, 362, "3", "keep"),
}

STAGES = (
    ("01", "01_whisper.json"),
    ("02", "02_align.json"),
    ("04d", "04d_transcript_omission_shadow.json"),
)

DIGITS = set("0123456789")


def load_segments(run, rec, fname):
    p = Path(run) / rec / fname
    d = json.load(open(p))
    return d, d["context"]["document"]["segments"]


def seg_time(s):
    tr = s.get("time_range") or {}
    return tr.get("start_seconds"), tr.get("end_seconds")


def norm(t):
    return unicodedata.normalize("NFKC", t or "")


def words_of(s):
    out = []
    for se in s.get("sentences") or []:
        for w in se.get("words") or []:
            tr = w.get("time_range") or {}
            out.append({
                "text": w.get("text"),
                "start": tr.get("start_seconds"),
                "end": tr.get("end_seconds"),
                "confidence": w.get("confidence"),
            })
    return out


def occurrences(segs, digit):
    """Every occurrence of `digit` as a whole-word token, in transcript order."""
    hits = []
    for s in segs:
        for i, w in enumerate(words_of(s)):
            if norm(w["text"]) == digit:
                hits.append((s, i, w))
    return hits


def analyse(sid, rec, lpos, rpos, digit, verdict):
    man = {r["sample_id"]: r for r in json.load(open(MANIFEST))}
    mrow = man[sid]

    rec_out = {
        "sample_id": f"sample_{sid:03d}",
        "stable_id": mrow["stable_id"],
        "recording": rec,
        "expected_digit": digit,
        "human_verdict_from_task": verdict,
        "manifest_position_pair": [lpos, rpos],
        "manifest_category": mrow["category"],
        "manifest_manual_annotation_status": mrow["manual_annotation_status"],
        "manifest_run_version": mrow["run_version"],
        "identity_check": {
            "recording_matches": mrow["recording"] == rec,
            "position_matches": [mrow["left_segment_position"],
                                 mrow["right_segment_position"]] == [lpos, rpos],
            "stable_id_embeds_positions":
                mrow["stable_id"].endswith(f"{lpos}_{rpos}"),
        },
        "artifacts": {},
        "stages": {},
        "ambiguity": None,
    }

    loaded = {}
    for tag, fname in STAGES:
        d, segs = load_segments(RUN, rec, fname)
        loaded[tag] = segs
        rec_out["artifacts"][tag] = str(Path(RUN) / rec / fname)

    # ---- per-stage: locate by TEXT ORDER within the 04d anchor, never by position ----
    for tag in ("01", "02", "04d"):
        segs = loaded[tag]
        hits = occurrences(segs, digit)

        # Candidate windows: every occurrence of the digit, with its neighbours.
        cands = []
        for n, (s, wi, w) in enumerate(hits):
            all_w = words_of(s)
            cands.append({
                "occurrence_index": n,
                "segment_position": s["position"],
                "segment_text": s["text"],
                "segment_start": seg_time(s)[0],
                "segment_end": seg_time(s)[1],
                "sentence_texts": [se["text"] for se in (s.get("sentences") or [])],
                "word_index_in_segment": wi,
                "word_text": w["text"],
                "word_start": w["start"],
                "word_end": w["end"],
                "asr_confidence": w["confidence"],
                "prev_word": all_w[wi - 1]["text"] if wi > 0 else None,
                "next_word": all_w[wi + 1]["text"] if wi + 1 < len(all_w) else None,
                "segment_words": [x["text"] for x in all_w],
            })

        rec_out["stages"][tag] = {
            "artifact": rec_out["artifacts"][tag],
            "n_segments": len(segs),
            "digit_occurrence_count": len(hits),
            "digit_occurrences": cands,
        }

    # ---- locate the 04d anchor segment (this is the ONLY stage where the
    #      manifest's positions are authoritative) ----
    anchor = [s for s in loaded["04d"] if s["position"] == lpos]
    if not anchor:
        rec_out["ambiguity"] = "04d anchor position not found"
        return rec_out
    anchor = anchor[0]
    a_start, a_end = seg_time(anchor)
    rec_out["anchor_04d"] = {
        "position": anchor["position"],
        "text": anchor["text"],
        "start": a_start,
        "end": a_end,
        "note": "position taken from manifest; used only to read this stage",
    }

    # ---- cross-stage linkage by TIME + TEXT, with explicit candidate sets ----
    # For each of 01/02, collect every digit occurrence whose window overlaps or
    # is immediately adjacent (<=1.0s) to the 04d anchor window.
    GAP = 1.0
    linkage = {}
    for tag in ("01", "02"):
        near = []
        for c in rec_out["stages"][tag]["digit_occurrences"]:
            ws, we = c["word_start"], c["word_end"]
            if ws is None or we is None:
                continue
            if we >= a_start - GAP and ws <= a_end + GAP:
                near.append(c)
        linkage[tag] = near

    rec_out["linkage"] = {
        "method": ("time-overlap/adjacency (<=1.0s) against the 04d anchor "
                   "window + identical digit text; NOT position equality"),
        "anchor_window": [a_start, a_end],
        "anchor_text": anchor["text"],
        "candidates_01": linkage["01"],
        "candidates_02": linkage["02"],
        "candidate_count_01": len(linkage["01"]),
        "candidate_count_02": len(linkage["02"]),
    }

    def cardinality(n):
        if n == 0:
            return "unmatched"
        if n == 1:
            return "one_to_one"
        return "ambiguous_multi_candidate"

    c1, c2 = cardinality(len(linkage["01"])), cardinality(len(linkage["02"]))
    # Digit repetition means several identical candidates are EXPECTED, not an error.
    repeated = (rec_out["stages"]["02"]["digit_occurrence_count"] > 1
                or rec_out["stages"]["01"]["digit_occurrence_count"] > 1)
    rec_out["ambiguity"] = {
        "stage_01_cardinality": c1,
        "stage_02_cardinality": c2,
        "digit_occurs_multiple_times": repeated,
        "resolvable_by_this_task": c1 == "one_to_one" and c2 == "one_to_one",
    }
    return rec_out


def gate():
    """Acceptance baseline: 2014年12月N2 (sample_028)."""
    d1, s1 = load_segments(RUN, "2014年12月N2听力", "01_whisper.json")
    d2, s2 = load_segments(RUN, "2014年12月N2听力", "02_align.json")
    p1 = [s for s in s1 if s["position"] == 285]
    p2 = [s for s in s2 if s["position"] == 295]
    ok = {}
    if not p1:
        ok["01_position_285_exists"] = False
        return ok, None, None
    a = p1[0]
    w1 = words_of(a)[0]
    ok["01_position_285_exists"] = True
    ok["01_text_is_2"] = a["text"] == "2"
    ok["01_time_is_1741.040_to_1741.440"] = (
        abs(a["time_range"]["start_seconds"] - 1741.04) < 1e-6
        and abs(a["time_range"]["end_seconds"] - 1741.44) < 1e-6)
    ok["01_confidence_is_0.988409"] = round(w1["confidence"], 6) == 0.988409
    b = p2[0] if p2 else None
    if b:
        w2 = words_of(b)[0]
        ok["02_position_295_exists"] = True
        ok["02_text_is_2"] = b["text"] == "2"
        ok["02_time_is_1741.040_to_1741.061"] = (
            abs(b["time_range"]["start_seconds"] - 1741.04) < 1e-6
            and abs(b["time_range"]["end_seconds"] - 1741.061) < 1e-6)
        ok["02_score_is_0.0"] = w2["confidence"] == 0.0
        ok["02_note"] = ("artifacts expose 'confidence', not 'score'; the "
                         "baseline's score=0.0 corresponds to confidence=0.0")
    return ok, a, b


if __name__ == "__main__":
    ok, a, b = gate()
    print("=== ACCEPTANCE GATE (2014年12月N2) ===")
    for k, v in ok.items():
        print(f"  {k}: {v}")
    passed = all(v for k, v in ok.items() if not k.endswith("_note"))
    print("GATE:", "PASS" if passed else "FAIL")
    if not passed:
        raise SystemExit("gate failed - stopping, no further samples traced")

    print("\n=== TRACING 6 FIXED SAMPLES ===")
    out = [analyse(sid, *FIXED[sid]) for sid in sorted(FIXED)]
    here = Path(__file__).resolve().parent
    with open(here / "fixed6_evidence.json", "w") as f:
        json.dump({"gate": ok, "samples": out}, f, ensure_ascii=False, indent=1)
    print("wrote fixed6_evidence.json")
    for r in out:
        lk = r["linkage"]
        print(f"  {r['sample_id']} {r['stable_id'][:34]:<36} "
              f"01cands={lk['candidate_count_01']} 02cands={lk['candidate_count_02']} "
              f"amb={r['ambiguity']['stage_02_cardinality']}")