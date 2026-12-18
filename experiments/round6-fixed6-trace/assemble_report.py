"""Round 6: assemble the required structured JSON for the 6 fixed samples.

Adds the per-sample fields the task demands that trace_fixed6.py computed but did
not assemble per-sample: segment/sentence/word text, adjacent context in BOTH
directions, digit occurrence counts with context, and the ambiguity verdict.

Evidence rules unchanged: no position-based cross-stage join, no forced 1:1.
"""

import json
from pathlib import Path

import trace_fixed6 as T

RUN = T.RUN
CTX = 3  # segments of adjacent context to show on each side


def seg_row(s):
    st, en = T.seg_time(s)
    return {
        "position": s["position"],
        "text": s["text"],
        "start": st,
        "end": en,
        "n_sentences": len(s.get("sentences") or []),
        "sentence_texts": [se["text"] for se in (s.get("sentences") or [])],
        "words": T.words_of(s),
    }


def window(segs, pos, ctx=CTX):
    idx = [i for i, s in enumerate(segs) if s["position"] == pos]
    if not idx:
        return None
    i = idx[0]
    return {
        "target": seg_row(segs[i]),
        "before": [seg_row(x) for x in segs[max(0, i - ctx):i]],
        "after": [seg_row(x) for x in segs[i + 1:i + 1 + ctx]],
    }


def char_offset(segs, pos, digit):
    """Character offset of the digit word inside the concatenated transcript."""
    order = [s["position"] for s in segs]
    if pos not in order:
        return None
    upto = order.index(pos)
    prefix = "".join(T.norm(s["text"]) for s in segs[:upto])
    return {"chars_before": len(prefix),
            "note": "offset in stage-local transcript order, not a join key"}


def digit_context(segs, digit):
    """All occurrences of the digit, with the segment text that houses them."""
    out = []
    for s, wi, w in T.occurrences(segs, digit):
        ws = T.words_of(s)
        out.append({
            "segment_position": s["position"],
            "segment_text": s["text"],
            "segment_start": T.seg_time(s)[0],
            "segment_end": T.seg_time(s)[1],
            "word_index": wi,
            "prev_word": ws[wi - 1]["text"] if wi > 0 else None,
            "next_word": ws[wi + 1]["text"] if wi + 1 < len(ws) else None,
            "confidence": w["confidence"],
        })
    return out


def main():
    gate, a, b = T.gate()
    assert all(v for k, v in gate.items() if not k.endswith("_note")), "gate failed"

    manifest = {r["sample_id"]: r for r in json.load(open(T.MANIFEST))}
    samples = []
    for sid in sorted(T.FIXED):
        rec, lpos, rpos, digit, verdict = T.FIXED[sid]
        m = manifest[sid]
        loaded = {tag: T.load_segments(RUN, rec, f)[1] for tag, f in T.STAGES}

        e = T.analyse(sid, rec, lpos, rpos, digit, verdict)

        # 02/04d are separate artifacts but share numbering; state the relation
        # rather than implying independence.
        s02 = [s for s in loaded["02"] if s["position"] == lpos]
        s04 = [s for s in loaded["04d"] if s["position"] == lpos]
        s01_same = [s for s in loaded["01"] if s["position"] == lpos]
        c01 = e["linkage"]["candidates_01"]
        s01 = [s for s in loaded["01"] if s["position"] == c01[0]["segment_position"]] if c01 else []

        samples.append({
            "sample_id": e["sample_id"],
            "stable_id": e["stable_id"],
            "recording": rec,
            "digit": digit,
            "human_verdict_task_statement_only": verdict,
            "manifest_manual_annotation_status": m["manual_annotation_status"],
            "manifest_position_pair": [lpos, rpos],
            "identity_check": e["identity_check"],

            "anchor_04d_position": lpos,
            "anchor_04d_window": [e["anchor_04d"]["start"], e["anchor_04d"]["end"]],

            "stage_artifacts": e["artifacts"],

            "stage_positions_found": {
                "01": [s["position"] for s in s01],
                "02": [s["position"] for s in s02],
                "04d": [s["position"] for s in s04],
                "01_at_04d_position": [s["position"] for s in s01_same] or "not_found",
                "note": ("01 uses its own numbering and differs from 02/04d "
                         "(02 re-segments), so 01 position is located by time, "
                         "never by equality with the 04d position. For "
                         "sample_028 the 04d position 295 does not exist in 01; "
                         "the matching 01 segment is 285."),
            },

            "context": {
                "01_at_own_position": window(loaded["01"], s01[0]["position"]) if s01 else None,
                "02_at_anchor_position": window(loaded["02"], lpos),
                "04d_at_anchor_position": window(loaded["04d"], lpos),
            },

            "char_offset_in_stage": {
                "01": char_offset(loaded["01"], s01[0]["position"], digit) if s01 else None,
                "02": char_offset(loaded["02"], lpos, digit),
                "04d": char_offset(loaded["04d"], lpos, digit),
            },

            "digit_occurrence_counts": {
                "01": e["stages"]["01"]["digit_occurrence_count"],
                "02": e["stages"]["02"]["digit_occurrence_count"],
                "04d": e["stages"]["04d"]["digit_occurrence_count"],
            },
            "digit_context": {
                tag: digit_context(loaded[tag], digit) for tag in ("01", "02", "04d")
            },

            "linkage": e["linkage"],
            "ambiguity": e["ambiguity"],

            "stage_02_equals_04d_window": _same_window(e, e["anchor_04d"], "02"),
            "stage_01_contains_04d_window": _contains(e, e["anchor_04d"], "01"),

            "repeat_partner_evidence": _repeat(e, lpos, digit),
        })

    out = {
        "round": 6,
        "scope": "fixed 6 manual-annotation samples only; no audio, no corpus stats",
        "run_directory": RUN,
        "manifest": T.MANIFEST,
        "acceptance_gate": gate,
        "method": {
            "join_key": "NOT position. Uses transcript text order, char offset, "
                        "time window, and neighbouring words.",
            "anchor_stage": "04d",
            "candidate_rule": "digit occurrences overlapping/within 1.0s of the "
                              "04d anchor window",
            "allowed_outcomes": ["one_to_one", "one_to_many", "many_to_one",
                                 "ambiguous", "unmatched"],
            "forced_one_to_one": False,
        },
        "known_artifact_facts": {
            "no_score_field": "artifacts expose 'confidence' only; the baseline's "
                              "'02 score=0.0' is confidence=0.0",
            "stage_02_resegments": "01 and 02 have different segment counts and "
                                   "numbering for the same audio",
            "stage_04d_is_downstream_of_02": "same position sequence and timings; "
                                             "differs only in text (2/454 segments "
                                             "for 2014年12月N2). Not an independent "
                                             "alignment; treating both as separate "
                                             "measurements double-counts.",
            "stage_04d_collapses_repeated_leads": "04d drops a duplicated lead-in "
                "present in 02, e.g. 2015年12月N2 pos130 02='問題2 問題2ではまず質問を"
                "聞いてください' -> 04d='問題2ではまず質問を聞いてください' (same pattern at "
                "pos367, 2017年12月N2 pos291, 2012年12月N2 pos199/375). This is the "
                "reason 02 and 04d character offsets differ (e.g. sample_026 "
                "5845 vs 5837) even though their timings are identical. Relevant to "
                "the 重复 samples: 04d is where the repeat is removed.",
        },
        "samples": samples,
    }
    p = Path(__file__).resolve().parent / "fixed6_report.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("wrote", p)
    for s in samples:
        print(f"  {s['sample_id']} 01@{s['stage_positions_found']['01']} "
              f"02@{s['stage_positions_found']['02']} digit01={s['digit_occurrence_counts']['01']} "
              f"02={s['digit_occurrence_counts']['02']} -> "
              f"01:{s['ambiguity']['stage_01_cardinality']} "
              f"02:{s['ambiguity']['stage_02_cardinality']}")


def _repeat(e, lpos, digit):
    """What the second occurrence in 01/02 looks like, if any.

    For the samples the task labels 重复 this is the concrete evidence a repeat
    exists; it is reported, not used to override the anchor.
    """
    out = {}
    for tag in ("01", "02"):
        cs = e["linkage"]["candidates_" + tag]
        out[tag] = []
        for i, c in enumerate(cs[1:], start=1):
            out[tag].append({
                "segment_position": c["segment_position"],
                "segment_text": c["segment_text"],
                "word_start": c["word_start"],
                "word_end": c["word_end"],
                "confidence": c["asr_confidence"],
                "next_word": c["next_word"],
                "role": "repeat_partner",
                "starts_exactly_where_anchor_ends":
                    abs(c["word_start"] - cs[0]["word_end"]) < 1e-9,
            })
        if not out[tag]:
            out[tag] = "none_within_1s"
    return out


def _same_window(e, anchor, tag):
    c = e["linkage"]["candidates_" + tag]
    if not c:
        return None
    return (abs(c[0]["word_start"] - anchor["start"]) < 1e-9
            and abs(c[0]["word_end"] - anchor["end"]) < 1e-9)


def _contains(e, anchor, tag):
    c = e["linkage"]["candidates_" + tag]
    if not c:
        return None
    return (c[0]["word_start"] <= anchor["start"] + 1e-9
            and c[0]["word_end"] >= anchor["end"] - 1e-9)


if __name__ == "__main__":
    main()