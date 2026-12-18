"""Round 15: Competitive CTC hypothesis experiment on duplicate pairs.

For each of the 4 duplicate pairs (samples 101-104), determine which side
(left or right) has real acoustic evidence for the overlapping target text.

Two error types distinguished:
  Type 1 (026, 030): One real pronunciation split across two duplicate text
    windows; both sides each contain part of the target.
  Type 2 (103): Left side contains the complete real pronunciation; right
    side duplicate text has NO corresponding target pronunciation.

Method: For each sample, extract the audio for each side's time range,
run CTC forced alignment with the target characters, and compare acoustic
scores (mean log-probability of target tokens). The side with higher
acoustic evidence is the "winner".

Additionally, run competitive hypotheses: for the overlap region, test
multiple text interpretations and compare their CTC scores.

Constraints: no production code changes, no 04a threshold changes, no new
pipeline stages, no ASR/CTC/pipeline re-runs on existing data, no sub-agents,
no dependency installs, no re-screening candidates.
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round15-competitive-ctc-hypothesis"
SAMPLE_RATE = 16000


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform(mp3_path):
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(mp3_path),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def extract_window(pcm, start_sec, end_sec):
    f1 = int(start_sec * SAMPLE_RATE)
    f2 = int(end_sec * SAMPLE_RATE)
    return pcm[f1:f2]


def run_ctc_for_text(model, metadata, segment_audio, text):
    """Run CTC backtrack on a single text string. Returns score info."""
    from whisperx.alignment import get_trellis, backtrack, merge_repeats

    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]

    length = segment_audio.shape[-1]
    wav = torch.from_numpy(segment_audio)
    if length < 400:
        wav = torch.nn.functional.pad(wav, (0, 400 - length))
    wav = wav.unsqueeze(0)

    with torch.inference_mode():
        emissions = model(wav).logits
    emissions = torch.log_softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach()

    results = {}
    for char in text:
        if char not in dictionary:
            results[char] = {"in_dictionary": False, "char_id": None}
            continue
        char_id = dictionary[char]
        tokens = [char_id]
        trellis = get_trellis(emission, tokens, blank_id)
        path = backtrack(trellis, emission, tokens, blank_id)

        if path is None:
            results[char] = {"in_dictionary": True, "char_id": char_id,
                             "backtrack_found": False,
                             "mean_log_prob": None, "frames": 0}
            continue

        idxs = [k for k in range(len(path)) if path[k].token_index == 0]
        if not idxs:
            results[char] = {"in_dictionary": True, "char_id": char_id,
                             "backtrack_found": True, "mean_log_prob": None,
                             "frames": 0}
            continue

        lps = [float(emission[k, char_id]) for k in idxs]
        merged = merge_repeats(path, [char])[0]

        results[char] = {
            "in_dictionary": True,
            "char_id": char_id,
            "backtrack_found": True,
            "frames": len(idxs),
            "mean_log_prob": float(np.mean(lps)),
            "min_log_prob": float(np.min(lps)),
            "max_log_prob": float(np.max(lps)),
            "span_frames": [int(merged.start), int(merged.end)],
            "span_seconds_in_window": [
                float(merged.start) * (len(segment_audio) / SAMPLE_RATE) / emission.shape[0],
                float(merged.end) * (len(segment_audio) / SAMPLE_RATE) / emission.shape[0],
            ],
            "per_frame_log_probs": lps,
        }

    all_found = [r for r in results.values() if r.get("backtrack_found")]
    overall_mean_log_prob = None
    if all_found:
        overall_mean_log_prob = float(np.mean([r["mean_log_prob"] for r in all_found]))

    return {
        "text": text,
        "window_duration_seconds": len(segment_audio) / SAMPLE_RATE,
        "emission_frames": int(emission.shape[0]),
        "per_char": results,
        "overall_mean_log_prob": overall_mean_log_prob,
        "n_chars_found": len(all_found),
        "n_chars_total": len(text),
    }


def compute_text_ctc_score(model, metadata, segment_audio, text):
    """Compute a single CTC score for the entire text string.

    Uses the full text as tokens, so CTC must align all chars in sequence.
    This gives a more meaningful score than summing individual char scores.
    """
    from whisperx.alignment import get_trellis, backtrack, merge_repeats

    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]

    chars = list(text)
    char_ids = []
    for c in chars:
        if c not in dictionary:
            return {"text": text, "error": f"char {c!r} not in dictionary"}
        char_ids.append(dictionary[c])

    length = segment_audio.shape[-1]
    wav = torch.from_numpy(segment_audio)
    if length < 400:
        wav = torch.nn.functional.pad(wav, (0, 400 - length))
    wav = wav.unsqueeze(0)

    with torch.inference_mode():
        emissions = model(wav).logits
    emissions = torch.log_softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach()

    tokens = char_ids
    trellis = get_trellis(emission, tokens, blank_id)
    path = backtrack(trellis, emission, tokens, blank_id)

    if path is None:
        return {
            "text": text,
            "backtrack_found": False,
            "total_log_prob": None,
            "mean_log_prob_per_frame": None,
            "frames": 0,
            "window_duration_seconds": len(segment_audio) / SAMPLE_RATE,
            "emission_frames": int(emission.shape[0]),
        }

    total_lp = 0.0
    n_frames = 0
    for k in range(len(path)):
        token_idx = path[k].token_index
        if token_idx > 0:
            lp = float(emission[k, tokens[token_idx - 1]])
            total_lp += lp
            n_frames += 1

    merged_path = merge_repeats(path, text)

    per_char_spans = []
    for i, (char, cid) in enumerate(zip(chars, char_ids)):
        char_frames = [k for k in range(len(path)) if path[k].token_index == i + 1]
        if char_frames:
            lps = [float(emission[k, cid]) for k in char_frames]
            per_char_spans.append({
                "char": char, "char_id": cid,
                "frames": len(char_frames),
                "mean_log_prob": float(np.mean(lps)),
                "span_start_frame": char_frames[0],
                "span_end_frame": char_frames[-1] + 1,
            })

    return {
        "text": text,
        "backtrack_found": True,
        "total_log_prob": total_lp,
        "mean_log_prob_per_frame": total_lp / n_frames if n_frames else None,
        "frames": n_frames,
        "n_tokens": len(tokens),
        "n_path_steps": len(path),
        "window_duration_seconds": len(segment_audio) / SAMPLE_RATE,
        "emission_frames": int(emission.shape[0]),
        "per_char_spans": per_char_spans,
    }


def main():
    import whisperx
    OUT.mkdir(parents=True, exist_ok=True)

    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    print(f"Model loaded: dict_size={len(dictionary)}, blank_id={dictionary['<pad>']}")

    with open(ROOT / "experiments/round14-deduplication-controls-v2/manifest.json") as f:
        samples = json.load(f)

    pcm_cache = {}

    results = []

    for s in samples:
        sid = s["sample_id"]
        recording = s["recording"]
        mp3_path = ROOT / s["source_audio_path"]

        print(f"\n{'='*60}")
        print(f"sample_{sid}: {recording}")
        print(f"  Left:  pos={s['left_position']}  text={s['stage_04']['left']['text']!r}")
        print(f"  Right: pos={s['right_position']} text={s['stage_04']['right']['text']!r}")

        if mp3_path not in pcm_cache:
            pcm_cache[mp3_path] = load_waveform(mp3_path)
        pcm = pcm_cache[mp3_path]

        left = s["stage_04"]["left"]
        right = s["stage_04"]["right"]
        left_time = left["time_range"]
        right_time = right["time_range"]
        left_text = left["text"]
        right_text = right["text"]

        sample_result = {
            "sample_id": sid,
            "recording": recording,
            "source_audio_sha256": s["source_audio_sha256"],
            "left": {
                "position": left["position"],
                "text": left_text,
                "time_range": left_time,
                "stage_04_confidence": None,
            },
            "right": {
                "position": right["position"],
                "text": right_text,
                "time_range": right_time,
                "stage_04_confidence": None,
            },
            "known_error_type": s.get("label", "pending"),
            "experiments": [],
        }

        if left["sentences"] and left["sentences"][0]["words"]:
            w = left["sentences"][0]["words"][0]
            sample_result["left"]["stage_04_confidence"] = w.get("confidence")

        if right["sentences"] and right["sentences"][0]["words"]:
            first_w = right["sentences"][0]["words"][0]
            sample_result["right"]["stage_04_confidence"] = first_w.get("confidence")

        t_start = left_time["start_seconds"]
        t_end = right_time["end_seconds"]
        combined_audio = extract_window(pcm, t_start, t_end)
        print(f"  Combined audio window: [{t_start:.3f}, {t_end:.3f}] "
              f"({t_end - t_start:.3f}s, {len(combined_audio)} samples)")

        left_audio = extract_window(pcm, left_time["start_seconds"],
                                    left_time["end_seconds"])
        right_audio = extract_window(pcm, right_time["start_seconds"],
                                    right_time["end_seconds"])
        print(f"  Left audio:  {len(left_audio)} samples "
              f"({left_time['end_seconds'] - left_time['start_seconds']:.3f}s)")
        print(f"  Right audio: {len(right_audio)} samples "
              f"({right_time['end_seconds'] - right_time['start_seconds']:.3f}s)")

        overlap_text = ""
        lt = left_text.replace(" ", "")
        rt = right_text.replace(" ", "")
        for i in range(len(lt)):
            for j in range(i + 1, min(i + 8, len(lt) + 1)):
                sub = lt[i:j]
                if sub in rt:
                    overlap_text = sub
                    break
            if overlap_text:
                break

        print(f"  Overlap text: {overlap_text!r}")

        experiment_configs = []

        if sid == 101:
            experiment_configs = [
                {
                    "id": "101_left_target",
                    "description": "CTC on left audio with target='2'",
                    "audio": left_audio,
                    "audio_offset": left_time["start_seconds"],
                    "hypotheses": [
                        {"label": "target_2", "text": "2"},
                    ],
                },
                {
                    "id": "101_right_target",
                    "description": "CTC on right audio with target='2' (the first char)",
                    "audio": right_audio,
                    "audio_offset": right_time["start_seconds"],
                    "hypotheses": [
                        {"label": "target_2", "text": "2"},
                        {"label": "full_right_text", "text": right_text.replace(" ", "")},
                    ],
                },
                {
                    "id": "101_combined_competitive",
                    "description": "Competitive: combined audio with '2' vs '2店のインテリアを変える'",
                    "audio": combined_audio,
                    "audio_offset": t_start,
                    "hypotheses": [
                        {"label": "just_2", "text": "2"},
                        {"label": "2店のインテリアを変える", "text": "2店のインテリアを変える"},
                    ],
                },
            ]

        elif sid == 102:
            experiment_configs = [
                {
                    "id": "102_left_target",
                    "description": "CTC on left audio with target='1'",
                    "audio": left_audio,
                    "audio_offset": left_time["start_seconds"],
                    "hypotheses": [
                        {"label": "target_1", "text": "1"},
                    ],
                },
                {
                    "id": "102_right_target",
                    "description": "CTC on right audio with target='1'",
                    "audio": right_audio,
                    "audio_offset": right_time["start_seconds"],
                    "hypotheses": [
                        {"label": "target_1", "text": "1"},
                        {"label": "full_right_text", "text": right_text.replace(" ", "")},
                    ],
                },
                {
                    "id": "102_combined_competitive",
                    "description": "Competitive: combined audio with '1' vs full right text",
                    "audio": combined_audio,
                    "audio_offset": t_start,
                    "hypotheses": [
                        {"label": "just_1", "text": "1"},
                        {"label": "1留学の後もずっとすごいね", "text": "1留学の後もずっとすごいね"},
                    ],
                },
            ]

        elif sid == 103:
            experiment_configs = [
                {
                    "id": "103_left_arigatou",
                    "description": "CTC on left audio with 'ありがとうございます'",
                    "audio": left_audio,
                    "audio_offset": left_time["start_seconds"],
                    "hypotheses": [
                        {"label": "full_left", "text": "ありがとうございます"},
                        {"label": "gozaimasu_only", "text": "ございます"},
                    ],
                },
                {
                    "id": "103_right_gozaimasu",
                    "description": "CTC on right audio with 'ございます' (the overlap text)",
                    "audio": right_audio,
                    "audio_offset": right_time["start_seconds"],
                    "hypotheses": [
                        {"label": "gozaimasu", "text": "ございます"},
                    ],
                },
                {
                    "id": "103_right_start_competitive",
                    "description": "Competitive on first 1s of right audio: 'ございます' vs '早速やってみます'",
                    "audio": right_audio[:16000],
                    "audio_offset": right_time["start_seconds"],
                    "hypotheses": [
                        {"label": "gozaimasu", "text": "ございます"},
                        {"label": "hayasuba_yattemimasu", "text": "早速やってみます"},
                    ],
                },
            ]

        elif sid == 104:
            experiment_configs = [
                {
                    "id": "104_left_soudane",
                    "description": "CTC on left audio ending with 'そうだね'",
                    "audio": left_audio,
                    "audio_offset": left_time["start_seconds"],
                    "hypotheses": [
                        {"label": "full_left", "text": "ちょっと人が多そうだね"},
                        {"label": "soudane_only", "text": "そうだね"},
                    ],
                },
                {
                    "id": "104_right_soudane",
                    "description": "CTC on right audio with 'そうだね'",
                    "audio": right_audio,
                    "audio_offset": right_time["start_seconds"],
                    "hypotheses": [
                        {"label": "soudane", "text": "そうだね"},
                    ],
                },
                {
                    "id": "104_combined_competitive",
                    "description": "Competitive: combined audio with 'そうだね' vs 'ちょっと人が多そうだね'",
                    "audio": combined_audio,
                    "audio_offset": t_start,
                    "hypotheses": [
                        {"label": "soudane", "text": "そうだね"},
                        {"label": "chotto_hito_ga_ousoudane", "text": "ちょっと人が多そうだね"},
                    ],
                },
            ]

        for cfg in experiment_configs:
            print(f"\n  --- {cfg['id']}: {cfg['description']} ---")
            exp_result = {
                "experiment_id": cfg["id"],
                "description": cfg["description"],
                "audio_window": {
                    "start_seconds": cfg["audio_offset"],
                    "end_seconds": cfg["audio_offset"] + len(cfg["audio"]) / SAMPLE_RATE,
                    "duration_seconds": len(cfg["audio"]) / SAMPLE_RATE,
                    "n_samples": len(cfg["audio"]),
                },
                "hypotheses": [],
            }

            for hyp in cfg["hypotheses"]:
                print(f"    hypothesis: {hyp['label']} -> {hyp['text']!r}")
                score = compute_text_ctc_score(
                    model, metadata, cfg["audio"], hyp["text"])
                score["label"] = hyp["label"]
                score["hypothesis_text"] = hyp["text"]
                if "error" in score:
                    print(f"      error: {score['error']}")
                elif score.get("backtrack_found"):
                    mlp = score.get("mean_log_prob_per_frame")
                    mlp_str = f"{mlp:.4f}" if mlp is not None else "N/A(0 frames)"
                    print(f"      total_log_prob={score['total_log_prob']:.4f} "
                          f"frames={score['frames']} "
                          f"mean={mlp_str}")
                else:
                    print(f"      backtrack failed (no alignment path found)")
                exp_result["hypotheses"].append(score)

            sample_result["experiments"].append(exp_result)

        results.append(sample_result)

    payload = {
        "round": 15,
        "purpose": "Competitive CTC hypothesis on duplicate pairs to determine "
                   "which side has real acoustic evidence for target text",
        "method": {
            "model": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "approach": "Full-text CTC backtracking with log_softmax emission. "
                        "Each hypothesis is a complete text string aligned to audio. "
                        "Higher total_log_prob indicates stronger acoustic evidence.",
            "score_caveat": "total_log_prob sums per-frame log-prob of non-blank tokens. "
                           "Shorter texts naturally have fewer frames. Compare "
                           "mean_log_prob_per_frame for fair comparison across "
                           "different text lengths.",
            "blank_handling": "tokens = char_ids only; blank_id passed separately",
            "emission_kind": "log_softmax",
        },
        "source_audio_hashes": {
            recording: sha256(ROOT / s["source_audio_path"])
            for s in samples
            for recording in [s["recording"]]
        },
        "samples": results,
    }

    out_path = OUT / "ctc_hypothesis_results.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    print(f"\nWrote {out_path}")
    print(f"Total samples: {len(results)}")

    summary = []
    for sr in results:
        print(f"\n{'='*60}")
        print(f"SUMMARY sample_{sr['sample_id']}")
        print(f"  Known type: {sr['known_error_type']}")
        for exp in sr["experiments"]:
            print(f"  {exp['experiment_id']}:")
            for hyp in exp["hypotheses"]:
                if "error" in hyp:
                    print(f"    {hyp['label']:30s} text={hyp['hypothesis_text']!r:30s} "
                          f"ERROR: {hyp['error']}")
                elif hyp.get("backtrack_found"):
                    mlp = hyp.get("mean_log_prob_per_frame")
                    mlp_str = f"{mlp:8.4f}" if mlp is not None else "   N/A"
                    print(f"    {hyp['label']:30s} text={hyp['hypothesis_text']!r:30s} "
                          f"total_lp={hyp['total_log_prob']:8.4f} "
                          f"mean_lp={mlp_str} "
                          f"frames={hyp['frames']}")
                else:
                    print(f"    {hyp['label']:30s} text={hyp['hypothesis_text']!r:30s} "
                          f"BACKTRACK_FAILED")

    print("\nDone.")


if __name__ == "__main__":
    main()