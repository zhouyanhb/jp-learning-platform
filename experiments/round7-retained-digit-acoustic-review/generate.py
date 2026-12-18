"""Round 7: retained-digit acoustic review for sample_031 and sample_038.

Scope: 2 samples x 4 WAVs = 8 WAVs. No dedup, no noise reduction, no silence
trimming, no normalisation, no speed change. Source audio is decoded exactly
once and that single continuous decode is the sole source for both the WAV
cuts and the frame-wise RMS, so the two cannot drift apart.

No CTC, no ASR, no production rules, no thresholds beyond the stated analysis
window (20 ms) / step (10 ms), which is an experimental parameter only.
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round7-retained-digit-acoustic-review"

SOURCE = ROOT / "input/source/2012年12月N2听力.mp3"
RUN = ROOT / "output/jlpt-n2/.work/20261113_105032_585579"

SAMPLE_RATE = 16000
WIN = 0.020   # 20 ms, experimental
STEP = 0.010  # 10 ms, experimental

# stable digit samples only. 028 is explicitly excluded.
SAMPLES = [
    {
        "sample_id": "sample_031",
        "recording": "2012年12月N2听力",
        "digit": "1",
        "position_01": 333,
        "verdict": "keep",
    },
    {
        "sample_id": "sample_038",
        "recording": "2012年12月N2听力",
        "digit": "3",
        "position_01": 361,
        "verdict": "keep",
    },
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_once():
    """Decode the whole file once: 16 kHz mono float32.

    Downmixing stereo->mono is a plain channel average (pan=1c), the standard
    ffmpeg operation. It is not a level or dynamics change.
    """
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(SOURCE),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE),
        "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    pcm = np.frombuffer(raw, dtype=np.float32)
    return pcm


def slice_samples(pcm, t0, t1):
    """Absolute sample range for [t0,t1) in the continuous decode."""
    i0 = int(round(t0 * SAMPLE_RATE))
    i1 = int(round(t1 * SAMPLE_RATE))
    i0 = max(0, i0)
    i1 = min(len(pcm), i1)
    return i0, i1


def write_wav(path, pcm, i0, i1):
    seg = pcm[i0:i1]
    sf.write(path, seg, SAMPLE_RATE, subtype="PCM_16")
    return {
        "path": str(path.relative_to(ROOT)),
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
        "samples": int(len(seg)),
        "duration_seconds": len(seg) / SAMPLE_RATE,
        "source_sample_start": int(i0),
        "source_sample_end": int(i1),  # exclusive
        "source_time_start": i0 / SAMPLE_RATE,
        "source_time_end": i1 / SAMPLE_RATE,
    }


def rms_frames(pcm, t_start, t_end):
    """Frame-wise RMS over one continuous stretch.

    Absolute frame times are computed from the frame index in the full decode,
    not from a per-clip restart, so frame times stay comparable across clips.
    """
    i0 = int(round(t_start * SAMPLE_RATE))
    i1 = int(round(t_end * SAMPLE_RATE))
    win_n = int(round(WIN * SAMPLE_RATE))   # 320 samples
    step_n = int(round(STEP * SAMPLE_RATE))  # 160 samples
    if i1 - i0 < win_n:
        return []
    rows = []
    n = i0
    while n + win_n <= i1:
        frame = pcm[n:n + win_n]
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))
        dbfs = 20.0 * np.log10(rms) if rms > 0 else float("-inf")
        rows.append({
            "frame_index": len(rows),
            "abs_start_seconds": n / SAMPLE_RATE,
            "abs_end_seconds": (n + win_n) / SAMPLE_RATE,
            "source_sample_start": n,
            "source_sample_end": n + win_n,
            "rms": rms,
            "rms_dbfs": dbfs,
        })
        n += step_n
    return rows


def analyse_sample(spec, pcm):
    segs = json.load(
        open(RUN / spec["recording"] / "01_whisper.json")
    )["context"]["document"]["segments"]
    s = [x for x in segs if x["position"] == spec["position_01"]][0]
    t0 = s["time_range"]["start_seconds"]
    t1 = s["time_range"]["end_seconds"]
    assert s["text"] == spec["digit"], (spec["sample_id"], s["text"])

    d = OUT / spec["sample_id"]
    d.mkdir(parents=True, exist_ok=True)

    cuts = {
        # context: 01 window +/- 2 s
        "context": (t0 - 2.0, t1 + 2.0),
        # original: the 01 window itself
        "original": (t0, t1),
        # before: 1 s immediately preceding 01 start
        "before": (t0 - 1.0, t0),
        # after: 1 s immediately following 01 end
        "after": (t1, t1 + 1.0),
    }

    wavs = {}
    for name, (a, b) in cuts.items():
        i0, i1 = slice_samples(pcm, a, b)
        wavs[name] = write_wav(d / f"{name}.wav", pcm, i0, i1)
        wavs[name]["requested_start"] = a
        wavs[name]["requested_end"] = b

    # RMS over one continuous stretch spanning before+original+after
    rows = rms_frames(pcm, t0 - 1.0, t1 + 1.0)
    for r in rows:
        # A frame is attributed to a region only when it lies wholly inside it;
        # straddling frames are kept (energy is never discarded) and labelled
        # separately. Overlap is counted, not hidden.
        fully_before = r["abs_end_seconds"] <= t0 + 1e-9
        fully_after = r["abs_start_seconds"] >= t1 - 1e-9
        fully_inside = r["abs_start_seconds"] >= t0 - 1e-9 and r["abs_end_seconds"] <= t1 + 1e-9
        if fully_before:
            r["region"] = "before"
        elif fully_after:
            r["region"] = "after"
        elif fully_inside:
            r["region"] = "original"
        else:
            r["region"] = "straddles_boundary"

    with open(d / "rms_frames.csv", "w") as f:
        f.write("sample_id,digit,region,frame_index,abs_start_seconds,"
                "abs_end_seconds,source_sample_start,source_sample_end,rms,rms_dbfs\n")
        for r in rows:
            f.write(f"{spec['sample_id']},{spec['digit']},{r['region']},"
                    f"{r['frame_index']},{r['abs_start_seconds']:.6f},"
                    f"{r['abs_end_seconds']:.6f},{r['source_sample_start']},"
                    f"{r['source_sample_end']},{r['rms']:.9f},"
                    f"{r['rms_dbfs']:.4f}\n")

    # energy distribution inside vs outside the 01 window
    def agg(pred):
        sel = [r for r in rows if pred(r)]
        if not sel:
            return None
        v = [r["rms"] for r in sel]
        return {
            "frames": len(sel),
            "mean_rms": float(np.mean(v)),
            "max_rms": float(np.max(v)),
            "min_rms": float(np.min(v)),
            "max_dbfs": float(np.max([r["rms_dbfs"] for r in sel
                                      if np.isfinite(r["rms_dbfs"])] or [-np.inf])),
        }

    inside = agg(lambda r: t0 <= r["abs_start_seconds"]
                 and r["abs_end_seconds"] <= t1)
    outside = agg(lambda r: r["abs_end_seconds"] <= t0 or r["abs_start_seconds"] >= t1)
    before_only = agg(lambda r: r["abs_end_seconds"] <= t0)
    after_only = agg(lambda r: r["abs_start_seconds"] >= t1)

    return {
        **spec,
        "artifact_01": str((RUN / spec["recording"] / "01_whisper.json").relative_to(ROOT)),
        "position_01": spec["position_01"],
        "window_01": {"start": t0, "end": t1, "duration": t1 - t0},
        "wavs": wavs,
        "rms_frames": len(rows),
        "rms_region_counts": {
            "before": len([r for r in rows if r["region"] == "before"]),
            "original": len([r for r in rows if r["region"] == "original"]),
            "after": len([r for r in rows if r["region"] == "after"]),
            "straddles_boundary": len([r for r in rows
                                       if r["region"] == "straddles_boundary"]),
        },
        "energy_note": ("inside/outside aggregates classify by frame overlap, "
                        "not by the region label, so straddling frames are "
                        "counted in both where they apply; the region label is "
                        "a disjoint partition for reading the CSV."),
        "energy_inside_01_window": inside,
        "energy_outside_01_window": outside,
        "energy_before_only": before_only,
        "energy_after_only": after_only,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = {
        "path": str(SOURCE.relative_to(ROOT)),
        "sha256": sha256(SOURCE),
        "bytes": SOURCE.stat().st_size,
        "decode_sample_rate": SAMPLE_RATE,
        "decode_channels": 1,
        "decode_subtype": "float32 (then PCM_16 on write)",
        "decode_command": "ffmpeg -i <src> -f f32le -ac 1 -ar 16000 pipe:1",
    }
    pcm = decode_once()
    src["decoded_samples"] = int(len(pcm))
    src["decoded_duration_seconds"] = len(pcm) / SAMPLE_RATE

    results = [analyse_sample(s, pcm) for s in SAMPLES]

    manifest = {
        "round": 7,
        "purpose": "acoustic review of two human-confirmed retained digits",
        "samples_in_scope": [s["sample_id"] for s in SAMPLES],
        "explicitly_excluded": ["sample_028 (retained but not re-studied)",
                                "all duplicate-labelled samples"],
        "source_audio": src,
        "decode_policy": {
            "single_continuous_decode": True,
            "note": "one ffmpeg decode feeds both the WAV cuts and the RMS, "
                    "so cut and analysis cannot diverge",
        },
        "wav_policy": {
            "sample_rate": SAMPLE_RATE,
            "channels": 1,
            "subtype": "PCM_16",
            "no_denoise": True,
            "no_silence_trim": True,
            "no_normalisation": True,
            "no_speed_change": True,
        },
        "rms_parameters": {
            "window_ms": 20,
            "step_ms": 10,
            "window_samples": int(round(WIN * SAMPLE_RATE)),
            "step_samples": int(round(STEP * SAMPLE_RATE)),
            "status": "experimental parameter, not a production threshold",
            "interpretation_limit": "RMS is acoustic energy only. It cannot "
                "establish that a stretch is the target digit, nor that the 01 "
                "window is correct or incorrect.",
        },
        "samples": results,
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1))

    n_wav = sum(len(r["wavs"]) for r in results)
    print(f"decoded {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.3f}s) from "
          f"{SOURCE.name}")
    print(f"wrote {n_wav} WAVs + {len(results)} rms_frames.csv")
    for r in results:
        print(f"  {r['sample_id']} digit={r['digit']} 01={r['window_01']['start']}"
              f"~{r['window_01']['end']} frames={r['rms_frames']} "
              f"in={r['energy_inside_01_window']['frames']} "
              f"out={r['energy_outside_01_window']['frames']}")


if __name__ == "__main__":
    main()