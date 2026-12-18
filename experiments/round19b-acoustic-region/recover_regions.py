"""Round 19B: Local acoustic region recovery from CTC anchor."""

import csv
import subprocess
from pathlib import Path

import numpy as np

CTC_PROBS_CSV = Path("../round19-single-span-probe/ctc_probs.csv")
RMS_ENVELOPE_CSV = Path("../round19-single-span-probe/rms_envelope.csv")
MP3_PATH = Path("../../input/source/2014年12月N2听力.mp3")
OUTPUT_DIR = Path(__file__).parent

THRESHOLD_PCTS = [0.01, 0.03, 0.05]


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
    
    return {
        "valid": True,
        "reason": None,
        "start_idx": start_idx,
        "end_idx": end_idx,
        "start_time": rms_times[start_idx],
        "end_time": rms_times[end_idx],
        "duration": rms_times[end_idx] - rms_times[start_idx],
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


def write_wav_segment(
    full_audio: np.ndarray,
    start_time: float,
    end_time: float,
    output_path: Path,
    window_start: float = 1740.500,
) -> dict:
    start_sample = int((start_time - window_start) * 16000)
    end_sample = int((end_time - window_start) * 16000)
    
    start_sample = max(0, start_sample)
    end_sample = min(len(full_audio), end_sample)
    
    segment = full_audio[start_sample:end_sample]
    
    import wave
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
    
    print("Reading RMS envelope...")
    rms_times, rms_values = read_rms_envelope(RMS_ENVELOPE_CSV)
    print(f"  RMS frames: {len(rms_values)}")
    print(f"  RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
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
    
    print("\nDecoding full audio from MP3...")
    full_audio = decode_full_audio(MP3_PATH)
    print(f"  Total samples: {len(full_audio)} ({len(full_audio)/16000:.3f}s)")
    
    window_start = 1740.500
    
    print("\nExporting candidate WAV segments...")
    wav_metadata = []
    for idx, (pct, region) in enumerate(zip(THRESHOLD_PCTS, regions), 1):
        if not region["valid"]:
            continue
        
        output_name = f"candidate_{pct*100:.0f}pct.wav"
        output_path = OUTPUT_DIR / output_name
        
        meta = write_wav_segment(
            full_audio,
            region["start_time"],
            region["end_time"],
            output_path,
            window_start,
        )
        
        wav_metadata.append({
            "threshold_pct": pct,
            "output_file": output_name,
            **meta,
        })
        
        print(f"  {output_name}: {meta['start_time']:.3f}s ~ {meta['end_time']:.3f}s "
              f"({meta['num_frames']} frames)")
    
    print("\nWriting results...")
    
    result_lines = []
    result_lines.append("Round 19B: Local Acoustic Region Recovery")
    result_lines.append("")
    result_lines.append("CTC Anchor:")
    result_lines.append(f"  Character: 二")
    result_lines.append(f"  Frame: {anchor_frame}")
    result_lines.append(f"  Time: {anchor_time:.3f}s")
    result_lines.append(f"  Probability: {anchor_prob:.6f}")
    result_lines.append("")
    result_lines.append("RMS Statistics:")
    result_lines.append(f"  Total frames: {len(rms_values)}")
    result_lines.append(f"  Max RMS: {max_rms:.6f}")
    result_lines.append(f"  Mean RMS: {np.mean(rms_values):.6f}")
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
        result_lines.append(f"  {meta['output_file']}: "
                          f"{meta['start_time']:.3f}s ~ {meta['end_time']:.3f}s "
                          f"({meta['start_sample']} ~ {meta['end_sample']}, {meta['num_frames']} frames)")
    
    with open(OUTPUT_DIR / "results.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(result_lines))
    
    with open(OUTPUT_DIR / "wav_metadata.csv", "w", encoding="utf-8", newline="") as f:
        fieldnames = ["threshold_pct", "output_file", "start_time", "end_time", 
                      "start_sample", "end_sample", "num_frames"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(wav_metadata)
    
    print("\nResults saved to experiments/round19b-acoustic-region/")


if __name__ == "__main__":
    main()