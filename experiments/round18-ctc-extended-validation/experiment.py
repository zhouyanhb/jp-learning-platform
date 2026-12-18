"""Round 18: Extended CTC validation on three new samples with human-annotated ground truth.

Samples:
  - 030: 2015年12月N2听力, pos 331→332, digit "1"
  - 101: 2016年07月N2听力, pos 280→281, digit "2"  
  - 102: 2019年12月N2听力, pos 278→279, digit "1"

Human annotations:
  - 030: digit 1 spoken once, two 01 windows each contain partial pronunciation
  - 101: digit 2 spoken once, time attribution unknown
  - 102: digit 1 spoken once, time attribution unknown

Hypotheses:
  - H0: delete target duplicate (diagnostic only)
  - H1: keep once (left text only, right text with duplicate prefix removed)
  - H2: keep twice (left text + right text including duplicate prefix)

Reuses functions from Round 15 V3:
  - generate_hypotheses
  - find_duplicate_prefix
  - sequence_log_probability
  - text_to_ids_strict
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round18-ctc-extended-validation"
SAMPLE_RATE = 16000


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_tensor(t: torch.Tensor) -> str:
    return hashlib.sha256(t.numpy().tobytes()).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform(source_path: Path) -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(source_path),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def load_segments(path: Path) -> dict:
    with open(path) as f:
        data = json.load(f)
    segments = {}
    for seg in data["context"]["document"]["segments"]:
        segments[seg["position"]] = seg
    return segments


def find_duplicate_prefix(left_text: str, right_text: str) -> str:
    left_chars = list(left_text.replace(" ", ""))
    right_chars = list(right_text.replace(" ", ""))
    max_len = min(len(left_chars), len(right_chars))
    for length in range(max_len, 0, -1):
        left_suffix = left_chars[-length:]
        right_prefix = right_chars[:length]
        if left_suffix == right_prefix:
            return "".join(right_prefix)
    return ""


def generate_hypotheses(left_text: str, right_text: str) -> tuple[str, str, str]:
    left = "".join(left_text.split())
    right = "".join(right_text.split())
    dup = find_duplicate_prefix(left, right)

    if not dup:
        raise ValueError(f"No duplicate prefix found for left={left_text!r}, right={right_text!r}")

    assert left.endswith(dup)
    assert right.startswith(dup)

    h0 = left + right[len(dup):]
    h1 = left + right[len(dup):]
    h2 = left + right

    assert len(h2) - len(h1) == len(dup), "Length assertion failed"

    return h0, h1, h2, dup


def sequence_log_probability(
    log_probs: torch.Tensor,
    target_ids: list[int],
    blank_id: int,
) -> float:
    if len(target_ids) == 0:
        log_probs_sum = log_probs[:, blank_id].sum()
        return log_probs_sum.item()

    T = log_probs.shape[0]
    log_probs_b = log_probs.unsqueeze(1)
    targets = torch.tensor([target_ids], dtype=torch.long)
    input_lengths = torch.tensor([T])
    target_lengths = torch.tensor([len(target_ids)])

    loss = F.ctc_loss(
        log_probs_b,
        targets,
        input_lengths,
        target_lengths,
        blank=blank_id,
        reduction="none",
        zero_infinity=False,
    )

    log_prob = -loss.item()
    if torch.isinf(loss) and loss.item() > 0:
        return float("-inf")
    return log_prob


def text_to_ids_strict(text: str, dictionary: dict) -> tuple[list[int], list[str]]:
    ids = []
    oov_chars = []
    for char in text:
        if char in (" ", "\u3000"):
            continue
        if char in dictionary:
            ids.append(dictionary[char])
        else:
            oov_chars.append(char)
    return ids, oov_chars


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("Phase 1: Load model and dictionary")
    print("=" * 60)

    import whisperx
    print("Loading model for dictionary lookup...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    print(f"Model loaded. Dict size: {len(dictionary)}, blank_id: {blank_id}\n")

    print("=" * 60)
    print("Phase 2: Process three samples")
    print("=" * 60)

    samples_config = [
        {
            "sample_id": 30,
            "stable_id": "2015年12月N2听力_nov13_f1538b61_331_332",
            "recording": "2015年12月N2听力",
            "source_audio": "input/source/2015年12月N2听力.mp3",
            "stage_01_path": "output/jlpt-n2/.work/20261113_105032_585579/2015年12月N2听力/01_whisper.json",
            "stage_04_path": "output/jlpt-n2/.work/20261113_105032_585579/2015年12月N2听力/04_homophone_resolution.json",
            "left_pos": 331,
            "right_pos": 332,
            "human_annotation": "digit 1 spoken once, two 01 windows each contain partial pronunciation",
        },
        {
            "sample_id": 101,
            "stable_id": "2016年07月N2听力_nov13_e56464f9_280_281",
            "recording": "2016年07月N2听力",
            "source_audio": "input/source/2016年07月N2听力.mp3",
            "stage_01_path": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力/01_whisper.json",
            "stage_04_path": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力/04_homophone_resolution.json",
            "left_pos": 280,
            "right_pos": 281,
            "human_annotation": "digit 2 spoken once, time attribution unknown",
        },
        {
            "sample_id": 102,
            "stable_id": "2019年12月N2听力_nov13_e4b312d4_278_279",
            "recording": "2019年12月N2听力",
            "source_audio": "input/source/2019年12月N2听力.mp3",
            "stage_01_path": "output/jlpt-n2/.work/20261113_105032_585579/2019年12月N2听力/01_whisper.json",
            "stage_04_path": "output/jlpt-n2/.work/20261113_105032_585579/2019年12月N2听力/04_homophone_resolution.json",
            "left_pos": 278,
            "right_pos": 279,
            "human_annotation": "digit 1 spoken once, time attribution unknown",
        },
    ]

    results = []

    for cfg in samples_config:
        print(f"\n--- Processing sample {cfg['sample_id']} ---")
        print(f"  Stable ID: {cfg['stable_id']}")
        print(f"  Human annotation: {cfg['human_annotation']}")

        source_path = ROOT / cfg["source_audio"]
        stage_01_path = ROOT / cfg["stage_01_path"]
        stage_04_path = ROOT / cfg["stage_04_path"]

        print(f"  Loading audio from {source_path.name}...")
        pcm = load_waveform(source_path)
        source_sha = sha256_file(source_path)
        print(f"  Audio loaded: {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.2f}s)")
        print(f"  Source SHA256: {source_sha}")

        print("  Loading stage artifacts...")
        seg01 = load_segments(stage_01_path)
        seg04 = load_segments(stage_04_path)

        left_seg01 = seg01[cfg["left_pos"]]
        right_seg01 = seg01[cfg["right_pos"]]
        left_seg04 = seg04[cfg["left_pos"]]
        right_seg04 = seg04[cfg["right_pos"]]

        left_text_01 = left_seg01["text"]
        right_text_01 = right_seg01["text"]
        left_text_04 = left_seg04["text"]
        right_text_04 = seg04[cfg["right_pos"]]["text"]

        print(f"  Stage 01 left (pos {cfg['left_pos']}): {left_text_01!r}")
        print(f"  Stage 01 right (pos {cfg['right_pos']}): {right_text_01!r}")
        print(f"  Stage 04 left (pos {cfg['left_pos']}): {left_text_04!r}")
        print(f"  Stage 04 right (pos {cfg['right_pos']}): {right_text_04!r}")

        left_time_01 = left_seg01["time_range"]
        right_time_01 = right_seg01["time_range"]
        left_time_04 = left_seg04["time_range"]
        right_time_04 = right_seg04["time_range"]

        print(f"  Stage 01 time ranges:")
        print(f"    Left: [{left_time_01['start_seconds']}, {left_time_01['end_seconds']}]")
        print(f"    Right: [{right_time_01['start_seconds']}, {right_time_01['end_seconds']}]")
        print(f"  Stage 04 time ranges:")
        print(f"    Left: [{left_time_04['start_seconds']}, {left_time_04['end_seconds']}]")
        print(f"    Right: [{right_time_04['start_seconds']}, {right_time_04['end_seconds']}]")

        h0_text, h1_text, h2_text, dup_prefix = generate_hypotheses(left_text_04, right_text_04)
        print(f"  Duplicate prefix: {dup_prefix!r}")
        print(f"  H0 (delete target): {h0_text!r}")
        print(f"  H1 (keep once):     {h1_text!r}")
        print(f"  H2 (keep twice):    {h2_text!r}")

        window_start = min(left_time_04["start_seconds"], right_time_04["start_seconds"])
        window_end = max(left_time_04["end_seconds"], right_time_04["end_seconds"])

        print(f"  Using Stage 04 time range: [{window_start}, {window_end}]")

        f1 = int(window_start * SAMPLE_RATE)
        f2 = int(window_end * SAMPLE_RATE)
        window_audio = pcm[f1:f2]
        print(f"  Audio samples: {len(window_audio)} ({len(window_audio)/SAMPLE_RATE:.3f}s)")

        window_sha = sha256_bytes(window_audio.tobytes())
        print(f"  Audio window SHA256: {window_sha}")

        wav = torch.from_numpy(window_audio).unsqueeze(0)
        with torch.inference_mode():
            logits = model(wav).logits
        log_probs = F.log_softmax(logits, dim=-1)[0]
        print(f"  Emissions shape: {log_probs.shape}")

        emission_sha = sha256_tensor(log_probs)
        print(f"  Emission SHA256: {emission_sha}")

        h0_clean = "".join(c for c in h0_text if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))
        h1_clean = "".join(c for c in h1_text if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))
        h2_clean = "".join(c for c in h2_text if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))

        print(f"  Cleaned texts (punctuation removed):")
        print(f"    H0: {h0_clean!r}")
        print(f"    H1: {h1_clean!r}")
        print(f"    H2: {h2_clean!r}")

        h0_ids, h0_oov = text_to_ids_strict(h0_clean, dictionary)
        h1_ids, h1_oov = text_to_ids_strict(h1_clean, dictionary)
        h2_ids, h2_oov = text_to_ids_strict(h2_clean, dictionary)

        all_oov = set(h0_oov + h1_oov + h2_oov)
        if all_oov:
            print(f"  OOV characters found: {all_oov}")
            print(f"  REFUSING comparison")
            sample_result = {
                "sample_id": cfg["sample_id"],
                "stable_id": cfg["stable_id"],
                "recording": cfg["recording"],
                "human_annotation": cfg["human_annotation"],
                "refused": True,
                "oov_characters": list(all_oov),
                "h0_text": h0_text,
                "h1_text": h1_text,
                "h2_text": h2_text,
                "duplicate_prefix": dup_prefix,
                "stage_01": {
                    "left": {
                        "position": cfg["left_pos"],
                        "text": left_text_01,
                        "time_range": [left_time_01["start_seconds"], left_time_01["end_seconds"]],
                    },
                    "right": {
                        "position": cfg["right_pos"],
                        "text": right_text_01,
                        "time_range": [right_time_01["start_seconds"], right_time_01["end_seconds"]],
                    },
                },
                "stage_04": {
                    "left": {
                        "position": cfg["left_pos"],
                        "text": left_text_04,
                        "time_range": [left_time_04["start_seconds"], left_time_04["end_seconds"]],
                    },
                    "right": {
                        "position": cfg["right_pos"],
                        "text": right_text_04,
                        "time_range": [right_time_04["start_seconds"], right_time_04["end_seconds"]],
                    },
                },
                "audio_window": {
                    "start_seconds": window_start,
                    "end_seconds": window_end,
                    "duration_seconds": window_end - window_start,
                    "sample_start": f1,
                    "sample_end_exclusive": f2,
                    "samples": int(f2 - f1),
                    "sha256": window_sha,
                    "source_sha256": source_sha,
                },
                "emission": {
                    "shape": list(log_probs.shape),
                    "sha256": emission_sha,
                },
            }
            results.append(sample_result)
            continue

        print(f"  H0 token IDs ({len(h0_ids)}): {h0_ids[:15]}{'...' if len(h0_ids) > 15 else ''}")
        print(f"  H1 token IDs ({len(h1_ids)}): {h1_ids[:15]}{'...' if len(h1_ids) > 15 else ''}")
        print(f"  H2 token IDs ({len(h2_ids)}): {h2_ids[:15]}{'...' if len(h2_ids) > 15 else ''}")

        h0_log_prob = sequence_log_probability(log_probs, h0_ids, blank_id)
        h1_log_prob = sequence_log_probability(log_probs, h1_ids, blank_id)
        h2_log_prob = sequence_log_probability(log_probs, h2_ids, blank_id)

        h0_emission_frame = int(window_audio.size / SAMPLE_RATE * 50)
        h1_emission_frames = int(window_audio.size / SAMPLE_RATE * 50)
        h2_emission_frames = int(window_audio.size / SAMPLE_RATE * 50)

        delta_12 = h2_log_prob - h1_log_prob
        delta_10 = h1_log_prob - h0_log_prob

        print(f"  H0 log_prob: {h0_log_prob:.6f}")
        print(f"  H1 log_prob: {h1_log_prob:.6f}")
        print(f"  H2 log_prob: {h2_log_prob:.6f}")
        print(f"  Delta (H1 - H0): {delta_10:+.6f}")
        print(f"  Delta (H2 - H1): {delta_12:+.6f}")

        winner = "H1" if h1_log_prob > h2_log_prob else ("H0" if h1_log_prob > h0_log_prob else "H2")
        print(f"  Winner: {winner}")

        sample_result = {
            "sample_id": cfg["sample_id"],
            "stable_id": cfg["stable_id"],
            "recording": cfg["recording"],
            "human_annotation": cfg["human_annotation"],
            "refused": False,
            "duplicate_prefix": dup_prefix,
            "h0_text": h0_text,
            "h1_text": h1_text,
            "h2_text": h2_text,
            "h0_clean": h0_clean,
            "h1_clean": h1_clean,
            "h2_clean": h2_clean,
            "h0_token_ids": h0_ids,
            "h1_token_ids": h1_ids,
            "h2_token_ids": h2_ids,
            "h0_token_count": len(h0_ids),
            "h1_token_count": len(h1_ids),
            "h2_token_count": len(h2_ids),
            "h0_log_probability": h0_log_prob,
            "h1_log_probability": h1_log_prob,
            "h2_log_probability": h2_log_prob,
            "delta_h1_minus_h0": delta_10,
            "delta_h2_minus_h1": delta_12,
            "winner": winner,
            "human_annotation_agreement": {
                "expected_repetition": False,
                "ctc_supports_repetition": delta_12 > 0,
                "agrees_with_human": False if delta_12 < 0 else True,
            },
            "stage_01": {
                "left": {
                    "position": cfg["left_pos"],
                    "text": left_text_01,
                    "time_range": [left_time_01["start_seconds"], left_time_01["end_seconds"]],
                },
                "right": {
                    "position": cfg["right_pos"],
                    "text": right_text_01,
                    "time_range": [right_time_01["start_seconds"], right_time_01["end_seconds"]],
                },
            },
            "stage_04": {
                "left": {
                    "position": cfg["left_pos"],
                    "text": left_text_04,
                    "time_range": [left_time_04["start_seconds"], left_time_04["end_seconds"]],
                },
                "right": {
                    "position": cfg["right_pos"],
                    "text": right_text_04,
                    "time_range": [right_time_04["start_seconds"], right_time_04["end_seconds"]],
                },
            },
            "audio_window": {
                "start_seconds": window_start,
                "end_seconds": window_end,
                "duration_seconds": window_end - window_start,
                "sample_start": f1,
                "sample_end_exclusive": f2,
                "samples": int(f2 - f1),
                "sha256": window_sha,
                "source_sha256": source_sha,
                "source_path": cfg["source_audio"],
            },
            "emission": {
                "shape": list(log_probs.shape),
                "sha256": emission_sha,
            },
        }

        results.append(sample_result)

    payload = {
        "round": 18,
        "purpose": "Extended CTC validation on three new samples with human-annotated ground truth",
        "method": {
            "model": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "scoring": "torch.nn.functional.ctc_loss with reduction='none', zero_infinity=False",
            "hypothesis_generation": "Reused from Round 15 V3: find_duplicate_prefix + generate_hypotheses",
            "audio_coverage": "Stage 04 time range covering both sentences",
            "emission": "Single forward pass per sample, shared by H0/H1/H2",
            "human_annotations": {
                "030": "digit 1 spoken once, two 01 windows each contain partial pronunciation",
                "101": "digit 2 spoken once, time attribution unknown",
                "102": "digit 1 spoken once, time attribution unknown",
            },
        },
        "model": {
            "name": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "language": "ja",
            "device": "cpu",
            "dictionary_size": len(dictionary),
            "blank_id": blank_id,
        },
        "samples": results,
    }

    output_path = OUT / "results.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n{'=' * 60}")
    print(f"Wrote results to {output_path}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    run_experiment()