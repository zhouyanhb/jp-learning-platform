"""Round 19B V2: Fixed acoustic region recovery with global sample points and RMS window boundaries."""

import csv
import hashlib
import subprocess
import wave
from pathlib import Path

import numpy as np

CTC_PROBS_CSV = Path("../round19-single-span-probe/ctc_probs.csv")
RMS_ENVELOPE_CSV = Path("../round19-single-span-probe/rms_envelope.csv")
MP3_PATH = Path("../../input/source/2014年12月N2听力.mp3")
OUTPUT_DIR = Path(__file__).parent

THRESHOLD_PCTS = [0.01, 0.03, 0.05]
DIAGNOSTIC_WINDOW_START = 1740.500
DIAGNOSTIC_WINDOW_END = 1741.440


def read_ctc_probs(csv_path: Path) -> dict:
    chars = {}
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            char = row["char"]
            if char not in chars:
                chars[char] = []
            chars[char].append({
                "frame": int(row["frame"]),
                "time": float(row["time"]),
                "probability": float(row["probability"]),
            })
    return chars


def read_rms_envelope(csv_path: Path) -> tuple[np.ndarray, np.ndarray]:
    times = []
    rms_values = []
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            times.append(float(row["time"]))
            rms_values.append(float(row["rms"]))
    return np.array(times), np.array(rms_values)


def find_continuous_region(
    rms_times: np.ndarray,
    rms_values: np.ndarray,
    threshold: float,
    anchor_time: float,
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
    
    start_time = max(DIAGNOSTIC_WINDOW_START, start_time)
    end_time = min(DIAGNOSTIC_WINDOW_END, end_time)
    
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
    
    return np.array(rms_values), np.array(times)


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
    print("Reading CTC probabilities...")
    ctc_chars = read_ctc_probs(CTC_PROBS_CSV)
    
    print("Finding '二' maximum probability frame...")
    er_frame_data = ctc_chars["二"]
    max_prob_entry = max(er_frame_data, key=lambda x: x["probability"])
    anchor_time = max_prob_entry["time"]
    anchor_frame = max_prob_entry["frame"]
    anchor_prob = max_prob_entry["probability"]
    
    print(f"  Anchor: frame {anchor_frame}, time {anchor_time:.3f}s, probability {anchor_prob:.6f}")
    
    print("Reading RMS envelope from CSV...")
    rms_times, rms_values = read_rms_envelope(RMS_ENVELOPE_CSV)
    print(f"  CSV RMS frames: {len(rms_values)}")
    print(f"  CSV RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
    print("\nDecoding full audio from MP3...")
    full_audio = decode_full_audio(MP3_PATH)
    print(f"  Total samples: {len(full_audio)} ({len(full_audio)/16000:.3f}s)")
    
    start_sample_diag = round(DIAGNOSTIC_WINDOW_START * 16000)
    end_sample_diag = round(DIAGNOSTIC_WINDOW_END * 16000)
    diagnostic_audio = full_audio[start_sample_diag:end_sample_diag]
    
    print("\nRecomputing RMS from diagnostic window PCM...")
    recomputed_rms, recomputed_times = compute_rms_from_pcm(
        diagnostic_audio,
        window_ms=20.0,
        step_ms=10.0,
        window_start=DIAGNOSTIC_WINDOW_START,
    )
    print(f"  Recomputed RMS frames: {len(recomputed_rms)}")
    print(f"  Recomputed RMS range: {recomputed_rms.min():.6f} ~ {recomputed_rms.max():.6f}")
    
    rms_diff = np.abs(rms_values - recomputed_rms)
    max_diff = np.max(rms_diff)
    mean_diff = np.mean(rms_diff)
    
    print(f"  RMS difference (CSV vs recomputed):")
    print(f"    Max difference: {max_diff:.8f}")
    print(f"    Mean difference: {mean_diff:.8f}")
    print(f"    Frames with difference > 1e-6: {np.sum(rms_diff > 1e-6)}")
    
    max_rms = np.max(rms_values)
    
    print("\nSearching continuous regions at different thresholds...")
    regions = []
    
    for pct in THRESHOLD_PCTS:
        threshold = max_rms * pct
        print(f"\n  Threshold: {pct*100:.0f}% of max RMS = {threshold:.6f}")
        
        region = find_continuous_region(rms_times, rms_values, threshold, anchor_time)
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
    
    print("\nExporting candidate WAV segments...")
    wav_metadata = []
    verification_results = []
    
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
        
        verification = verify_wav(
            output_path,
            meta["num_frames"],
            meta["start_sample"],
            meta["end_sample"],
            full_audio,
        )
        
        wav_metadata.append({
            "threshold_pct": pct,
            "output_file": output_name,
            **meta,
            **verification,
        })
        
        print(f"  {output_name}:")
        print(f"    Time range: {meta['start_time']:.3f}s ~ {meta['end_time']:.3f}s")
        print(f"    Sample range: {meta['start_sample']} ~ {meta['end_sample']}")
        print(f"    Frames: {meta['num_frames']}")
        print(f"    Verification: frames_match={verification['frames_match']}, "
              f"pcm_match={verification['pcm_match']}")
        print(f"    SHA256: {verification['sha256'][:16]}...")
    
    print("\nWriting results...")
    
    result_lines = []
    result_lines.append("Round 19B V2: Fixed Acoustic Region Recovery")
    result_lines.append("")
    result_lines.append("CTC Anchor:")
    result_lines.append(f"  Character: 二")
    result_lines.append(f"  Frame: {anchor_frame}")
    result_lines.append(f"  Time: {anchor_time:.3f}s")
    result_lines.append(f"  Probability: {anchor_prob:.6f}")
    result_lines.append("")
    result_lines.append("RMS Comparison (CSV vs Recomputed):")
    result_lines.append(f"  CSV frames: {len(rms_values)}")
    result_lines.append(f"  Recomputed frames: {len(recomputed_rms)}")
    result_lines.append(f"  Max difference: {max_diff:.8f}")
    result_lines.append(f"  Mean difference: {mean_diff:.8f}")
    result_lines.append(f"  Frames with difference > 1e-6: {np.sum(rms_diff > 1e-6)}")
    if max_diff > 1e-6:
        result_lines.append(f"  WARNING: RMS values differ between CSV and recomputation")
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
        result_lines.append(f"  {meta['output_file']}:")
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
    
    with open(OUTPUT_DIR / "wav_metadata.csv", "w", encoding="utf-8", newline="") as f:
        fieldnames = ["threshold_pct", "output_file", "start_time", "end_time", 
                      "start_sample", "end_sample", "num_frames", "expected_frames",
                      "actual_frames", "frames_match", "sample_rate", "channels", 
                      "pcm_match", "sha256"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(wav_metadata)
    
    print("\nResults saved to experiments/round19b-acoustic-region-v2/")


if __name__ == "__main__":
    main()