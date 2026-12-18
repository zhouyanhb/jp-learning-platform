"""Round 18 V2: Extended CTC validation on three new samples with human-annotated ground truth.

Fixes from V1:
  1. H0 hypothesis: h0 = left[:-len(dup)] + right[len(dup):]  (was identical to h1)
  2. Sample 102: use Stage 01 pos 268→269 (not 278→279)
  3. Sample 030 OOV: convert 蓋→ふた for CTC scoring
  4. ASCII vs kanji digit comparison
  5. Evaluation: delta_12 = logP(H1) - logP(H2), delta_10 = logP(H1) - logP(H0)

Samples:
  - 030: 2015年12月N2听力, 01 pos 331→332, 04 pos 331→332, window 1909.040~1918.330
  - 101: 2016年07月N2听力, 01 pos 280→281, 04 pos 280→281, window 2349.010~2352.170
  - 102: 2019年12月N2听力, 01 pos 268→269, 04 pos 278→279, window 1733.640~1737.640

Human annotations (ground truth = H1 for all):
  - 030: digit 1 spoken once, two 01 windows each contain partial pronunciation
  - 101: digit 2 spoken once, time attribution unknown
  - 102: digit 1 spoken once, time attribution unknown
"""

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round18-ctc-extended-validation-v2"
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


def generate_hypotheses(left_text: str, right_text: str) -> tuple[str, str, str, str]:
    left = "".join(left_text.split())
    right = "".join(right_text.split())
    dup = find_duplicate_prefix(left, right)

    if not dup:
        raise ValueError(f"No duplicate prefix found for left={left_text!r}, right={right_text!r}")

    assert left.endswith(dup)
    assert right.startswith(dup)

    h0 = left[:-len(dup)] + right[len(dup):]
    h1 = left + right[len(dup):]
    h2 = left + right

    assert len(h1) - len(h0) == len(dup), f"len(h1)-len(h0)={len(h1)-len(h0)} != len(dup)={len(dup)}"
    assert len(h2) - len(h1) == len(dup), f"len(h2)-len(h1)={len(h2)-len(h1)} != len(dup)={len(dup)}"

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


def convert_digits_to_kanji(text: str) -> str:
    result = []
    for ch in text:
        if ch == "1":
            result.append("一")
        elif ch == "2":
            result.append("二")
        else:
            result.append(ch)
    return "".join(result)


def apply_oov_fixes(text: str) -> tuple[str, list[str]]:
    fixes_applied = []
    text = text.replace("蓋", "ふた")
    fixes_applied.append("蓋→ふた")
    return text, fixes_applied


def run_unit_tests():
    print("=" * 60)
    print("Unit tests: hypothesis generation")
    print("=" * 60)

    test_cases = [
        {
            "name": "Sample 030",
            "left": "1",
            "right": "1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良",
            "expected_dup": "1",
            "expected_h0_len_delta": 1,
            "expected_h2_len_delta": 1,
        },
        {
            "name": "Sample 101",
            "left": "2",
            "right": "2 店のインテリアを変える",
            "expected_dup": "2",
            "expected_h0_len_delta": 1,
            "expected_h2_len_delta": 1,
        },
        {
            "name": "Sample 102",
            "left": "1",
            "right": "1 留学の後もずっと?すごいね",
            "expected_dup": "1",
            "expected_h0_len_delta": 1,
            "expected_h2_len_delta": 1,
        },
    ]

    for tc in test_cases:
        h0, h1, h2, dup = generate_hypotheses(tc["left"], tc["right"])
        assert dup == tc["expected_dup"], f"{tc['name']}: dup={dup!r} != {tc['expected_dup']!r}"
        assert len(h1) - len(h0) == tc["expected_h0_len_delta"], \
            f"{tc['name']}: len(h1)-len(h0)={len(h1)-len(h0)} != {tc['expected_h0_len_delta']}"
        assert len(h2) - len(h1) == tc["expected_h2_len_delta"], \
            f"{tc['name']}: len(h2)-len(h1)={len(h2)-len(h1)} != {tc['expected_h2_len_delta']}"
        assert len(h0) < len(h1) < len(h2), \
            f"{tc['name']}: expected len(h0)<len(h1)<len(h2), got {len(h0)},{len(h1)},{len(h2)}"
        print(f"  {tc['name']}: PASS")
        print(f"    dup={dup!r}")
        print(f"    h0={h0!r} (len={len(h0)})")
        print(f"    h1={h1!r} (len={len(h1)})")
        print(f"    h2={h2!r} (len={len(h2)})")

    print("\nAll unit tests passed.\n")


def run_experiment():
    OUT.mkdir(parents=True, exist_ok=True)

    run_unit_tests()

    print("=" * 60)
    print("Phase 1: Load model and dictionary")
    print("=" * 60)

    import whisperx
    t0 = time.time()
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    t_model_load = time.time() - t0
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    print(f"Model loaded in {t_model_load:.2f}s. Dict size: {len(dictionary)}, blank_id: {blank_id}")

    for ch in ["ふ", "た", "一", "二", "1", "2"]:
        assert ch in dictionary, f"Required character {ch!r} not in dictionary"
    assert "蓋" not in dictionary, "蓋 should be OOV"
    print("Dictionary verification passed: ふ, た, 一, 二, 1, 2 all present; 蓋 is OOV.\n")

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
            "stage_01_left_pos": 331,
            "stage_01_right_pos": 332,
            "stage_04_left_pos": 331,
            "stage_04_right_pos": 332,
            "scoring_window": [1909.040, 1918.330],
            "human_annotation": "digit 1 spoken once, two 01 windows each contain partial pronunciation",
            "oov_fixes": ["蓋→ふた"],
        },
        {
            "sample_id": 101,
            "stable_id": "2016年07月N2听力_nov13_e56464f9_280_281",
            "recording": "2016年07月N2听力",
            "source_audio": "input/source/2016年07月N2听力.mp3",
            "stage_01_path": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力/01_whisper.json",
            "stage_04_path": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力/04_homophone_resolution.json",
            "stage_01_left_pos": 280,
            "stage_01_right_pos": 281,
            "stage_04_left_pos": 280,
            "stage_04_right_pos": 281,
            "scoring_window": [2349.010, 2352.170],
            "human_annotation": "digit 2 spoken once, time attribution unknown",
            "oov_fixes": [],
        },
        {
            "sample_id": 102,
            "stable_id": "2019年12月N2听力_nov13_e4b312d4_278_279",
            "recording": "2019年12月N2听力",
            "source_audio": "input/source/2019年12月N2听力.mp3",
            "stage_01_path": "output/jlpt-n2/.work/20261113_105032_585579/2019年12月N2听力/01_whisper.json",
            "stage_04_path": "output/jlpt-n2/.work/20261113_105032_585579/2019年12月N2听力/04_homophone_resolution.json",
            "stage_01_left_pos": 268,
            "stage_01_right_pos": 269,
            "stage_04_left_pos": 278,
            "stage_04_right_pos": 279,
            "scoring_window": [1733.640, 1737.640],
            "human_annotation": "digit 1 spoken once, time attribution unknown",
            "oov_fixes": [],
        },
    ]

    results = []

    for cfg in samples_config:
        print(f"\n{'=' * 60}")
        print(f"Sample {cfg['sample_id']} ({cfg['recording']})")
        print(f"  Stable ID: {cfg['stable_id']}")
        print(f"  Human annotation: {cfg['human_annotation']}")
        print(f"{'=' * 60}")

        t_sample_start = time.time()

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

        left_seg01 = seg01[cfg["stage_01_left_pos"]]
        right_seg01 = seg01[cfg["stage_01_right_pos"]]
        left_seg04 = seg04[cfg["stage_04_left_pos"]]
        right_seg04 = seg04[cfg["stage_04_right_pos"]]

        left_text_01 = left_seg01["text"]
        right_text_01 = right_seg01["text"]
        left_text_04 = left_seg04["text"]
        right_text_04 = right_seg04["text"]

        left_time_01 = left_seg01["time_range"]
        right_time_01 = right_seg01["time_range"]
        left_time_04 = left_seg04["time_range"]
        right_time_04 = right_seg04["time_range"]

        print(f"  Stage 01 left (pos {cfg['stage_01_left_pos']}): {left_text_01!r}")
        print(f"    time: [{left_time_01['start_seconds']}, {left_time_01['end_seconds']}]")
        print(f"  Stage 01 right (pos {cfg['stage_01_right_pos']}): {right_text_01!r}")
        print(f"    time: [{right_time_01['start_seconds']}, {right_time_01['end_seconds']}]")
        print(f"  Stage 04 left (pos {cfg['stage_04_left_pos']}): {left_text_04!r}")
        print(f"    time: [{left_time_04['start_seconds']}, {left_time_04['end_seconds']}]")
        print(f"  Stage 04 right (pos {cfg['stage_04_right_pos']}): {right_text_04!r}")
        print(f"    time: [{right_time_04['start_seconds']}, {right_time_04['end_seconds']}]")

        window_start, window_end = cfg["scoring_window"]
        print(f"  Scoring window: [{window_start}, {window_end}]")

        f1 = int(window_start * SAMPLE_RATE)
        f2 = int(window_end * SAMPLE_RATE)
        window_audio = pcm[f1:f2]
        print(f"  Audio samples: {len(window_audio)} ({len(window_audio)/SAMPLE_RATE:.3f}s)")

        window_sha = sha256_bytes(window_audio.tobytes())
        print(f"  Audio window SHA256: {window_sha}")

        h0_text, h1_text, h2_text, dup_prefix = generate_hypotheses(left_text_04, right_text_04)
        print(f"  Duplicate prefix: {dup_prefix!r}")
        print(f"  H0 (delete target): {h0_text!r}")
        print(f"  H1 (keep once):     {h1_text!r}")
        print(f"  H2 (keep twice):    {h2_text!r}")

        for fix in cfg["oov_fixes"]:
            h0_text, h1_text, h2_text = h0_text.replace("蓋", "ふた"), h1_text.replace("蓋", "ふた"), h2_text.replace("蓋", "ふた")
        if cfg["oov_fixes"]:
            print(f"  OOV fixes applied: {cfg['oov_fixes']}")
            print(f"  H0 (after fix): {h0_text!r}")
            print(f"  H1 (after fix): {h1_text!r}")
            print(f"  H2 (after fix): {h2_text!r}")

        representations = {}

        ascii_h0, ascii_h1, ascii_h2 = h0_text, h1_text, h2_text
        ascii_h0 = "".join(c for c in ascii_h0 if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))
        ascii_h1 = "".join(c for c in ascii_h1 if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))
        ascii_h2 = "".join(c for c in ascii_h2 if c not in ("?", "！", "。", "、", "「", "」", " ", "\u3000"))
        representations["ascii"] = {"h0": ascii_h0, "h1": ascii_h1, "h2": ascii_h2}

        kanji_h0 = convert_digits_to_kanji(ascii_h0)
        kanji_h1 = convert_digits_to_kanji(ascii_h1)
        kanji_h2 = convert_digits_to_kanji(ascii_h2)
        representations["kanji"] = {"h0": kanji_h0, "h1": kanji_h1, "h2": kanji_h2}

        print(f"  ASCII representations:")
        print(f"    H0: {ascii_h0!r}")
        print(f"    H1: {ascii_h1!r}")
        print(f"    H2: {ascii_h2!r}")
        print(f"  Kanji representations:")
        print(f"    H0: {kanji_h0!r}")
        print(f"    H1: {kanji_h1!r}")
        print(f"    H2: {kanji_h2!r}")

        wav = torch.from_numpy(window_audio).unsqueeze(0)
        t_forward_start = time.time()
        with torch.inference_mode():
            logits = model(wav).logits
        t_forward = time.time() - t_forward_start
        log_probs = F.log_softmax(logits, dim=-1)[0]
        print(f"  Forward pass: {t_forward:.3f}s")
        print(f"  Emissions shape: {log_probs.shape}")

        emission_sha = sha256_tensor(log_probs)
        print(f"  Emission SHA256: {emission_sha}")

        sample_result = {
            "sample_id": cfg["sample_id"],
            "stable_id": cfg["stable_id"],
            "recording": cfg["recording"],
            "human_annotation": cfg["human_annotation"],
            "human_correct_hypothesis": "H1",
            "duplicate_prefix": dup_prefix,
            "oov_fixes_applied": cfg["oov_fixes"],
            "stage_01": {
                "left": {
                    "position": cfg["stage_01_left_pos"],
                    "text": left_text_01,
                    "time_range": [left_time_01["start_seconds"], left_time_01["end_seconds"]],
                },
                "right": {
                    "position": cfg["stage_01_right_pos"],
                    "text": right_text_01,
                    "time_range": [right_time_01["start_seconds"], right_time_01["end_seconds"]],
                },
            },
            "stage_04": {
                "left": {
                    "position": cfg["stage_04_left_pos"],
                    "text": left_text_04,
                    "time_range": [left_time_04["start_seconds"], left_time_04["end_seconds"]],
                },
                "right": {
                    "position": cfg["stage_04_right_pos"],
                    "text": right_text_04,
                    "time_range": [right_time_04["start_seconds"], right_time_04["end_seconds"]],
                },
            },
            "scoring_window": {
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
            "timing": {
                "model_load_seconds": t_model_load,
                "forward_pass_seconds": t_forward,
                "total_sample_seconds": None,
            },
            "representations": {},
            "hypotheses": {
                "h0_text_raw": h0_text,
                "h1_text_raw": h1_text,
                "h2_text_raw": h2_text,
            },
        }

        for rep_name, rep_texts in representations.items():
            print(f"\n  --- Representation: {rep_name} ---")
            rep_result = {}

            all_oov = set()
            for h_name in ["h0", "h1", "h2"]:
                text = rep_texts[h_name]
                ids, oov = text_to_ids_strict(text, dictionary)
                if oov:
                    all_oov.update(oov)
                rep_result[h_name] = {
                    "text": text,
                    "token_ids": ids,
                    "token_count": len(ids),
                    "oov_characters": oov,
                }

            if all_oov:
                print(f"    OOV characters: {all_oov}")
                print(f"    REFUSING comparison for {rep_name}")
                rep_result["refused"] = True
                rep_result["oov_characters"] = list(all_oov)
                sample_result["representations"][rep_name] = rep_result
                continue

            rep_result["refused"] = False

            for h_name in ["h0", "h1", "h2"]:
                ids = rep_result[h_name]["token_ids"]
                log_prob = sequence_log_probability(log_probs, ids, blank_id)
                rep_result[h_name]["log_probability"] = log_prob
                print(f"    {h_name.upper()} log_prob: {log_prob:.6f} (tokens: {rep_result[h_name]['token_count']})")

            h0_lp = rep_result["h0"]["log_probability"]
            h1_lp = rep_result["h1"]["log_probability"]
            h2_lp = rep_result["h2"]["log_probability"]

            delta_12 = h1_lp - h2_lp
            delta_10 = h1_lp - h0_lp

            rep_result["delta_12"] = delta_12
            rep_result["delta_10"] = delta_10

            print(f"    delta_12 (H1-H2): {delta_12:+.6f}")
            print(f"    delta_10 (H1-H0): {delta_10:+.6f}")

            ranking = sorted(
                [("H0", h0_lp), ("H1", h1_lp), ("H2", h2_lp)],
                key=lambda x: x[1],
                reverse=True,
            )
            rep_result["ranking"] = [r[0] for r in ranking]
            rep_result["ranking_log_probs"] = {r[0]: r[1] for r in ranking}

            ties = []
            for i in range(len(ranking) - 1):
                if abs(ranking[i][1] - ranking[i + 1][1]) < 1e-6:
                    ties.append((ranking[i][0], ranking[i + 1][0]))
            rep_result["ties"] = ties
            print(f"    Ranking: {' > '.join(r[0] for r in ranking)}")
            if ties:
                print(f"    Ties: {ties}")

            h1_beats_h2 = h1_lp > h2_lp
            h1_beats_h0 = h1_lp > h0_lp
            h1_tie_h2 = abs(h1_lp - h2_lp) < 1e-6
            h1_tie_h0 = abs(h1_lp - h0_lp) < 1e-6

            rep_result["evaluation"] = {
                "h1_beats_h2": h1_beats_h2,
                "h1_beats_h0": h1_beats_h0,
                "h1_tie_h2": h1_tie_h2,
                "h1_tie_h0": h1_tie_h0,
                "human_correct_is_h1": True,
                "ctc_confirms_human": h1_beats_h2 and not h1_beats_h0 == False,
            }

            print(f"    H1 > H2: {h1_beats_h2} (delta={delta_12:+.6f})")
            print(f"    H1 > H0: {h1_beats_h0} (delta={delta_10:+.6f})")

            sample_result["representations"][rep_name] = rep_result

        t_sample_end = time.time()
        sample_result["timing"]["total_sample_seconds"] = t_sample_end - t_sample_start
        print(f"\n  Total sample time: {t_sample_end - t_sample_start:.3f}s")

        results.append(sample_result)

    payload = {
        "round": 18,
        "version": 2,
        "purpose": "Extended CTC validation on three new samples with human-annotated ground truth (V2 fixes)",
        "method": {
            "model": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "scoring": "torch.nn.functional.ctc_loss with reduction='none', zero_infinity=False",
            "hypothesis_generation": {
                "h0": "left[:-len(dup)] + right[len(dup):]  (delete target duplicate)",
                "h1": "left + right[len(dup):]  (keep once)",
                "h2": "left + right  (keep twice)",
            },
            "audio_coverage": "Stage 01 time range covering both sentences",
            "emission": "Single forward pass per sample, shared by all hypotheses and representations",
            "representations": ["ascii", "kanji"],
            "digit_conversion": {"1": "一", "2": "二"},
            "oov_handling": "蓋→ふた for CTC scoring only (sample 030)",
            "evaluation": {
                "delta_12": "logP(H1) - logP(H2)",
                "delta_10": "logP(H1) - logP(H0)",
                "human_correct": "H1 for all three samples",
                "h0_role": "diagnostic only, not for production deletion",
            },
            "coverage_uncertainty": "Audio window uses Stage 01 time range. Stage 01 and Stage 04 time ranges may differ due to alignment gaps. Coverage of the actual pronunciation within the window is uncertain.",
        },
        "model": {
            "name": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
            "language": "ja",
            "device": "cpu",
            "dictionary_size": len(dictionary),
            "blank_id": blank_id,
        },
        "human_annotations": {
            "030": "digit 1 spoken once, two 01 windows each contain partial pronunciation",
            "101": "digit 2 spoken once, time attribution unknown",
            "102": "digit 1 spoken once, time attribution unknown",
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