"""Round 15 V3: Minimal viable competitive CTC loss experiment.

Fixes from V2:
  - generate_hypotheses: H1 = left + right[len(dup):], H2 = left + right
  - Both hypotheses include left_text (not just right_text)
  - Hypothesis generation tests run BEFORE loading CTC model
  - CTC enumeration test: correct collapse (groupby then remove blank),
    2-token vocab, 3-frame uniform probs, full path enumeration
  - Fixed audio windows for both samples
  - SHA256 of audio window and emission recorded
  - ASCII and kanji representations for sample 026
  - Punctuation/space removal (non-silent chars only)
  - OOV detection: refuse comparison if any char not in dictionary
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
OUT = ROOT / "experiments/round15-ctc-loss-minimal-v3"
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


def load_waveform() -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(SOURCE),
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
        raise ValueError("No duplicate prefix found")

    assert left.endswith(dup)
    assert right.startswith(dup)

    h1 = left + right[len(dup):]
    h2 = left + right

    assert len(h2) - len(h1) == len(dup)

    return h1, h2, dup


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


def run_synthetic_tests(dictionary: dict, blank_id: int) -> dict:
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

    results["all_passed"] = all(
        v.get("passed", False) for v in results.values() if isinstance(v, dict)
    )

    return results


def run_ctc_enumeration_test() -> dict:
    from itertools import groupby, product

    results = {}

    blank_id = 0
    A_id = 1
    vocab_size = 2

    def collapse(path, blank_id):
        return [
            token
            for token, _ in groupby(path)
            if token != blank_id
        ]

    probs = {blank_id: 0.5, A_id: 0.5}

    test_3frame_uniform = {
        "description": "3-frame uniform probs (0.5 each): P(A)=0.75, P(AA)=0.125, P(empty)=0.125",
    }

    enum_paths = list(product([blank_id, A_id], repeat=3))
    target_A = [A_id]
    target_AA = [A_id, A_id]

    prob_A = 0.0
    prob_AA = 0.0
    prob_empty = 0.0

    for path in enum_paths:
        collapsed = collapse(path, blank_id)
        path_prob = 1.0
        for tok in path:
            path_prob *= probs[tok]
        if collapsed == target_A:
            prob_A += path_prob
        elif collapsed == target_AA:
            prob_AA += path_prob
        elif collapsed == []:
            prob_empty += path_prob

    results["test_3frame_P_A"] = {
        "description": "P(A) from enumeration = 0.75",
        "expected": 0.75,
        "actual": prob_A,
        "passed": abs(prob_A - 0.75) < 1e-9,
    }
    results["test_3frame_P_AA"] = {
        "description": "P(AA) from enumeration = 0.125",
        "expected": 0.125,
        "actual": prob_AA,
        "passed": abs(prob_AA - 0.125) < 1e-9,
    }
    results["test_3frame_P_empty"] = {
        "description": "P(empty) from enumeration = 0.125",
        "expected": 0.125,
        "actual": prob_empty,
        "passed": abs(prob_empty - 0.125) < 1e-9,
    }

    log_probs_3frame = torch.tensor([
        [np.log(probs[blank_id]), np.log(probs[A_id])],
        [np.log(probs[blank_id]), np.log(probs[A_id])],
        [np.log(probs[blank_id]), np.log(probs[A_id])],
    ], dtype=torch.float64)
    ctc_log_A = sequence_log_probability(log_probs_3frame, target_A, blank_id)
    ctc_log_AA = sequence_log_probability(log_probs_3frame, target_AA, blank_id)
    ctc_log_empty = sequence_log_probability(log_probs_3frame, [], blank_id)

    manual_log_A = float(np.log(prob_A)) if prob_A > 0 else float("-inf")
    manual_log_AA = float(np.log(prob_AA)) if prob_AA > 0 else float("-inf")
    manual_log_empty = float(np.log(prob_empty)) if prob_empty > 0 else float("-inf")

    results["test_3frame_ctc_vs_enum_A"] = {
        "description": "CTC log prob for target [A] matches manual enumeration",
        "manual": manual_log_A,
        "ctc": ctc_log_A,
        "difference": abs(manual_log_A - ctc_log_A) if manual_log_A != float("-inf") else None,
        "passed": abs(manual_log_A - ctc_log_A) < 0.01 if manual_log_A != float("-inf") else False,
    }
    results["test_3frame_ctc_vs_enum_AA"] = {
        "description": "CTC log prob for target [A,A] matches manual enumeration",
        "manual": manual_log_AA,
        "ctc": ctc_log_AA,
        "difference": abs(manual_log_AA - ctc_log_AA) if manual_log_AA != float("-inf") else None,
        "passed": abs(manual_log_AA - ctc_log_AA) < 0.01 if manual_log_AA != float("-inf") else False,
    }
    results["test_3frame_ctc_vs_enum_empty"] = {
        "description": "CTC log prob for empty target matches manual enumeration (all frames blank)",
        "manual": manual_log_empty,
        "ctc": ctc_log_empty,
        "difference": abs(manual_log_empty - ctc_log_empty) if manual_log_empty != float("-inf") else None,
        "passed": abs(manual_log_empty - ctc_log_empty) < 0.01 if manual_log_empty != float("-inf") else False,
    }

    test_2frame_AA = {
        "description": "2-frame: P(AA)=0 (impossible without blank between)",
    }
    enum_2frame = list(product([blank_id, A_id], repeat=2))
    prob_AA_2frame = 0.0
    for path in enum_2frame:
        collapsed = collapse(list(path), blank_id)
        if collapsed == target_AA:
            path_prob = 1.0
            for tok in path:
                path_prob *= probs[tok]
            prob_AA_2frame += path_prob
    results["test_2frame_P_AA_zero"] = {
        "description": "P(AA) = 0 for 2 frames",
        "expected": 0.0,
        "actual": prob_AA_2frame,
        "passed": abs(prob_AA_2frame) < 1e-9,
    }

    log_probs_2frame = torch.tensor([
        [np.log(probs[blank_id]), np.log(probs[A_id])],
        [np.log(probs[blank_id]), np.log(probs[A_id])],
    ], dtype=torch.float64)
    ctc_log_AA_2frame = sequence_log_probability(log_probs_2frame, target_AA, blank_id)
    results["test_2frame_ctc_AA_negative_inf"] = {
        "description": "CTC log prob for [A,A] on 2 frames should be -inf",
        "actual": ctc_log_AA_2frame,
        "passed": ctc_log_AA_2frame == float("-inf"),
    }

    test_empty_target = {
        "description": "Empty target: log prob = sum of all frames blank log prob, not 0",
    }
    empty_test_log_probs = torch.tensor([
        [-1.0, -2.0],
        [-0.5, -3.0],
        [-1.5, -1.0],
    ])
    ctc_empty = sequence_log_probability(empty_test_log_probs, [], blank_id)
    manual_empty = empty_test_log_probs[:, blank_id].sum().item()
    results["test_empty_target_log_prob"] = {
        "description": "Empty target log prob = sum of blank log probs, not 0",
        "manual": manual_empty,
        "ctc": ctc_empty,
        "difference": abs(manual_empty - ctc_empty),
        "is_not_zero": ctc_empty != 0.0,
        "passed": abs(manual_empty - ctc_empty) < 0.01 and ctc_empty != 0.0,
    }

    test_3frame_uniform["prob_A"] = prob_A
    test_3frame_uniform["prob_AA"] = prob_AA
    test_3frame_uniform["prob_empty"] = prob_empty
    test_3frame_uniform["ctc_log_A"] = ctc_log_A
    test_3frame_uniform["ctc_log_AA"] = ctc_log_AA
    test_3frame_uniform["ctc_log_empty"] = ctc_log_empty
    test_3frame_uniform["manual_log_A"] = manual_log_A
    test_3frame_uniform["manual_log_AA"] = manual_log_AA
    test_3frame_uniform["manual_log_empty"] = manual_log_empty
    test_3frame_uniform["passed"] = all(
        v.get("passed", False) for k, v in results.items()
        if k.startswith("test_3frame") or k.startswith("test_2frame") or k.startswith("test_empty")
    )
    results["test_3frame_uniform_summary"] = test_3frame_uniform

    results["all_passed"] = all(
        v.get("passed", False) for v in results.values() if isinstance(v, dict) and "passed" in v
    )

    return results


def run_hypothesis_generation_tests() -> dict:
    results = {}

    left_026 = "2"
    right_026 = "2 用事が終わったらまた来れば"

    h1_026, h2_026, dup_026 = generate_hypotheses(left_026, right_026)
    assert h1_026 == "2用事が終わったらまた来れば", f"026 H1 mismatch: {h1_026!r}"
    assert h2_026 == "22用事が終わったらまた来れば", f"026 H2 mismatch: {h2_026!r}"
    assert dup_026 == "2", f"026 dup mismatch: {dup_026!r}"
    assert len(h2_026) - len(h1_026) == len(dup_026), "026 length assertion failed"

    results["test_026_h1"] = {
        "description": "026 H1 should be '2用事が終わったらまた来れば'",
        "expected": "2用事が終わったらまた来れば",
        "actual": h1_026,
        "passed": h1_026 == "2用事が終わったらまた来れば",
    }
    results["test_026_h2"] = {
        "description": "026 H2 should be '22用事が終わったらまた来れば'",
        "expected": "22用事が終わったらまた来れば",
        "actual": h2_026,
        "passed": h2_026 == "22用事が終わったらまた来れば",
    }
    results["test_026_dup"] = {
        "description": "026 duplicate prefix should be '2'",
        "expected": "2",
        "actual": dup_026,
        "passed": dup_026 == "2",
    }

    left_103 = "ありがとうございます"
    right_103 = "ございます早速やってみます 女の先生はこの後まず何をしますか"

    h1_103, h2_103, dup_103 = generate_hypotheses(left_103, right_103)
    expected_h1_103 = "ありがとうございます早速やってみます女の先生はこの後まず何をしますか"
    expected_h2_103 = "ありがとうございますございます早速やってみます女の先生はこの後まず何をしますか"
    assert h1_103 == expected_h1_103, f"103 H1 mismatch: {h1_103!r}"
    assert h2_103 == expected_h2_103, f"103 H2 mismatch: {h2_103!r}"
    assert dup_103 == "ございます", f"103 dup mismatch: {dup_103!r}"
    assert len(h2_103) - len(h1_103) == len(dup_103), "103 length assertion failed"

    results["test_103_h1"] = {
        "description": "103 H1 correct text",
        "expected": expected_h1_103,
        "actual": h1_103,
        "passed": h1_103 == expected_h1_103,
    }
    results["test_103_h2"] = {
        "description": "103 H2 correct text",
        "expected": expected_h2_103,
        "actual": h2_103,
        "passed": h2_103 == expected_h2_103,
    }
    results["test_103_dup"] = {
        "description": "103 duplicate prefix should be 'ございます'",
        "expected": "ございます",
        "actual": dup_103,
        "passed": dup_103 == "ございます",
    }

    results["all_passed"] = all(
        v.get("passed", False) for v in results.values() if isinstance(v, dict) and "passed" in v
    )

    return results


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("Phase 0: Hypothesis generation tests (before model load)")
    print("=" * 60)
    hypothesis_test_results = run_hypothesis_generation_tests()
    for name, result in hypothesis_test_results.items():
        if name == "all_passed":
            continue
        status = "PASS" if result.get("passed") else "FAIL"
        print(f"  {name}: {status}")
    if not hypothesis_test_results["all_passed"]:
        print("FATAL: Hypothesis generation tests failed. Aborting.")
        sys.exit(1)
    print("All hypothesis generation tests passed.\n")

    print("=" * 60)
    print("Phase 1: Synthetic CTC tests (before model load)")
    print("=" * 60)

    import whisperx
    print("Loading model for dictionary lookup...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    print(f"Model loaded. Dict size: {len(dictionary)}, blank_id: {blank_id}")

    print("\nRunning synthetic emission tests...")
    synthetic_results = run_synthetic_tests(dictionary, blank_id)
    for name, result in synthetic_results.items():
        if name == "all_passed":
            continue
        status = "PASS" if result.get("passed") else "FAIL"
        print(f"  {name}: {status}")
    if not synthetic_results["all_passed"]:
        print("FATAL: Synthetic tests failed. Aborting.")
        sys.exit(1)
    print("All synthetic tests passed.\n")

    print("=" * 60)
    print("Phase 2: CTC enumeration tests (pure logic, no model)")
    print("=" * 60)
    enum_results = run_ctc_enumeration_test()
    for name, result in enum_results.items():
        if name in ("all_passed", "test_3frame_uniform_summary"):
            continue
        status = "PASS" if result.get("passed") else "FAIL"
        print(f"  {name}: {status}")
    if not enum_results["all_passed"]:
        print("FATAL: Enumeration tests failed. Aborting.")
        sys.exit(1)
    print("All enumeration tests passed.\n")

    print("=" * 60)
    print("Phase 3: Audio loading and sample processing")
    print("=" * 60)
    print("Loading audio...")
    pcm = load_waveform()
    print(f"Audio loaded: {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.2f}s)")
    source_sha = sha256_file(SOURCE)

    print("Loading stage artifacts...")
    seg01 = load_segments(STAGE_01_PATH)
    seg04 = load_segments(STAGE_04_PATH)

    samples_config = [
        {
            "sample_id": 26,
            "recording": "2016年07月N2听力",
            "left_pos": 200,
            "right_pos": 201,
            "window_start": 1768.310,
            "window_end": 1771.500,
            "kanji_variants": {
                "ascii": {"left": "2", "right": "2 用事が終わったらまた来れば"},
                "kanji": {"left": "二", "right": "二 用事が終わったらまた来れば"},
            },
        },
        {
            "sample_id": 103,
            "recording": "2016年07月N2听力",
            "left_pos": 36,
            "right_pos": 37,
            "window_start": 247.470,
            "window_end": 260.030,
            "kanji_variants": None,
        },
    ]

    results = []

    for cfg in samples_config:
        print(f"\n--- Processing sample {cfg['sample_id']} ---")

        left_seg01 = seg01[cfg["left_pos"]]
        right_seg01 = seg01[cfg["right_pos"]]
        left_seg04 = seg04[cfg["left_pos"]]
        right_seg04 = seg04[cfg["right_pos"]]

        left_text = left_seg01["text"]
        right_text = right_seg01["text"]

        print(f"  Left (pos {cfg['left_pos']}): {left_text!r}")
        print(f"  Right (pos {cfg['right_pos']}): {right_text!r}")
        print(f"  Window: [{cfg['window_start']}, {cfg['window_end']}]")

        h1_text, h2_text, dup_prefix = generate_hypotheses(left_text, right_text)
        print(f"  Duplicate prefix: {dup_prefix!r}")
        print(f"  H1 (delete dup): {h1_text!r}")
        print(f"  H2 (keep dup):   {h2_text!r}")

        f1 = int(cfg["window_start"] * SAMPLE_RATE)
        f2 = int(cfg["window_end"] * SAMPLE_RATE)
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

        variant_results = {}

        variants_to_run = []
        if cfg["kanji_variants"]:
            variants_to_run.append(("ascii", cfg["kanji_variants"]["ascii"]["left"],
                                     cfg["kanji_variants"]["ascii"]["right"]))
            variants_to_run.append(("kanji", cfg["kanji_variants"]["kanji"]["left"],
                                     cfg["kanji_variants"]["kanji"]["right"]))
        else:
            variants_to_run.append(("original", left_text, right_text))

        for variant_name, vleft, vright in variants_to_run:
            print(f"\n  Variant: {variant_name}")
            vh1, vh2, vdup = generate_hypotheses(vleft, vright)
            print(f"    H1: {vh1!r}")
            print(f"    H2: {vh2!r}")

            h1_ids, h1_oov = text_to_ids_strict(vh1, dictionary)
            h2_ids, h2_oov = text_to_ids_strict(vh2, dictionary)

            all_oov = set(h1_oov + h2_oov)
            if all_oov:
                print(f"    OOV characters found: {all_oov}")
                print(f"    REFUSING comparison for variant {variant_name}")
                variant_results[variant_name] = {
                    "refused": True,
                    "oov_characters": list(all_oov),
                    "h1_text": vh1,
                    "h2_text": vh2,
                }
                continue

            print(f"    H1 token IDs ({len(h1_ids)}): {h1_ids[:15]}{'...' if len(h1_ids) > 15 else ''}")
            print(f"    H2 token IDs ({len(h2_ids)}): {h2_ids[:15]}{'...' if len(h2_ids) > 15 else ''}")

            h1_log_prob = sequence_log_probability(log_probs, h1_ids, blank_id)
            h2_log_prob = sequence_log_probability(log_probs, h2_ids, blank_id)

            delta = h2_log_prob - h1_log_prob

            print(f"    H1 log_prob: {h1_log_prob:.6f}")
            print(f"    H2 log_prob: {h2_log_prob:.6f}")
            print(f"    Delta (H2 - H1): {delta:+.6f}")

            winner = "H1" if h1_log_prob > h2_log_prob else "H2"
            print(f"    Winner: {winner}")

            variant_results[variant_name] = {
                "refused": False,
                "h1_text": vh1,
                "h2_text": vh2,
                "h1_token_ids": h1_ids,
                "h2_token_ids": h2_ids,
                "h1_token_count": len(h1_ids),
                "h2_token_count": len(h2_ids),
                "h1_log_probability": h1_log_prob,
                "h2_log_probability": h2_log_prob,
                "delta_h2_minus_h1": delta,
                "winner": winner,
            }

        sample_result = {
            "sample_id": cfg["sample_id"],
            "recording": cfg["recording"],
            "left": {
                "position": cfg["left_pos"],
                "text": left_text,
                "time_range_stage_01": [
                    left_seg01["time_range"]["start_seconds"],
                    left_seg01["time_range"]["end_seconds"],
                ],
                "time_range_stage_04": [
                    left_seg04["time_range"]["start_seconds"],
                    left_seg04["time_range"]["end_seconds"],
                ],
            },
            "right": {
                "position": cfg["right_pos"],
                "text": right_text,
                "time_range_stage_01": [
                    right_seg01["time_range"]["start_seconds"],
                    right_seg01["time_range"]["end_seconds"],
                ],
                "time_range_stage_04": [
                    right_seg04["time_range"]["start_seconds"],
                    right_seg04["time_range"]["end_seconds"],
                ],
            },
            "audio_window": {
                "start_seconds": cfg["window_start"],
                "end_seconds": cfg["window_end"],
                "duration_seconds": cfg["window_end"] - cfg["window_start"],
                "sample_start": f1,
                "sample_end_exclusive": f2,
                "samples": int(f2 - f1),
                "sha256": window_sha,
            },
            "emission": {
                "shape": list(log_probs.shape),
                "sha256": emission_sha,
            },
            "variants": variant_results,
        }

        results.append(sample_result)

    payload = {
        "round": 15,
        "version": "v3",
        "purpose": "Fixed competitive CTC loss experiment with correct hypothesis generation",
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
            "sha256": source_sha,
            "decode": "ffmpeg -f f32le -ac 1 -ar 16000 pipe:1",
            "decoded_samples": int(len(pcm)),
        },
        "hypothesis_generation_tests": hypothesis_test_results,
        "synthetic_tests": synthetic_results,
        "enumeration_tests": enum_results,
        "samples": results,
    }

    output_path = OUT / "results.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nWrote results to {output_path}")


if __name__ == "__main__":
    run_experiment()