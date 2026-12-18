"""Round 15 V2: Minimal viable competitive CTC loss experiment.

Tests whether the duplicate prefix in adjacent segments has real acoustic
evidence using torch.nn.functional.ctc_loss as the scoring function.

Two samples:
  - 026: "2" vs "2 用事が終わったらまた来れば" (positions 200→201)
  - 103: "ありがとうございます" vs "ございます早速やってみます..." (positions 36→37)

Hypotheses:
  - H1: Delete right duplicate prefix (remove the shared text at start of right)
  - H2: Keep original duplicate prefix (right text as-is)

Both hypotheses are scored against the SAME audio window using a single
model forward pass. The hypothesis with higher log probability has stronger
acoustic evidence.
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round15-ctc-loss-minimal"
SOURCE = ROOT / "input/source/2016年07月N2听力.mp3"
SAMPLE_RATE = 16000

STAGE_01_PATH = (
    ROOT / "output/jlpt-n2/.work/20261113_105032_585579/"
    "2016年07月N2听力/01_whisper.json"
)
STAGE_04_PATH = (
    ROOT / "output/jlpt-n2/.work/20261113_105032_585579/"
    "2016年07月N2听力/04_homophone_resolution.json"
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform() -> np.ndarray:
    """Decode source audio once with ffmpeg."""
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(SOURCE),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def load_segments(path: Path) -> dict:
    """Load segments from stage artifact by position."""
    with open(path) as f:
        data = json.load(f)
    segments = {}
    for seg in data["context"]["document"]["segments"]:
        segments[seg["position"]] = seg
    return segments


def sequence_log_probability(
    log_probs: torch.Tensor,
    target_ids: list[int],
    blank_id: int,
) -> float:
    """Compute log P(target | acoustic emissions) using CTC loss.

    Args:
        log_probs: (T, C) log-softmax emissions from the model.
        target_ids: List of token IDs representing the target text.
        blank_id: The blank token ID (typically 0).

    Returns:
        Log probability of the target given the emissions.
        Returns -inf if the target is impossible (e.g., too short audio).
    """
    if len(target_ids) == 0:
        return 0.0

    T = log_probs.shape[0]
    C = log_probs.shape[1]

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


def find_duplicate_prefix(left_text: str, right_text: str) -> str:
    """Find the longest common prefix between left suffix and right prefix.

    Returns the duplicate prefix that appears at the end of left and
    start of right.
    """
    left_chars = list(left_text.replace(" ", ""))
    right_chars = list(right_text.replace(" ", ""))

    max_len = min(len(left_chars), len(right_chars))
    for length in range(max_len, 0, -1):
        left_suffix = left_chars[-length:]
        right_prefix = right_chars[:length]
        if left_suffix == right_prefix:
            return "".join(right_prefix)
    return ""


def generate_hypotheses(
    left_text: str,
    right_text: str,
) -> tuple[str, str, str]:
    """Generate H1 (delete duplicate) and H2 (keep duplicate) hypotheses.

    Returns:
        (h1_text, h2_text, duplicate_prefix)
    """
    dup = find_duplicate_prefix(left_text, right_text)

    if dup:
        right_no_dup = right_text.replace(dup, "", 1)
        h1_text = right_no_dup.strip()
        h2_text = right_text.strip()
    else:
        h1_text = right_text.strip()
        h2_text = right_text.strip()

    return h1_text, h2_text, dup


def text_to_ids(text: str, dictionary: dict) -> list[int]:
    """Convert text to token IDs using the dictionary.

    Skips spaces and unknown characters.
    """
    ids = []
    for char in text:
        if char == " ":
            continue
        if char in dictionary:
            ids.append(dictionary[char])
    return ids


def run_synthetic_tests(dictionary: dict, blank_id: int) -> dict:
    """Run synthetic emission verification tests."""
    results = {}

    C = len(dictionary)
    target_id = dictionary["あ"]

    test1_logits = torch.full((3, C), -20.0)
    test1_logits[0, blank_id] = 20.0
    test1_logits[1, target_id] = 20.0
    test1_logits[2, blank_id] = 20.0
    lp1 = F.log_softmax(test1_logits, dim=-1)
    log_prob1 = sequence_log_probability(lp1, [target_id], blank_id)
    results["test1_single_token_finite"] = {
        "description": "Single token in peaked distribution should have finite log prob",
        "log_prob": log_prob1,
        "is_finite": not (log_prob1 == float("-inf") or np.isnan(log_prob1)),
        "passed": log_prob1 > -1.0,
    }

    test2_logits = torch.full((2, C), -20.0)
    test2_logits[0, target_id] = 20.0
    test2_logits[1, target_id] = 20.0
    lp2 = F.log_softmax(test2_logits, dim=-1)
    log_prob2 = sequence_log_probability(lp2, [target_id, target_id], blank_id)
    results["test2_two_frames_impossible"] = {
        "description": "Two frames cannot produce consecutive same tokens (needs blank between)",
        "log_prob": log_prob2,
        "is_negative_inf": log_prob2 == float("-inf"),
        "passed": log_prob2 == float("-inf"),
    }

    test3_logits = torch.full((3, C), -20.0)
    test3_logits[0, target_id] = 20.0
    test3_logits[1, blank_id] = 20.0
    test3_logits[2, target_id] = 20.0
    lp3 = F.log_softmax(test3_logits, dim=-1)
    log_prob3 = sequence_log_probability(lp3, [target_id, target_id], blank_id)
    results["test3_three_frames_possible"] = {
        "description": "Three frames can produce same token via token-blank-token",
        "log_prob": log_prob3,
        "is_finite": not (log_prob3 == float("-inf") or np.isnan(log_prob3)),
        "passed": log_prob3 > -1.0,
    }

    test4_logits = torch.full((3, C), -5.0)
    test4_logits[0, target_id] = 5.0
    test4_logits[1, dictionary["い"]] = 5.0
    test4_logits[2, blank_id] = 5.0
    lp4 = F.log_softmax(test4_logits, dim=-1)

    import itertools

    def collapse(path):
        no_blank = [t for t in path if t != blank_id]
        result = []
        for t in no_blank:
            if not result or result[-1] != t:
                result.append(t)
        return result

    target_ids = [dictionary["あ"], dictionary["い"]]
    enum_tokens = [blank_id, dictionary["あ"], dictionary["い"]]
    total_prob = 0.0
    for path in itertools.product(enum_tokens, repeat=3):
        if collapse(list(path)) == target_ids:
            lp_val = sum(lp4[t, p].item() for t, p in enumerate(path))
            total_prob += np.exp(lp_val)

    manual_log = float(np.log(total_prob)) if total_prob > 0 else float("-inf")
    ctc_log = sequence_log_probability(lp4, target_ids, blank_id)

    results["test4_enumeration_crosscheck"] = {
        "description": "Cross-check with manual enumeration for target without consecutive repeats",
        "manual_log_prob": manual_log,
        "ctc_log_prob": ctc_log,
        "difference": abs(manual_log - ctc_log) if manual_log != float("-inf") else None,
        "passed": abs(manual_log - ctc_log) < 0.01 if manual_log != float("-inf") else False,
    }

    results["all_passed"] = all(
        v.get("passed", False) for v in results.values() if isinstance(v, dict)
    )

    return results


def main():
    import whisperx

    OUT.mkdir(parents=True, exist_ok=True)

    print("Loading model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    print(f"Model loaded. Dict size: {len(dictionary)}, blank_id: {blank_id}")

    print("Running synthetic tests...")
    synthetic_results = run_synthetic_tests(dictionary, blank_id)
    for name, result in synthetic_results.items():
        if name == "all_passed":
            continue
        status = "PASS" if result.get("passed") else "FAIL"
        print(f"  {name}: {status}")
    if not synthetic_results["all_passed"]:
        print("ERROR: Synthetic tests failed. Aborting.")
        return

    print("Loading audio...")
    pcm = load_waveform()
    print(f"Audio loaded: {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.2f}s)")

    print("Loading stage artifacts...")
    seg01 = load_segments(STAGE_01_PATH)
    seg04 = load_segments(STAGE_04_PATH)

    samples_config = [
        {
            "sample_id": 26,
            "recording": "2016年07月N2听力",
            "left_pos": 200,
            "right_pos": 201,
            "human_note": "1768.310-1768.770 contains complete digit pronunciation",
        },
        {
            "sample_id": 103,
            "recording": "2016年07月N2听力",
            "left_pos": 36,
            "right_pos": 37,
            "human_note": "Left has complete pronunciation, right duplicate has no pronunciation",
        },
    ]

    results = []

    for cfg in samples_config:
        print(f"\nProcessing sample {cfg['sample_id']}...")

        left_seg01 = seg01[cfg["left_pos"]]
        right_seg01 = seg01[cfg["right_pos"]]
        left_seg04 = seg04[cfg["left_pos"]]
        right_seg04 = seg04[cfg["right_pos"]]

        left_text = left_seg01["text"]
        right_text = right_seg01["text"]

        left_start = left_seg01["time_range"]["start_seconds"]
        left_end = left_seg01["time_range"]["end_seconds"]
        right_start = right_seg01["time_range"]["start_seconds"]
        right_end = right_seg01["time_range"]["end_seconds"]

        window_start = left_start
        window_end = right_end

        print(f"  Left (pos {cfg['left_pos']}): {left_text!r} [{left_start}, {left_end}]")
        print(f"  Right (pos {cfg['right_pos']}): {right_text!r} [{right_start}, {right_end}]")
        print(f"  Window: [{window_start}, {window_end}]")

        h1_text, h2_text, dup_prefix = generate_hypotheses(left_text, right_text)
        print(f"  Duplicate prefix: {dup_prefix!r}")
        print(f"  H1 (delete dup): {h1_text!r}")
        print(f"  H2 (keep dup):   {h2_text!r}")

        f1 = int(window_start * SAMPLE_RATE)
        f2 = int(window_end * SAMPLE_RATE)
        window_audio = pcm[f1:f2]
        print(f"  Audio samples: {len(window_audio)} ({len(window_audio)/SAMPLE_RATE:.3f}s)")

        wav = torch.from_numpy(window_audio).unsqueeze(0)
        with torch.inference_mode():
            logits = model(wav).logits
        log_probs = F.log_softmax(logits, dim=-1)[0]
        print(f"  Emissions shape: {log_probs.shape}")

        h1_ids = text_to_ids(h1_text, dictionary)
        h2_ids = text_to_ids(h2_text, dictionary)

        print(f"  H1 token IDs: {h1_ids[:10]}{'...' if len(h1_ids) > 10 else ''} (len={len(h1_ids)})")
        print(f"  H2 token IDs: {h2_ids[:10]}{'...' if len(h2_ids) > 10 else ''} (len={len(h2_ids)})")

        h1_log_prob = sequence_log_probability(log_probs, h1_ids, blank_id)
        h2_log_prob = sequence_log_probability(log_probs, h2_ids, blank_id)

        print(f"  H1 log_prob: {h1_log_prob:.6f}")
        print(f"  H2 log_prob: {h2_log_prob:.6f}")

        winner = "H1" if h1_log_prob > h2_log_prob else "H2"
        margin = abs(h1_log_prob - h2_log_prob)
        print(f"  Winner: {winner} (margin={margin:.6f})")

        h1_ids_ascii = text_to_ids(h1_text, dictionary)
        h2_ids_ascii = text_to_ids(h2_text, dictionary)

        sample_result = {
            "sample_id": cfg["sample_id"],
            "recording": cfg["recording"],
            "human_note": cfg["human_note"],
            "left": {
                "position": cfg["left_pos"],
                "text": left_text,
                "time_range_stage_01": [left_start, left_end],
                "time_range_stage_04": [
                    left_seg04["time_range"]["start_seconds"],
                    left_seg04["time_range"]["end_seconds"],
                ],
            },
            "right": {
                "position": cfg["right_pos"],
                "text": right_text,
                "time_range_stage_01": [right_start, right_end],
                "time_range_stage_04": [
                    right_seg04["time_range"]["start_seconds"],
                    right_seg04["time_range"]["end_seconds"],
                ],
            },
            "audio_window": {
                "start_seconds": window_start,
                "end_seconds": window_end,
                "duration_seconds": window_end - window_start,
                "sample_start": f1,
                "sample_end_exclusive": f2,
                "samples": int(f2 - f1),
            },
            "duplicate_prefix": dup_prefix,
            "hypotheses": {
                "H1_delete_duplicate": {
                    "text": h1_text,
                    "token_ids": h1_ids,
                    "token_count": len(h1_ids),
                    "log_probability": h1_log_prob,
                },
                "H2_keep_duplicate": {
                    "text": h2_text,
                    "token_ids": h2_ids,
                    "token_count": len(h2_ids),
                    "log_probability": h2_log_prob,
                },
            },
            "winner": winner,
            "margin": margin,
            "emission_shape": list(log_probs.shape),
        }

        results.append(sample_result)

    payload = {
        "round": 15,
        "version": "v2",
        "purpose": "Minimal viable competitive CTC loss experiment on two duplicate pairs",
        "scoring_function": "torch.nn.functional.ctc_loss with reduction='none', zero_infinity=False",
        "model": {
            "name": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "language": "ja",
            "device": "cpu",
            "dictionary_size": len(dictionary),
            "blank_id": blank_id,
        },
        "source_audio": {
            "path": str(SOURCE.relative_to(ROOT)),
            "sha256": sha256(SOURCE),
            "decode": "ffmpeg -f f32le -ac 1 -ar 16000 pipe:1",
            "decoded_samples": int(len(pcm)),
        },
        "synthetic_tests": synthetic_results,
        "samples": results,
    }

    output_path = OUT / "results.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nWrote results to {output_path}")

    human_annotations = {
        "026": {
            "sample_id": 26,
            "annotation": "pronunciation_split_type",
            "detail": "One real pronunciation across two windows (1768.310-1768.770)",
            "type": "type_1_pronunciation_split",
        },
        "103": {
            "sample_id": 103,
            "annotation": "left_complete_right_no_pronunciation",
            "detail": "Left has complete pronunciation, right duplicate text has no corresponding pronunciation",
            "type": "type_2_complete_left_no_right_pronunciation",
        },
    }

    annotations_path = OUT / "human_annotations.json"
    annotations_path.write_text(
        json.dumps(human_annotations, ensure_ascii=False, indent=2)
    )
    print(f"Wrote human annotations to {annotations_path}")


if __name__ == "__main__":
    main()