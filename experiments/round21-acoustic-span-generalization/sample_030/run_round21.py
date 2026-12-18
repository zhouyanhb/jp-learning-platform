"""Round 21: Acoustic span generalization validation for sample_030."""

import csv
import hashlib
import subprocess
import wave
from pathlib import Path

import numpy as np
import torch
import whisperx

MP3_PATH = Path("../../../input/source/2015年12月N2听力.mp3")
OUTPUT_DIR = Path(__file__).parent

ORIGINAL_01_UNION_START = 1909.040
ORIGINAL_01_UNION_END = 1909.520
EXPANSION_MS = 500
DIAGNOSTIC_WINDOW_START = ORIGINAL_01_UNION_START - EXPANSION_MS / 1000
DIAGNOSTIC_WINDOW_END = ORIGINAL_01_UNION_END + EXPANSION_MS / 1000

ORIGINAL_02_START = 1909.229
ORIGINAL_02_END = 1909.251

TARGET_CHARS = ["1", "一", "い", "ち"]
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


def find_continuous_region(
    rms_times: np.ndarray,
    rms_values: np.ndarray,
    threshold: float,
    anchor_time: float,
    window_start: float,
    window_end: float,
) -> dict:
    above_mask = rms_values >= threshold
    
    anchor_idx = np.argmin(np.abs(rms_times - anchor_time))
    anchor_above = above_mask[anchor_idx]
    
    if not anchor_above:
        return {
            "valid": False,
            "reason": "anchor not in active region",
            "start_idx": None,
            "end_idx": None,
        }
    
    start_idx = anchor_idx
    while start_idx > 0 and above_mask[start_idx - 1]:
        start_idx -= 1
    
    end_idx = anchor_idx
    while end_idx < len(rms_values) - 1 and above_mask[end_idx + 1]:
        end_idx += 1
    
    touches_start_edge = (start_idx == 0)
    touches_end_edge = (end_idx == len(rms_values) - 1)
    
    start_time = rms_times[start_idx] - 0.010
    end_time = rms_times[end_idx] + 0.010
    
    start_time = max(window_start, start_time)
    end_time = min(window_end, end_time)
    
    return {
        "valid": True,
        "reason": None,
        "start_idx": start_idx,
        "end_idx": end_idx,
        "start_time": start_time,
        "end_time": end_time,
        "duration": end_time - start_time,
        "contains_anchor": True,
        "touches_start_edge": touches_start_edge,
        "touches_end_edge": touches_end_edge,
        "rms_at_threshold": threshold,
        "max_rms_in_region": np.max(rms_values[start_idx:end_idx + 1]),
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
    
    segment = full_audio[start_sample:end_sample]
    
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
    print("Round 21: Acoustic Span Generalization for sample_030")
    print(f"Diagnostic window: {DIAGNOSTIC_WINDOW_START:.3f} ~ {DIAGNOSTIC_WINDOW_END:.3f}s")
    print(f"Expansion: {EXPANSION_MS}ms on each side")
    print("")
    
    print("Loading CTC model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    
    print("Decoding full audio from MP3...")
    full_audio = decode_full_audio(MP3_PATH)
    print(f"  Total samples: {len(full_audio)} ({len(full_audio)/16000:.3f}s)")
    
    start_sample_diag = round(DIAGNOSTIC_WINDOW_START * 16000)
    end_sample_diag = round(DIAGNOSTIC_WINDOW_END * 16000)
    
    assert 0 <= start_sample_diag < end_sample_diag <= len(full_audio), \
        f"Invalid diagnostic window samples: {start_sample_diag}, {end_sample_diag}, {len(full_audio)}"
    
    diagnostic_audio = full_audio[start_sample_diag:end_sample_diag]
    print(f"  Diagnostic window samples: {len(diagnostic_audio)} ({len(diagnostic_audio)/16000:.3f}s)")
    
    print("\nRunning CTC forward pass...")
    wav = torch.from_numpy(diagnostic_audio.copy()).unsqueeze(0)
    with torch.inference_mode():
        emissions = model(wav).logits
    
    emissions = torch.softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach().numpy()
    num_frames = emission.shape[0]
    print(f"  CTC frames: {num_frames}")
    
    frame_duration = len(diagnostic_audio) / num_frames / 16000
    print(f"  Frame duration: {frame_duration*1000:.3f}ms")
    
    print("\nExtracting per-frame probabilities for target characters...")
    char_data = {}
    for char in TARGET_CHARS:
        if char not in dictionary:
            print(f"  Warning: character '{char}' not in dictionary")
            continue
        
        token_id = dictionary[char]
        probs = emission[:, token_id]
        
        peak_frame = int(np.argmax(probs))
        peak_prob = float(probs[peak_frame])
        peak_time = DIAGNOSTIC_WINDOW_START + peak_frame * frame_duration
        
        mean_prob = float(np.mean(probs))
        max_prob = float(np.max(probs))
        
        char_data[char] = {
            "token_id": token_id,
            "peak_frame": peak_frame,
            "peak_prob": peak_prob,
            "peak_time": peak_time,
            "mean_prob": mean_prob,
            "max_prob": max_prob,
            "probs": probs,
        }
        
        print(f"\n  Character '{char}':")
        print(f"    Token ID: {token_id}")
        print(f"    Peak frame: {peak_frame}, probability: {peak_prob:.6f}")
        print(f"    Peak time: {peak_time:.3f}s")
        print(f"    Mean probability: {mean_prob:.6f}")
    
    print("\nComputing RMS envelope from diagnostic window PCM...")
    rms_times, rms_values = compute_rms_from_pcm(
        diagnostic_audio,
        window_ms=20.0,
        step_ms=10.0,
        window_start=DIAGNOSTIC_WINDOW_START,
    )
    print(f"  RMS frames: {len(rms_values)}")
    print(f"  RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
    assert len(rms_times) == len(rms_values), "RMS times and values length mismatch"
    assert np.all(np.diff(rms_times) > 0), "RMS times not monotonically increasing"
    assert rms_times[0] >= DIAGNOSTIC_WINDOW_START, "RMS times start before window"
    assert rms_times[-1] <= DIAGNOSTIC_WINDOW_END, "RMS times end after window"
    
    anchor_char = char_data.get("一")
    if anchor_char is None:
        print("ERROR: '一' not found in CTC results")
        return
    
    anchor_time = anchor_char["peak_time"]
    anchor_frame = anchor_char["peak_frame"]
    anchor_prob = anchor_char["peak_prob"]
    
    print(f"\nCTC Anchor (一):")
    print(f"  Frame: {anchor_frame}")
    print(f"  Time: {anchor_time:.3f}s")
    print(f"  Probability: {anchor_prob:.6f}")
    
    max_rms = np.max(rms_values)
    
    print("\nSearching continuous regions at different thresholds...")
    regions = []
    
    for pct in THRESHOLD_PCTS:
        threshold = max_rms * pct
        print(f"\n  Threshold: {pct*100:.0f}% of max RMS = {threshold:.6f}")
        
        region = find_continuous_region(
            rms_times, rms_values, threshold, anchor_time,
            DIAGNOSTIC_WINDOW_START, DIAGNOSTIC_WINDOW_END
        )
        regions.append(region)
        
        if not region["valid"]:
            print(f"    INVALID: {region['reason']}")
        else:
            print(f"    Start: {region['start_time']:.3f}s")
            print(f"    End: {region['end_time']:.3f}s")
            print(f"    Duration: {region['duration']:.3f}s")
            print(f"    Max RMS in region: {region['max_rms_in_region']:.6f}")
            print(f"    Contains anchor: {region['contains_anchor']}")
            print(f"    Touches start edge: {region['touches_start_edge']}")
            print(f"    Touches end edge: {region['touches_end_edge']}")
    
    print("\nComparing region boundaries across thresholds...")
    for i in range(1, len(regions)):
        prev = regions[i - 1]
        curr = regions[i]
        if prev["valid"] and curr["valid"]:
            start_diff = curr["start_time"] - prev["start_time"]
            end_diff = curr["end_time"] - prev["end_time"]
            print(f"  Threshold {i} vs {i-1}: start diff {start_diff:+.3f}s, end diff {end_diff:+.3f}s")
    
    print("\nExporting baseline and candidate WAV segments...")
    wav_metadata = []
    
    baseline_02_path = OUTPUT_DIR / "baseline_02.wav"
    meta_02 = write_wav_segment(
        full_audio,
        ORIGINAL_02_START,
        ORIGINAL_02_END,
        baseline_02_path,
    )
    
    assert 0 <= meta_02["start_sample"] < meta_02["end_sample"] <= len(full_audio), \
        f"Invalid baseline_02 samples: {meta_02['start_sample']}, {meta_02['end_sample']}, {len(full_audio)}"
    assert meta_02["num_frames"] > 0, "baseline_02 has zero frames"
    
    verify_02 = verify_wav(
        baseline_02_path,
        meta_02["num_frames"],
        meta_02["start_sample"],
        meta_02["end_sample"],
        full_audio,
    )
    wav_metadata.append({
        "label": "baseline_02",
        **meta_02,
        **verify_02,
    })
    print(f"  baseline_02.wav:")
    print(f"    Time: {meta_02['start_time']:.3f}s ~ {meta_02['end_time']:.3f}s")
    print(f"    Samples: {meta_02['start_sample']} ~ {meta_02['end_sample']}")
    print(f"    Frames: {meta_02['num_frames']}")
    print(f"    SHA256: {verify_02['sha256'][:16]}...")
    
    baseline_01_union_path = OUTPUT_DIR / "baseline_01_union.wav"
    meta_union = write_wav_segment(
        full_audio,
        ORIGINAL_01_UNION_START,
        ORIGINAL_01_UNION_END,
        baseline_01_union_path,
    )
    
    assert 0 <= meta_union["start_sample"] < meta_union["end_sample"] <= len(full_audio), \
        f"Invalid baseline_01_union samples: {meta_union['start_sample']}, {meta_union['end_sample']}, {len(full_audio)}"
    assert meta_union["num_frames"] > 0, "baseline_01_union has zero frames"
    
    verify_union = verify_wav(
        baseline_01_union_path,
        meta_union["num_frames"],
        meta_union["start_sample"],
        meta_union["end_sample"],
        full_audio,
    )
    wav_metadata.append({
        "label": "baseline_01_union",
        **meta_union,
        **verify_union,
    })
    print(f"  baseline_01_union.wav:")
    print(f"    Time: {meta_union['start_time']:.3f}s ~ {meta_union['end_time']:.3f}s")
    print(f"    Samples: {meta_union['start_sample']} ~ {meta_union['end_sample']}")
    print(f"    Frames: {meta_union['num_frames']}")
    print(f"    SHA256: {verify_union['sha256'][:16]}...")
    
    for pct, region in zip(THRESHOLD_PCTS, regions):
        if not region["valid"]:
            continue
        
        output_name = f"candidate_{pct*100:.0f}pct.wav"
        output_path = OUTPUT_DIR / output_name
        
        meta = write_wav_segment(
            full_audio,
            region["start_time"],
            region["end_time"],
            output_path,
        )
        
        assert 0 <= meta["start_sample"] < meta["end_sample"] <= len(full_audio), \
            f"Invalid {output_name} samples: {meta['start_sample']}, {meta['end_sample']}, {len(full_audio)}"
        assert meta["num_frames"] > 0, f"{output_name} has zero frames"
        
        verification = verify_wav(
            output_path,
            meta["num_frames"],
            meta["start_sample"],
            meta["end_sample"],
            full_audio,
        )
        
        wav_metadata.append({
            "label": f"candidate_{pct*100:.0f}pct",
            **meta,
            **verification,
        })
        
        print(f"  {output_name}:")
        print(f"    Time: {meta['start_time']:.3f}s ~ {meta['end_time']:.3f}s")
        print(f"    Samples: {meta['start_sample']} ~ {meta['end_sample']}")
        print(f"    Frames: {meta['num_frames']}")
        print(f"    Verification: frames_match={verification['frames_match']}, "
              f"pcm_match={verification['pcm_match']}")
        print(f"    SHA256: {verification['sha256'][:16]}...")
    
    print("\nWriting results...")
    
    result_lines = []
    result_lines.append("Round 21: Acoustic Span Generalization - sample_030")
    result_lines.append("")
    result_lines.append(f"Source: 2015年12月N2听力.mp3")
    result_lines.append(f"Position: 332")
    result_lines.append("")
    result_lines.append("Original 01 Word Ranges:")
    result_lines.append(f"  First '1': 1909.040 ~ 1909.440")
    result_lines.append(f"  Second '1': 1909.440 ~ 1909.520")
    result_lines.append(f"  Union: {ORIGINAL_01_UNION_START:.3f} ~ {ORIGINAL_01_UNION_END:.3f}s")
    result_lines.append("")
    result_lines.append(f"Aligned 02 Range:")
    result_lines.append(f"  {ORIGINAL_02_START:.3f} ~ {ORIGINAL_02_END:.3f}s")
    result_lines.append("")
    result_lines.append(f"Diagnostic Window (±{EXPANSION_MS}ms):")
    result_lines.append(f"  {DIAGNOSTIC_WINDOW_START:.3f} ~ {DIAGNOSTIC_WINDOW_END:.3f}s")
    result_lines.append(f"  Duration: {DIAGNOSTIC_WINDOW_END - DIAGNOSTIC_WINDOW_START:.3f}s")
    result_lines.append("")
    result_lines.append("CTC Results:")
    for char, data in char_data.items():
        result_lines.append(f"\n  Character '{char}':")
        result_lines.append(f"    Peak frame: {data['peak_frame']}")
        result_lines.append(f"    Peak time: {data['peak_time']:.3f}s")
        result_lines.append(f"    Peak probability: {data['peak_prob']:.6f}")
        result_lines.append(f"    Mean probability: {data['mean_prob']:.6f}")
    result_lines.append("")
    result_lines.append("RMS Analysis:")
    result_lines.append(f"  Frames: {len(rms_values)}")
    result_lines.append(f"  Range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    result_lines.append(f"  Max RMS: {max_rms:.6f}")
    result_lines.append("")
    result_lines.append("CTC Anchor (一):")
    result_lines.append(f"  Frame: {anchor_frame}")
    result_lines.append(f"  Time: {anchor_time:.3f}s")
    result_lines.append(f"  Probability: {anchor_prob:.6f}")
    result_lines.append("")
    result_lines.append("Candidate Regions:")
    
    for pct, region in zip(THRESHOLD_PCTS, regions):
        result_lines.append(f"\n  Threshold {pct*100:.0f}% of max RMS:")
        if not region["valid"]:
            result_lines.append(f"    INVALID: {region['reason']}")
        else:
            result_lines.append(f"    RMS threshold: {region['rms_at_threshold']:.6f}")
            result_lines.append(f"    Start time: {region['start_time']:.3f}s")
            result_lines.append(f"    End time: {region['end_time']:.3f}s")
            result_lines.append(f"    Duration: {region['duration']:.3f}s")
            result_lines.append(f"    Start sample: {round(region['start_time'] * 16000)}")
            result_lines.append(f"    End sample: {round(region['end_time'] * 16000)}")
            result_lines.append(f"    Max RMS in region: {region['max_rms_in_region']:.6f}")
            result_lines.append(f"    Contains anchor: {region['contains_anchor']}")
            result_lines.append(f"    Touches start edge: {region['touches_start_edge']}")
            result_lines.append(f"    Touches end edge: {region['touches_end_edge']}")
    
    result_lines.append("\nBoundary Differences Between Adjacent Thresholds:")
    for i in range(1, len(regions)):
        prev = regions[i - 1]
        curr = regions[i]
        if prev["valid"] and curr["valid"]:
            start_diff = curr["start_time"] - prev["start_time"]
            end_diff = curr["end_time"] - prev["end_time"]
            result_lines.append(f"  {THRESHOLD_PCTS[i]*100:.0f}% vs {THRESHOLD_PCTS[i-1]*100:.0f}%: "
                              f"start {start_diff:+.3f}s, end {end_diff:+.3f}s")
    
    result_lines.append("\nExported WAV Files:")
    for meta in wav_metadata:
        result_lines.append(f"  {meta['label']}:")
        result_lines.append(f"    Time: {meta['start_time']:.3f}s ~ {meta['end_time']:.3f}s")
        result_lines.append(f"    Samples: {meta['start_sample']} ~ {meta['end_sample']}")
        result_lines.append(f"    Frames: {meta['num_frames']}")
        result_lines.append(f"    Sample rate: {meta['sample_rate']} Hz")
        result_lines.append(f"    Channels: {meta['channels']}")
        result_lines.append(f"    Frames match: {meta['frames_match']}")
        result_lines.append(f"    PCM match: {meta['pcm_match']}")
        result_lines.append(f"    SHA256: {meta['sha256']}")
    
    with open(OUTPUT_DIR / "results.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(result_lines))
    
    csv_rows = []
    for char, data in char_data.items():
        for frame_idx, prob in enumerate(data["probs"]):
            frame_time = DIAGNOSTIC_WINDOW_START + frame_idx * frame_duration
            csv_rows.append({
                "char": char,
                "frame": frame_idx,
                "time": frame_time,
                "probability": prob,
            })
    
    with open(OUTPUT_DIR / "ctc_probs.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["char", "frame", "time", "probability"])
        writer.writeheader()
        writer.writerows(csv_rows)
    
    with open(OUTPUT_DIR / "rms_envelope.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time", "rms"])
        for t, rms in zip(rms_times, rms_values):
            writer.writerow([f"{t:.6f}", f"{rms:.8f}"])
    
    with open(OUTPUT_DIR / "wav_metadata.csv", "w", encoding="utf-8", newline="") as f:
        fieldnames = ["label", "start_time", "end_time", "start_sample", "end_sample",
                      "num_frames", "expected_frames", "actual_frames", "frames_match",
                      "sample_rate", "channels", "pcm_match", "sha256"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(wav_metadata)
    
    print("\nResults saved to experiments/round21-acoustic-span-generalization/sample_030/")


if __name__ == "__main__":
    main()