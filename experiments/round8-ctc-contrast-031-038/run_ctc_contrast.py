"""Round 8: small-scale CTC contrast experiment on two retained digits.

9 alignment runs, fixed in advance:
  A (sample_031, window A1 2217.660-2218.060) x {1, 一, １}
  A (sample_031, window A2 2217.660-2219.060) x {1, 一, １}
  B (sample_038, window B1 2330.950-2331.210) x {3, 三, ３}

Two complementary measurements per run:

1. Real WhisperX align() with return_char_alignments=True -> the Word and
   Character alignment exactly as the library produces it.

2. Direct CTC internals on the same emission: backtrack(trellis, emission,
   tokens=[target_id], blank_id=0). tokens holds ONLY the target character;
   blank_id is passed separately and is never inserted into tokens. This is the
   point Round 5 got wrong.

Every run in a window reuses one loaded model and one decoded waveform, so the
only thing that varies is the text.

Constraints honoured: no ASR re-run, no full scan, no new samples, no 028,
no production code or threshold changes, no dependencies installed.
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round8-ctc-contrast-031-038"

SOURCE = ROOT / "input/source/2012年12月N2听力.mp3"
SAMPLE_RATE = 16000

WINDOWS = {
    "A1": (2217.660, 2218.060),
    "A2": (2217.660, 2219.060),
    "B1": (2330.950, 2331.210),
}

EXPERIMENTS = [
    {"id": "A1_1", "sample": "sample_031", "window": "A1", "text": "1"},
    {"id": "A1_kanji1", "sample": "sample_031", "window": "A1", "text": "一"},
    {"id": "A1_full1", "sample": "sample_031", "window": "A1", "text": "１"},
    {"id": "A2_1", "sample": "sample_031", "window": "A2", "text": "1"},
    {"id": "A2_kanji1", "sample": "sample_031", "window": "A2", "text": "一"},
    {"id": "A2_full1", "sample": "sample_031", "window": "A2", "text": "１"},
    {"id": "B1_3", "sample": "sample_038", "window": "B1", "text": "3"},
    {"id": "B1_kanji3", "sample": "sample_038", "window": "B1", "text": "三"},
    {"id": "B1_full3", "sample": "sample_038", "window": "B1", "text": "３"},
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform():
    """Decode the source once with the same ffmpeg path used in round 7."""
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(SOURCE),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def main():
    import whisperx
    from whisperx.alignment import get_trellis, backtrack, merge_repeats

    OUT.mkdir(parents=True, exist_ok=True)

    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]

    pcm = load_waveform()

    runs = []
    for exp in EXPERIMENTS:
        t1, t2 = WINDOWS[exp["window"]]
        f1 = int(t1 * SAMPLE_RATE)
        f2 = int(t2 * SAMPLE_RATE)
        segment_audio = pcm[f1:f2]

        # --- real WhisperX align(), return_char_alignments=True ---
        audio_t = torch.from_numpy(pcm).unsqueeze(0)
        res = whisperx.align(
            [{"start": t1, "end": t2, "text": exp["text"]}],
            model, metadata, audio_t, "cpu",
            return_char_alignments=True,
        )
        seg = res["segments"][0]

        # --- direct CTC internals on the identical emission ---
        length = segment_audio.shape[-1]
        wav = torch.from_numpy(segment_audio)
        if length < 400:
            wav = torch.nn.functional.pad(wav, (0, 400 - length))
        # model expects (batch, samples); whisperx.align unsqueezes internally
        wav = wav.unsqueeze(0)
        with torch.inference_mode():
            emissions = model(wav).logits
        emissions = torch.log_softmax(emissions, dim=-1)
        emission = emissions[0].cpu().detach()

        target_id = dictionary[exp["text"]]
        # tokens = [target_id] only. blank_id passed separately, never in tokens.
        tokens = [target_id]
        trellis = get_trellis(emission, tokens, blank_id)
        path = backtrack(trellis, emission, tokens, blank_id)

        if path is None:
            back = None
        else:
            merged = merge_repeats(path, [exp["text"]])[0]
            span_frames = (merged.start, merged.end)
            # NOTE: backtrack already stores prob = emission[..].exp(), so
            # Point.score is a PROBABILITY in [0,1], not a log-probability.
            # Applying exp() a second time would be wrong.
            back = {
                "start_frame": span_frames[0],
                "end_frame_exclusive": span_frames[1],
                "frames": span_frames[1] - span_frames[0],
                "score": float(merged.score),
                "score_kind": "mean of per-frame target-token PROBABILITY (backtrack already exp'd emission)",
                "per_frame_probabilities": [float(path[k].score)
                                            for k in range(len(path))
                                            if path[k].token_index == 0],
                "start_seconds_in_window": span_frames[0] * (t2 - t1) / emission.shape[0],
                "end_seconds_in_window": span_frames[1] * (t2 - t1) / emission.shape[0],
            }

        # WhisperX rounds score to 3 decimals, so values below ~5e-4 collapse
        # to 0.0. Keep the unrounded value so the contrast is not an artefact
        # of that rounding, and record the log-prob alongside.
        raw = None
        if path is not None:
            idxs = [k for k in range(len(path)) if path[k].token_index == 0]
            ps = [float(path[k].score) for k in idxs]
            lps = [float(emission[k, target_id]) for k in idxs]
            raw = {
                "frames": len(idxs),
                "mean_probability": float(np.mean(ps)),
                "min_probability": float(np.min(ps)),
                "mean_log_probability": float(np.mean(lps)),
                "rounded_to_3dp_as_whisperx_reports": round(float(np.mean(ps)), 3),
                "all_probabilities_within_0_1": all(0.0 <= p <= 1.0 for p in ps),
            }

        # target-token probability peak across the window's frames
        probs = torch.exp(emission[:, target_id])
        peak_val, peak_idx = torch.max(probs, dim=0)
        peak = {
            "frame_index": int(peak_idx),
            "probability": float(peak_val),
            "log_probability": float(emission[int(peak_idx), target_id]),
            "seconds_in_window": int(peak_idx) * (t2 - t1) / emission.shape[0],
            "seconds_absolute": t1 + int(peak_idx) * (t2 - t1) / emission.shape[0],
            "window_frame_count": int(emission.shape[0]),
        }

        # The direct backtrack above must reproduce what whisperx.align derived
        # from the same emission. If it does not, the harness is wrong and the
        # comparison is meaningless.
        agreement = None
        if back is not None and seg.get("words"):
            w0 = seg["words"][0]
            c0 = (seg["chars"][0] if seg.get("chars") else None)
            agreement = {
                "window_frame_count": int(emission.shape[0]),
                "ms_per_frame": (t2 - t1) / emission.shape[0] * 1000,
                "backtrack_start_frame": back["start_frame"],
                "backtrack_frames": back["frames"],
                "whisperx_word_start_absolute": float(w0["start"]),
                "backtrack_start_absolute": round(
                    t1 + back["start_seconds_in_window"], 3),
                "start_matches_within_one_frame": abs(
                    (t1 + back["start_seconds_in_window"]) - float(w0["start"])
                ) <= (t2 - t1) / emission.shape[0] + 1e-6,
                "whisperx_score_rounded": float(w0["score"]),
                "direct_mean_probability": raw["mean_probability"] if raw else None,
                "score_matches_after_3dp_rounding": (
                    raw is not None
                    and round(raw["mean_probability"], 3)
                    == round(float(w0["score"]), 3)
                ),
                "char_alignment_matches_word": (
                    c0 is not None
                    and float(c0["start"]) == float(w0["start"])
                    and float(c0["end"]) == float(w0["end"])
                ),
                "note": "agreement is about harness correctness, not about whether the character is actually present in the audio",
            }

        runs.append({
            "experiment_id": exp["id"],
            "sample_id": exp["sample"],
            "window_id": exp["window"],
            "input_window": {
                "start": t1, "end": t2, "duration": t2 - t1,
                "sample_start": f1, "sample_end_exclusive": f2,
                "samples": int(f2 - f1),
            },
            "target_text": exp["text"],
            "target_char_id": int(target_id),
            "blank_id": int(blank_id),
            "tokens_passed_to_backtrack": tokens,
            "blank_passed_separately": True,
            "whisperx": {
                "segment_text": seg["text"],
                "words": [{"word": w["word"], "start": float(w["start"]),
                           "end": float(w["end"]), "duration": float(w["end"]) - float(w["start"]),
                           "score": float(w["score"])} for w in seg.get("words", [])],
                "chars": ([{"char": c["char"], "start": float(c["start"]),
                            "end": float(c["end"]),
                            "duration": float(c["end"]) - float(c["start"]),
                            "score": float(c["score"])}
                           for c in seg["chars"]] if seg.get("chars") else None),
            },
            "ctc_backtrack": back,
            "ctc_backtrack_unrounded": raw,
            "target_probability_peak": peak,
            "agreement_check": agreement,
        })
        print(f"{exp['id']:>12} text={exp['text']!r} id={target_id:>4} "
              f"frames={emission.shape[0]:>4} peak_p={float(peak_val):.6f} "
              f"backtrack_frames={'n/a' if back is None else back['frames']}")

    payload = {
        "round": 8,
        "purpose": "CTC contrast on two retained digits (031 window widening, 038 kanji vs ascii)",
        "source_audio": {
            "path": str(SOURCE.relative_to(ROOT)),
            "sha256": sha256(SOURCE),
            "decode": "ffmpeg -f f32le -ac 1 -ar 16000 pipe:1",
            "decoded_samples": int(len(pcm)),
        },
        "model": {
            "name": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "language": "ja", "type": "huggingface",
            "device": "cpu", "dictionary_size": len(dictionary),
            "blank_id": int(blank_id),
            "loaded_once_for_all_runs": True,
        },
        "method": {
            "whisperx_call": "whisperx.align(..., return_char_alignments=True)",
            "ctc_call": "backtrack(get_trellis(emission, [target_id], blank_id), emission, [target_id], blank_id)",
            "blank_handling": "tokens contains only the target char; blank_id is a separate argument and is never appended to tokens",
            "frame_rate_note": "frame times derived from window duration / frame count",
            "score_caveat": "whisperx word/char score is a mean over the token's frames; a single-frame token yields score equal to that frame's log-prob. A high score does not imply a complete pronunciation span.",
            "emission_kind": "log_softmax",
            "probability_kind": "exp(log_softmax)",
        },
        "runs": runs,
    }
    (OUT / "ctc_contrast.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1))
    print(f"\nwrote {len(runs)} runs -> {OUT/'ctc_contrast.json'}")


if __name__ == "__main__":
    main()