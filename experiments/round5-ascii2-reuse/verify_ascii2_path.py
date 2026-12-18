#!/usr/bin/env python3
"""Round 5 supplement: verify ASCII "2" (token 8) CTC path by REUSING existing
emission CSVs. No model forward pass, no new experiment scope.

The CSVs were produced by round4 from the verified case
2014年12月N2听力_nov13_663f6743_295_296.

Calls the REAL whisperx get_trellis / backtrack / merge_repeats.
"""

import csv
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

CSV_REAL = REPO / "emission_data_A_Real_speech_kanji_二.csv"
CSV_SILENT = REPO / "emission_data_B_Silent_window_kanji_二.csv"

TOKENS_BY_NAME = {
    "blank": 0,
    "2": 8,        # ASCII digit two  <- production path
    "に": 58,      # hiragana
    "二": 208,     # kanji            <- round4 traced path
    "２": 2332,    # fullwidth digit
}

# Round4 established ratio for window A and B.
RATIO_A = 0.020769
RATIO_B = 0.021053
ABS_A = (1740.500, 1741.040)
ABS_B = (1741.040, 1741.440)


def load_emission(csv_path):
    rows = list(csv.DictReader(open(csv_path)))
    emission = []
    for r in rows:
        emission.append({
            "frame_idx": int(r["frame_idx"]),
            "time_start": float(r["time_start"]),
            "time_end": float(r["time_end"]),
            "blank": float(r["blank"]),
            "2": float(r["2"]),
            "に": float(r["に"]),
            "二": float(r["二"]),
            "２": float(r["２"]),
            "top1_idx": int(r["top1_idx"]),
            "top1_prob": float(r["top1_prob"]),
        })
    return emission


def token_ids_for_emission(emission, target_names):
    """Build get_trellis token list. whisperx expects per-frame token id lists.
    We use the reduced alphabet actually present in the CSV, with the target
    characters placed so the trellis path can select them."""
    return target_names


def run_trellis(emission, target_names, target_id):
    """Run the REAL get_trellis/backtrack/merge_repeats over the reduced
    alphabet: blank + the target character.

    This mirrors how forced alignment of a single character behaves: the
    trellis has two columns (blank, target).
    """
    import torch
    from whisperx.alignment import get_trellis, backtrack, merge_repeats

    # get_trellis indexes emission by GLOBAL token id (trellis[t, :-1] +
    # emission[t, tokens]), so `tokens` must be the real token ids and the
    # emission must be full-width. Build a matrix whose columns are the
    # characters we captured, placing each at its true token id.
    cols = {TOKENS_BY_NAME["blank"]: "blank"}
    cols[TOKENS_BY_NAME[target_names]] = target_names
    width = max(cols) + 1

    matrix = []
    for e in emission:
        row = [-40.0] * width  # far-below-floor for uncaptured tokens
        for col_idx, name in cols.items():
            row[col_idx] = e[name]
        matrix.append(row)
    reduced = torch.tensor(matrix, dtype=torch.float32)

    alphabet = [TOKENS_BY_NAME["blank"], target_id]
    trellis = get_trellis(reduced, alphabet, blank_id=TOKENS_BY_NAME["blank"])
    path = backtrack(trellis, reduced, alphabet, blank_id=TOKENS_BY_NAME["blank"])
    segments = merge_repeats(path, alphabet)

    out = []
    for seg in segments:
        out.append({
            "start_frame": seg.start,
            "end_frame": seg.end,
            "text": seg.label,
            "score": seg.score,
        })
    return {
        "trellis_shape": [int(trellis.shape[0]), int(trellis.shape[1])],
        "num_segments": len(out),
        "segments": out,
    }, path, trellis


def main():
    results = {}

    for label, csv_path, ratio, abs_window in (
        ("A_real_speech", CSV_REAL, RATIO_A, ABS_A),
        ("B_silent_window", CSV_SILENT, RATIO_B, ABS_B),
    ):
        emission = load_emission(csv_path)
        entry = {
            "csv_file": csv_path.name,
            "csv_sha256": __import__("hashlib").sha256(csv_path.read_bytes()).hexdigest(),
            "num_frames": len(emission),
            "nominal_frame_interval_s": 0.02,
            "ratio_s_per_frame": ratio,
            "absolute_window_s": list(abs_window),
            "target_variants": {},
        }

        for target_name in ("2", "二", "２", "に"):
            res, path, trellis = run_trellis(emission, target_name, TOKENS_BY_NAME[target_name])
            frames = [e for e in emission]
            per_frame = [
                {
                    "frame_idx": e["frame_idx"],
                    "time_start": e["time_start"],
                    "time_end": e["time_end"],
                    "log_prob": e[target_name],
                    "probability": math.exp(e[target_name]) if e[target_name] > -700 else 0.0,
                    "top1_idx": e["top1_idx"],
                    "top1_log_prob": e["top1_prob"],
                }
                for e in frames
            ]
            best = max(per_frame, key=lambda x: x["log_prob"])
            for seg in res["segments"]:
                seg["duration_ms"] = (seg["end_frame"] - seg["start_frame"]) * ratio * 1000.0
                seg["absolute_start_s"] = abs_window[0] + seg["start_frame"] * ratio
                seg["absolute_end_s"] = abs_window[0] + seg["end_frame"] * ratio

            entry["target_variants"][target_name] = {
                "token_id": TOKENS_BY_NAME[target_name],
                "trellis_result": res,
                "argmax_frame": {
                    "frame_idx": best["frame_idx"],
                    "time_start": best["time_start"],
                    "time_end": best["time_end"],
                    "log_probability": best["log_prob"],
                    "probability": best["probability"],
                    "is_top1_overall": best["top1_idx"] == TOKENS_BY_NAME[target_name],
                },
                "frames": per_frame,
            }

        results[label] = entry

    out_path = Path(__file__).resolve().parent / "ascii2_path_reuse_result.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1))

    # Console summary
    print("=" * 78)
    print("ASCII '2' (token 8) CTC PATH — REUSED EMISSION DATA, NO FORWARD PASS")
    print("=" * 78)
    for label, entry in results.items():
        print(f"\n--- {label} ({entry['csv_file']}, {entry['num_frames']} frames) ---")
        for name, v in entry["target_variants"].items():
            a = v["argmax_frame"]
            segs = v["trellis_result"]["segments"]
            print(f"  target {name!r} token={v['token_id']}")
            print(f"    argmax frame={a['frame_idx']} logprob={a['log_probability']:.4f} "
                  f"prob={a['probability']:.6g} top1_overall={a['is_top1_overall']}")
            for s in segs:
                print(f"    seg frames=[{s['start_frame']},{s['end_frame']}) "
                      f"score={s['score']:.6g} dur={s['duration_ms']:.2f}ms "
                      f"abs=[{s['absolute_start_s']:.3f},{s['absolute_end_s']:.3f}]")
    print(f"\nwrote {out_path}")


if __name__ == "__main__":
    main()