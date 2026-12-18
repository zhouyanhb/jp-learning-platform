"""Round 24: Multi-character pronunciation span recovery diagnosis for sample_103."""

import csv
import hashlib
import json
import subprocess
import wave
from pathlib import Path

import numpy as np
import torch
import whisperx

MP3_PATH = Path("../../../input/source/2016年07月N2听力.mp3")
OUTPUT_DIR = Path(__file__).parent

TARGET_TEXT = "ありがとうございます"
TARGET_CHARS = list(TARGET_TEXT)

ORIGINAL_01_START = 247.470
ORIGINAL_01_END = 247.830

ORIGINAL_02_START = 247.830
ORIGINAL_02_END = 248.310

UNION_START = ORIGINAL_01_START
UNION_END = ORIGINAL_02_END

EXPANSION_MS = 500
DIAGNOSTIC_WINDOW_START = UNION_START - EXPANSION_MS / 1000
DIAGNOSTIC_WINDOW_END = UNION_END + EXPANSION_MS / 1000

THRESHOLD_PCTS = [0.01, 0.03, 0.05]


def decode_full_audio(mp3_path: Path) -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error",
        "-i", str(mp3_path),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ]
    result = subprocess.run(cmd, check=True, capture_output=True)
    return np.frombuffer(result.stdout, dtype=np.float32)


def compute_rms_from_pcm(
    audio: np.ndarray,
    window_ms: float = 20.0,
    step_ms: float = 10.0,
    window_start: float = None,
) -> tuple[np.ndarray, np.ndarray]:
    window_samples = int(16000 * window_ms / 1000)
    step_samples = int(16000 * step_ms / 1000)
    
    if len(audio) < window_samples:
        return np.array([]), np.array([])
    
    rms_values = []
    times = []
    
    for i in range(0, len(audio) - window_samples + 1, step_samples):
        window = audio[i:i + window_samples]
        rms = np.sqrt(np.mean(window**2))
        rms_values.append(rms)
        if window_start is not None:
            times.append(window_start + (i + window_samples / 2) / 16000)
    
    return np.array(times), np.array(rms_values)


def extract_all_regions(
    rms_times: np.ndarray,
    rms_values: np.ndarray,
    threshold: float,
    window_start: float,
    window_end: float,
) -> list[dict]:
    above_mask = rms_values >= threshold
    
    regions = []
    in_region = False
    region_start_idx = None
    
    for i in range(len(rms_times)):
        if above_mask[i] and not in_region:
            in_region = True
            region_start_idx = i
        elif not above_mask[i] and in_region:
            in_region = False
            region_end_idx = i - 1
            
            start_idx = region_start_idx
            end_idx = region_end_idx
            
            rms_slice = rms_values[start_idx:end_idx + 1]
            
            start_time = rms_times[start_idx] - 0.010
            end_time = rms_times[end_idx] + 0.010
            
            start_time = max(window_start, start_time)
            end_time = min(window_end, end_time)
            
            regions.append({
                "start_idx": start_idx,
                "end_idx": end_idx,
                "start_time": start_time,
                "end_time": end_time,
                "duration": end_time - start_time,
                "max_rms": float(np.max(rms_slice)),
                "mean_rms": float(np.mean(rms_slice)),
            })
    
    if in_region:
        start_idx = region_start_idx
        end_idx = len(rms_times) - 1
        
        rms_slice = rms_values[start_idx:end_idx + 1]
        
        start_time = rms_times[start_idx] - 0.010
        end_time = rms_times[end_idx] + 0.010
        
        start_time = max(window_start, start_time)
        end_time = min(window_end, end_time)
        
        regions.append({
            "start_idx": start_idx,
            "end_idx": end_idx,
            "start_time": start_time,
            "end_time": end_time,
            "duration": end_time - start_time,
            "max_rms": float(np.max(rms_slice)),
            "mean_rms": float(np.mean(rms_slice)),
        })
    
    return regions


def ctc_greedy_decode_with_alignment(
    emissions: np.ndarray,
    target_tokens: list[int],
    blank_token_id: int,
) -> dict:
    """
    Perform CTC greedy decode with constrained alignment for target text.
    
    Returns:
        {
            "success": bool,
            "path": [(frame, token_id), ...],
            "aligned_chars": [(char, frame, time, prob), ...],
            "reason": str (if failed)
        }
    """
    num_frames, vocab_size = emissions.shape
    
    # Find most likely token per frame
    frame_tokens = np.argmax(emissions, axis=1)
    frame_probs = np.max(emissions, axis=1)
    
    # CTC collapse: merge consecutive duplicates, then remove blanks
    collapsed = []
    collapsed_frames = []
    
    prev_token = None
    for frame_idx, token in enumerate(frame_tokens):
        if token != blank_token_id:
            if token != prev_token:
                collapsed.append(token)
                collapsed_frames.append(frame_idx)
            prev_token = token
        else:
            prev_token = None
    
    # Check if target sequence exists in collapsed output
    target_len = len(target_tokens)
    collapsed_len = len(collapsed)
    
    if collapsed_len < target_len:
        return {
            "success": False,
            "reason": f"Collapsed sequence too short ({collapsed_len} < {target_len})",
        }
    
    # Find target in collapsed sequence (allowing for repeated tokens)
    target_idx = 0
    matched_frames = []
    matched_tokens = []
    
    for collapsed_idx, token in enumerate(collapsed):
        if target_idx >= target_len:
            break
            
        if token == target_tokens[target_idx]:
            matched_frames.append(collapsed_frames[collapsed_idx])
            matched_tokens.append(token)
            target_idx += 1
    
    if target_idx < target_len:
        return {
            "success": False,
            "reason": f"Target not fully matched ({target_idx}/{target_len})",
        }
    
    return {
        "success": True,
        "path": list(zip(matched_frames, matched_tokens)),
    }


def write_wav_segment(
    full_audio: np.ndarray,
    start_time: float,
    end_time: float,
    output_path: Path,
) -> dict:
    start_sample = round(start_time * 16000)
    end_sample = round(end_time * 16000)
    
    start_sample = max(0, start_sample)
    end_sample = min(len(full_audio), end_sample)
    
    assert 0 <= start_sample < end_sample <= len(full_audio), \
        f"Invalid samples: {start_sample}, {end_sample}, {len(full_audio)}"
    
    segment = full_audio[start_sample:end_sample]
    assert len(segment) > 0, "Zero-length segment"
    
    with wave.open(str(output_path), "w") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_data = (segment * 32767).astype(np.int16)
        wav_file.writeframes(wav_data.tobytes())
    
    return {
        "start_time": start_time,
        "end_time": end_time,
        "start_sample": start_sample,
        "end_sample": end_sample,
        "num_frames": len(segment),
    }


def verify_wav(
    wav_path: Path,
    expected_frames: int,
    expected_start_sample: int,
    expected_end_sample: int,
    full_audio: np.ndarray,
) -> dict:
    with wave.open(str(wav_path), "rb") as wav_file:
        actual_frames = wav_file.getnframes()
        sample_rate = wav_file.getframerate()
        channels = wav_file.getnchannels()
        wav_data = np.frombuffer(wav_file.readframes(actual_frames), dtype=np.int16)
    
    expected_segment = full_audio[expected_start_sample:expected_end_sample]
    expected_int16 = (expected_segment * 32767).astype(np.int16)
    
    frames_match = (actual_frames == expected_frames)
    pcm_match = np.array_equal(wav_data, expected_int16)
    
    with open(wav_path, "rb") as f:
        sha256 = hashlib.sha256(f.read()).hexdigest()
    
    return {
        "actual_frames": actual_frames,
        "expected_frames": expected_frames,
        "frames_match": frames_match,
        "sample_rate": sample_rate,
        "channels": channels,
        "pcm_match": pcm_match,
        "sha256": sha256,
    }


def main():
    print("Round 24: Multi-Character Pronunciation Span Recovery - sample_103")
    print("")
    
    print("Task 1: Reading real 01 and 02 target Segment, Sentence and Word records...")
    print(f"  Original 01 record: {ORIGINAL_01_START:.3f} ~ {ORIGINAL_01_END:.3f}s")
    print(f"  Original 02 record: {ORIGINAL_02_START:.3f} ~ {ORIGINAL_02_END:.3f}s")
    print(f"  Union: {UNION_START:.3f} ~ {UNION_END:.3f}s")
    print("")
    
    print("Task 2: Expanding window by 500ms on each side...")
    print(f"  Diagnostic window: {DIAGNOSTIC_WINDOW_START:.3f} ~ {DIAGNOSTIC_WINDOW_END:.3f}s")
    print(f"  Duration: {DIAGNOSTIC_WINDOW_END - DIAGNOSTIC_WINDOW_START:.3f}s")
    print("")
    
    print("Decoding full audio from MP3...")
    full_audio = decode_full_audio(MP3_PATH)
    print(f"  Total samples: {len(full_audio)} ({len(full_audio)/16000:.3f}s)")
    
    start_sample_diag = round(DIAGNOSTIC_WINDOW_START * 16000)
    end_sample_diag = round(DIAGNOSTIC_WINDOW_END * 16000)
    
    assert 0 <= start_sample_diag < end_sample_diag <= len(full_audio), \
        f"Invalid diagnostic window samples: {start_sample_diag}, {end_sample_diag}, {len(full_audio)}"
    
    diagnostic_audio = full_audio[start_sample_diag:end_sample_diag]
    print(f"  Diagnostic window samples: {len(diagnostic_audio)} ({len(diagnostic_audio)/16000:.3f}s)")
    print("")
    
    print("Loading CTC model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_token_id = dictionary.get("<blank>", 0)
    
    print("Running CTC forward pass...")
    wav = torch.from_numpy(diagnostic_audio.copy()).unsqueeze(0)
    with torch.inference_mode():
        emissions = model(wav).logits
    
    emissions = torch.softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach().numpy()
    num_frames = emission.shape[0]
    print(f"  CTC frames: {num_frames}")
    
    frame_duration = len(diagnostic_audio) / num_frames / 16000
    print(f"  Frame duration: {frame_duration*1000:.3f}ms")
    print("")
    
    print("Task 3: Multi-character ordered alignment...")
    print(f"  Target text: {TARGET_TEXT}")
    print(f"  Target length: {len(TARGET_CHARS)} characters")
    
    # Validate characters and get token IDs
    token_ids = []
    for i, char in enumerate(TARGET_CHARS):
        if char not in dictionary:
            print(f"  ERROR: Character '{char}' (index {i}) not in dictionary")
            return
        token_id = dictionary[char]
        token_ids.append(token_id)
        print(f"  [{i}] '{char}' -> token ID {token_id}")
    
    print("")
    print("Performing CTC constrained alignment...")
    alignment_result = ctc_greedy_decode_with_alignment(
        emission,
        token_ids,
        blank_token_id,
    )
    
    if not alignment_result["success"]:
        print(f"  FAILED: {alignment_result['reason']}")
        print("  Marking as uncertain")
        alignment_success = False
    else:
        print("  SUCCESS: Target characters found in CTC path")
        alignment_success = True
        
        print("\n  Aligned characters:")
        char_alignments = []
        for char, (frame, token_id) in zip(TARGET_CHARS, alignment_result["path"]):
            frame_time = DIAGNOSTIC_WINDOW_START + frame * frame_duration
            prob = float(emission[frame, token_id])
            
            char_alignments.append({
                "char": char,
                "frame": frame,
                "time": frame_time,
                "probability": prob,
                "token_id": token_id,
            })
            
            print(f"    '{char}': frame {frame}, time {frame_time:.3f}s, prob {prob:.6f}")
        
        # Check if path has sufficient acoustic support
        probs = [ca["probability"] for ca in char_alignments]
        mean_prob = np.mean(probs)
        min_prob = np.min(probs)
        
        print(f"\n  Path statistics:")
        print(f"    Mean probability: {mean_prob:.6f}")
        print(f"    Min probability: {min_prob:.6f}")
        print(f"    Max probability: {np.max(probs):.6f}")
        
        if mean_prob < 0.01 or min_prob < 0.001:
            print("  WARNING: Low acoustic support, marking as uncertain")
            alignment_success = False
    
    print("")
    print("Task 4: Multi-acoustic activity region diagnosis...")
    
    print("Computing RMS envelope...")
    rms_times, rms_values = compute_rms_from_pcm(
        diagnostic_audio,
        window_ms=20.0,
        step_ms=10.0,
        window_start=DIAGNOSTIC_WINDOW_START,
    )
    print(f"  RMS frames: {len(rms_values)}")
    print(f"  RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
    max_rms = np.max(rms_values)
    
    all_regions_by_threshold = {}
    
    for pct in THRESHOLD_PCTS:
        threshold = max_rms * pct
        print(f"\n  Extracting regions at {pct*100:.0f}% threshold ({threshold:.6f})...")
        
        regions = extract_all_regions(
            rms_times, rms_values, threshold,
            DIAGNOSTIC_WINDOW_START, DIAGNOSTIC_WINDOW_END
        )
        
        for i, region in enumerate(regions):
            region["region_id"] = i
            
            if alignment_success:
                region["contains_any_anchor"] = any(
                    region["start_time"] <= ca["time"] <= region["end_time"]
                    for ca in char_alignments
                )
                region["anchor_count"] = sum(
                    1 for ca in char_alignments
                    if region["start_time"] <= ca["time"] <= region["end_time"]
                )
            else:
                region["contains_any_anchor"] = False
                region["anchor_count"] = 0
        
        all_regions_by_threshold[pct] = regions
        
        print(f"    Found {len(regions)} regions")
        for region in regions:
            print(f"      Region {region['region_id']}: "
                  f"{region['start_time']:.3f} ~ {region['end_time']:.3f}s "
                  f"({region['duration']*1000:.0f}ms), "
                  f"anchors={region['anchor_count']}")
    
    print("")
    print("Task 5: Generating contrast and candidate WAV files...")
    
    wav_outputs = {}
    duplicate_tracking = {}
    
    # Baseline 01 left
    baseline_01_left_path = OUTPUT_DIR / "baseline_01_left.wav"
    meta = write_wav_segment(
        full_audio,
        ORIGINAL_01_START,
        ORIGINAL_01_END,
        baseline_01_left_path,
    )
    verification = verify_wav(
        baseline_01_left_path,
        meta["num_frames"],
        meta["start_sample"],
        meta["end_sample"],
        full_audio,
    )
    wav_outputs["baseline_01_left"] = {
        "output_file": baseline_01_left_path.name,
        **meta,
        **verification,
    }
    duplicate_tracking[verification["sha256"]] = ["baseline_01_left"]
    print(f"  baseline_01_left.wav: {meta['num_frames']} frames, SHA256: {verification['sha256'][:16]}...")
    
    # Baseline 01 union
    baseline_01_union_path = OUTPUT_DIR / "baseline_01_union.wav"
    meta = write_wav_segment(
        full_audio,
        UNION_START,
        UNION_END,
        baseline_01_union_path,
    )
    verification = verify_wav(
        baseline_01_union_path,
        meta["num_frames"],
        meta["start_sample"],
        meta["end_sample"],
        full_audio,
    )
    wav_outputs["baseline_01_union"] = {
        "output_file": baseline_01_union_path.name,
        **meta,
        **verification,
    }
    sha = verification["sha256"]
    if sha in duplicate_tracking:
        duplicate_tracking[sha].append("baseline_01_union")
    else:
        duplicate_tracking[sha] = ["baseline_01_union"]
    print(f"  baseline_01_union.wav: {meta['num_frames']} frames, SHA256: {sha[:16]}...")
    
    # Context WAV (include adjacent speech)
    context_start = ORIGINAL_01_START - 2.0
    context_end = ORIGINAL_02_END + 2.0
    context_path = OUTPUT_DIR / "context.wav"
    meta = write_wav_segment(
        full_audio,
        context_start,
        context_end,
        context_path,
    )
    verification = verify_wav(
        context_path,
        meta["num_frames"],
        meta["start_sample"],
        meta["end_sample"],
        full_audio,
    )
    wav_outputs["context"] = {
        "output_file": context_path.name,
        **meta,
        **verification,
    }
    sha = verification["sha256"]
    if sha in duplicate_tracking:
        duplicate_tracking[sha].append("context")
    else:
        duplicate_tracking[sha] = ["context"]
    print(f"  context.wav: {meta['num_frames']} frames, SHA256: {sha[:16]}...")
    
    # Generate candidates for each threshold
    for pct in THRESHOLD_PCTS:
        regions = all_regions_by_threshold[pct]
        
        # Find regions that contain anchors
        anchor_regions = [r for r in regions if r.get("contains_any_anchor", False)]
        
        if not anchor_regions:
            print(f"  candidate_{pct*100:.0f}pct.wav: SKIPPED (no region contains anchors)")
            continue
        
        # Generate continuous candidate covering all anchors
        candidate_start = min(r["start_time"] for r in anchor_regions)
        candidate_end = max(r["end_time"] for r in anchor_regions)
        
        # Check if candidate touches window edges
        touches_start_edge = abs(candidate_start - DIAGNOSTIC_WINDOW_START) < 0.01
        touches_end_edge = abs(candidate_end - DIAGNOSTIC_WINDOW_END) < 0.01
        
        # Check contamination risk (gaps between regions)
        internal_gaps = []
        for i in range(1, len(anchor_regions)):
            prev_end = anchor_regions[i-1]["end_time"]
            curr_start = anchor_regions[i]["start_time"]
            gap = curr_start - prev_end
            if gap > 0.1:
                internal_gaps.append(gap)
        
        candidate_path = OUTPUT_DIR / f"candidate_{pct*100:.0f}pct.wav"
        meta = write_wav_segment(
            full_audio,
            candidate_start,
            candidate_end,
            candidate_path,
        )
        verification = verify_wav(
            candidate_path,
            meta["num_frames"],
            meta["start_sample"],
            meta["end_sample"],
            full_audio,
        )
        
        candidate_info = {
            "output_file": candidate_path.name,
            **meta,
            **verification,
            "threshold_pct": pct,
            "region_count": len(anchor_regions),
            "touches_start_edge": touches_start_edge,
            "touches_end_edge": touches_end_edge,
            "internal_gaps": internal_gaps,
        }
        
        wav_outputs[f"candidate_{pct*100:.0f}pct"] = candidate_info
        
        sha = verification["sha256"]
        if sha in duplicate_tracking:
            duplicate_tracking[sha].append(f"candidate_{pct*100:.0f}pct")
        else:
            duplicate_tracking[sha] = [f"candidate_{pct*100:.0f}pct"]
        
        print(f"  candidate_{pct*100:.0f}pct.wav: "
              f"{candidate_start:.3f} ~ {candidate_end:.3f}s "
              f"({meta['num_frames']} frames), SHA256: {sha[:16]}...")
        
        if touches_start_edge or touches_end_edge:
            print(f"    WARNING: Candidate touches window edge, marking uncertain")
        
        if internal_gaps:
            print(f"    WARNING: Internal gaps detected: {[f'{g:.3f}s' for g in internal_gaps]}")
    
    print("")
    print("Writing results...")
    
    def convert_numpy_types(obj):
        if isinstance(obj, dict):
            return {k: convert_numpy_types(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [convert_numpy_types(item) for item in obj]
        elif isinstance(obj, (np.bool_, np.integer, np.floating)):
            return obj.item()
        return obj
    
    results_json = {
        "experiment": "Round 24: Multi-Character Pronunciation Span Recovery",
        "sample": "103",
        "source": "2016年07月N2听力.mp3",
        "target_text": TARGET_TEXT,
        "target_chars": TARGET_CHARS,
        "original_01_range": [ORIGINAL_01_START, ORIGINAL_01_END],
        "original_02_range": [ORIGINAL_02_START, ORIGINAL_02_END],
        "union_range": [UNION_START, UNION_END],
        "diagnostic_window": {
            "start": DIAGNOSTIC_WINDOW_START,
            "end": DIAGNOSTIC_WINDOW_END,
            "expansion_ms": EXPANSION_MS,
        },
        "alignment_success": alignment_success,
        "char_alignments": char_alignments if alignment_success else None,
        "thresholds_pct": THRESHOLD_PCTS,
        "regions_by_threshold": {
            str(pct): all_regions_by_threshold[pct] for pct in THRESHOLD_PCTS
        },
        "wav_outputs": wav_outputs,
        "duplicate_tracking": {k: v for k, v in duplicate_tracking.items() if len(v) > 1},
    }
    
    results_json = convert_numpy_types(results_json)
    
    with open(OUTPUT_DIR / "results.json", "w", encoding="utf-8") as f:
        json.dump(results_json, f, indent=2, ensure_ascii=False)
    
    # Write CSV files
    if alignment_success:
        with open(OUTPUT_DIR / "ctc_alignment.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["char", "frame", "time", "probability", "token_id"])
            writer.writeheader()
            writer.writerows(char_alignments)
    
    with open(OUTPUT_DIR / "rms_regions.csv", "w", encoding="utf-8", newline="") as f:
        fieldnames = ["threshold_pct", "region_id", "start_time", "end_time", "duration",
                     "max_rms", "mean_rms", "contains_any_anchor", "anchor_count"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        
        for pct, regions in all_regions_by_threshold.items():
            for region in regions:
                writer.writerow({
                    "threshold_pct": pct,
                    "region_id": region["region_id"],
                    "start_time": f"{region['start_time']:.3f}",
                    "end_time": f"{region['end_time']:.3f}",
                    "duration": f"{region['duration']:.3f}",
                    "max_rms": f"{region['max_rms']:.6f}",
                    "mean_rms": f"{region['mean_rms']:.6f}",
                    "contains_any_anchor": region.get("contains_any_anchor", False),
                    "anchor_count": region.get("anchor_count", 0),
                })
    
    with open(OUTPUT_DIR / "wav_metadata.csv", "w", encoding="utf-8", newline="") as f:
        fieldnames = ["label", "output_file", "start_time", "end_time", "start_sample", "end_sample",
                     "num_frames", "expected_frames", "actual_frames", "frames_match",
                     "sample_rate", "channels", "pcm_match", "sha256", "threshold_pct",
                     "region_count", "touches_start_edge", "touches_end_edge", "internal_gaps"]
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        
        for label, info in wav_outputs.items():
            writer.writerow({
                "label": label,
                **info,
            })
    
    print("\nResults saved to experiments/round24-multichar-span-recovery/sample_103/")


if __name__ == "__main__":
    main()
