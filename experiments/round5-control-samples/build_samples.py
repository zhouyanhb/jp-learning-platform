#!/usr/bin/env python3
"""Round 5 driver: build the A/B/C/D/E control sample set.

Produces:
  audio/<sample_id>_context.wav   +-CONTEXT_PAD around the word (full 02 timing)
  audio/<sample_id>_stage01.wav   the 01-declared window only
  manifest.jsonl                  one row per sample, with SHA256 of every file

Every row states what is KNOWN vs what is NOT YET KNOWN. Nothing here asserts
that a human has listened to the audio.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

import screen_samples as S

OUT = Path(__file__).resolve().parent
AUDIO_DIR = OUT / "audio"
AUDIO_DIR.mkdir(exist_ok=True)

SR = 16000

GROUP_DESC = {
    "A": "stage-02 21-22ms single ASCII digit (round-4 anomaly mechanism)",
    "B": "digit, historically LONG + high score in stage 01 (positive control)",
    "C": "non-digit single char, historically LONG + high score in stage 01",
    "D": "non-digit single char with a very short stage-01 window",
    "E": "short MULTI-char word (contrasts the single-char collapse)",
}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_mp3(path, start, end):
    """Decode only [start,end] of an mp3 via ffmpeg -> float32 mono 16k."""
    import subprocess
    dur = max(0.05, end - start)
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(path),
        "-f", "f32le", "-ac", "1", "-ar", str(SR), "-",
    ]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode()[:300])
    return np.frombuffer(r.stdout, dtype=np.float32)


def resolve_source(p):
    """Historical artifacts point at paths that may no longer exist.

    Try the recorded path, then re-locate the same basename under the known
    input roots. Returns the resolved Path or None.
    """
    if not p:
        return None
    cand = Path(p)
    if cand.exists():
        return cand
    name = cand.name
    for root in ("input/source", "input/source1", "input/temp-audio",
                 "input/source-text1", "input"):
        rp = Path(root)
        if not rp.exists():
            continue
        # NOTE: cannot use glob with this basename -- it contains '⧸' and ']',
        # which glob treats as pattern syntax. Match by listing instead.
        for p in rp.rglob("*"):
            if p.is_file() and p.name == name:
                return p
    return None


def main():
    stats, groups, _ = S.main()

    rows = []
    for g, v in groups.items():
        for n, (rec, run, art01, art02, audio_src, idx, w) in enumerate(v["samples"], 1):
            sid = f"{g}{n:02d}_{rec}_{w.text}".replace("/", "_")
            resolved = resolve_source(audio_src)
            row = {
                "sample_id": sid,
                "group": g,
                "group_desc": GROUP_DESC[g],
                "recording": rec,
                "run": run,
                "stage02_word_index": idx,
                "stage02_text": w.text,
                "stage02_start": round(w.start, 3),
                "stage02_end": round(w.end, 3),
                "stage02_dur_ms": round(w.dur_ms, 2),
                "stage02_confidence": w.conf,
                "stage02_kind": w.kind,
                "stage02_seg_text": w.seg_text,
                "stage02_sent_text": w.sent_text,
                "stage02_seg_span_s": round(w.seg_span_s, 3) if w.seg_span_s else None,
                "stage02_sent_span_s": round(w.sent_span_s, 3) if w.sent_span_s else None,
                "prev_gap_s": w.prev_gap,
                "next_gap_s": w.next_gap,
                "artifact_01": art01,
                "artifact_02": art02,
                "source_audio": str(resolved) if resolved else audio_src,
                "source_audio_recorded": audio_src,
                "source_audio_resolved": str(resolved) if resolved else None,
            }

            # ---- cross-stage match (text + time + context; never position) ----
            # BUG FIX: the 02 corpus passed here must be the FULL stage-02 word
            # list, NOT [w]. Passing [w] made the matcher self-match and always
            # "succeed" with start_delta=0.000.
            try:
                w01, _ = S.load_stage(art01, "01")
                w02_full, _ = S.load_stage(art02, "02")
                # Anchor on the stage-01 word that carries this text/time,
                # then search the opposite stage.
                anchor01 = [x for x in w01
                            if x.text == w.text and abs(x.start - w.start) < 0.5]
                if anchor01:
                    m, status, reasons = S.match_01_to_02(
                        w02_full, w01, anchor01[0], tol=0.5)
                else:
                    m, status, reasons = None, "unmatched", ["no_stage01_anchor"]
            except Exception as e:
                m, status, reasons = None, "anomaly", [f"load_error:{e}"]

            row["cross_match_status"] = status
            row["cross_match_reasons"] = reasons
            if m is not None:
                row["stage01_text"] = m.text
                row["stage01_start"] = round(m.start, 3)
                row["stage01_end"] = round(m.end, 3)
                row["stage01_dur_ms"] = round(m.dur_ms, 2)
                row["stage01_confidence"] = m.conf
                row["stage01_kind"] = m.kind
                row["stage01_start_delta_s"] = round(abs(m.start - w.start), 3)
                row["stage_01_matches_stage_02_duration"] = (
                    abs(m.dur_ms - w.dur_ms) < 1.0
                )
            else:
                for k in ("stage01_text", "stage01_start", "stage01_end",
                          "stage01_dur_ms", "stage01_confidence", "stage01_kind",
                          "stage01_start_delta_s", "stage_01_matches_stage_02_duration"):
                    row[k] = None

            # ---- audio ----
            paths = []
            if resolved:
                try:
                    lo = max(0.0, w.start - S.CONTEXT_PAD_S)
                    hi = w.end + S.CONTEXT_PAD_S
                    ctx = decode_mp3(resolved, lo, hi)
                    p_ctx = AUDIO_DIR / f"{sid}_context.wav"
                    sf.write(p_ctx, ctx, SR)
                    row["context_audio"] = str(p_ctx)
                    row["context_window"] = [round(lo, 3), round(hi, 3)]
                    paths.append(p_ctx)

                    if row["stage01_start"] is not None:
                        s01 = decode_mp3(resolved, row["stage01_start"], row["stage01_end"])
                        p_01 = AUDIO_DIR / f"{sid}_stage01.wav"
                        sf.write(p_01, s01, SR)
                        row["stage01_audio"] = str(p_01)
                        paths.append(p_01)

                    # energy stats over the context window, for triage only
                    if len(ctx):
                        row["context_rms"] = round(float(np.sqrt(np.mean(ctx ** 2))), 6)
                    row["audio_status"] = "ok"
                except Exception as e:
                    row["audio_status"] = f"error:{e}"
            else:
                row["audio_status"] = "source_audio_missing"

            row["file_sha256"] = {p.name: sha256_file(p) for p in paths}
            # ---- explicit epistemic status ----
            row["known"] = [
                "stage-02 timestamps above are taken verbatim from the artifact",
                "cross-stage match used text+time+context, NOT position",
            ]
            row["not_yet_known"] = [
                "whether stage-01 window deviates from the true pronunciation",
                "whether this sample is a TRUE positive or negative",
            ]
            row["requires_human_listening"] = True
            rows.append(row)

    with open(OUT / "manifest.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with open(OUT / "screening_summary.json", "w") as f:
        json.dump({"stats": stats,
                   "groups": {g: {"population_before_screen": v["population_before_screen"],
                                  "population_after_independence_filter":
                                      v["population_after_independence_filter"],
                                  "population_independent_duplicates_removed":
                                      v["population_independent_duplicates_removed"],
                                  "selected_count": len(v["samples"]),
                                  "desc": GROUP_DESC[g]}
                              for g, v in groups.items()}},
                  f, ensure_ascii=False, indent=1)

    # funnel
    print(f"{'grp':<4}{'pop':>9}{'after_indep':>12}{'sel':>5}{'matched':>9}{'unmatched':>10}{'ambig':>7}")
    for g, v in groups.items():
        sel = v["samples"]
        mm = sum(1 for r in rows if r["group"] == g and r["cross_match_status"] == "matched")
        un = sum(1 for r in rows if r["group"] == g and r["cross_match_status"] == "unmatched")
        am = sum(1 for r in rows if r["group"] == g and r["cross_match_status"] == "ambiguous")
        print(f"{g:<4}{v['population_before_screen']:>9}"
              f"{v['population_after_independence_filter']:>12}{len(sel):>5}"
              f"{mm:>9}{un:>10}{am:>7}")
    print("wrote manifest.jsonl with", len(rows), "rows")


if __name__ == "__main__":
    main()