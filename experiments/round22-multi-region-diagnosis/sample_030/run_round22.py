"""Round 22: Multi-region acoustic activity diagnosis for sample_030."""

import csv
import hashlib
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

MP3_PATH = Path("../../../input/source/2015年12月N2听力.mp3")
CTC_PROBS_CSV = Path("../../round21-acoustic-span-generalization/sample_030/ctc_probs.csv")
RMS_ENVELOPE_CSV = Path("../../round21-acoustic-span-generalization/sample_030/rms_envelope.csv")
OUTPUT_DIR = Path(__file__).parent

DIAGNOSTIC_WINDOW_START = 1908.540
DIAGNOSTIC_WINDOW_END = 1910.020

ORIGINAL_01_FIRST = (1909.040, 1909.440)
ORIGINAL_01_SECOND = (1909.440, 1909.520)
ORIGINAL_01_UNION = (ORIGINAL_01_FIRST[0], ORIGINAL_01_SECOND[1])
ORIGINAL_02 = (1909.229, 1909.251)

THRESHOLD_PCTS = [0.01, 0.03, 0.05]

CTC_ANCHOR_CHAR = "一"
CTC_ANCHOR_FRAME = 34
CTC_ANCHOR_TIME = 1909.229


def decode_full_audio(mp3_path: Path) -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error",
        "-i", str(mp3_path),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ]
    result = subprocess.run(cmd, check=True, capture_output=True)
    return np.frombuffer(result.stdout, dtype=np.float32)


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


def compute_gaps(regions: list[dict]) -> list[dict]:
    for i in range(len(regions)):
        regions[i]["region_id"] = i
        
        if i > 0:
            prev = regions[i - 1]
            gap = regions[i]["start_time"] - prev["end_time"]
            regions[i]["gap_from_prev"] = gap
        else:
            regions[i]["gap_from_prev"] = None
        
        if i < len(regions) - 1:
            next_region = regions[i + 1]
            gap = next_region["start_time"] - regions[i]["end_time"]
            regions[i]["gap_to_next"] = gap
        else:
            regions[i]["gap_to_next"] = None
    
    return regions


def check_contains_anchor(region: dict, anchor_time: float) -> bool:
    return region["start_time"] <= anchor_time <= region["end_time"]


def check_time_range_relation(time_range: tuple[float, float], region: dict) -> str:
    start, end = time_range
    region_start = region["start_time"]
    region_end = region["end_time"]
    
    if start >= region_start and end <= region_end:
        return "contained"
    elif start <= region_start and end >= region_end:
        return "contains"
    elif end <= region_start or start >= region_end:
        return "disjoint"
    else:
        return "overlap"


def analyze_ctc_in_region(
    ctc_chars: dict,
    region: dict,
) -> dict:
    result = {}
    
    for char, frame_data in ctc_chars.items():
        in_region_frames = [
            f for f in frame_data
            if region["start_time"] <= f["time"] <= region["end_time"]
        ]
        
        if in_region_frames:
            max_frame = max(in_region_frames, key=lambda x: x["probability"])
            result[char] = {
                "max_prob": max_frame["probability"],
                "max_frame": max_frame["frame"],
                "max_time": max_frame["time"],
                "count": len(in_region_frames),
            }
        else:
            result[char] = None
    
    return result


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
    print("Round 22: Multi-Region Acoustic Activity Diagnosis - sample_030")
    print("")
    
    print("Reading CTC probabilities...")
    ctc_chars = read_ctc_probs(CTC_PROBS_CSV)
    print(f"  Characters: {list(ctc_chars.keys())}")
    
    print("Reading RMS envelope...")
    rms_times, rms_values = read_rms_envelope(RMS_ENVELOPE_CSV)
    print(f"  RMS frames: {len(rms_values)}")
    print(f"  RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
    print("\nDecoding full audio from MP3...")
    full_audio = decode_full_audio(MP3_PATH)
    print(f"  Total samples: {len(full_audio)} ({len(full_audio)/16000:.3f}s)")
    
    max_rms = np.max(rms_values)
    
    all_regions_by_threshold = {}
    
    for pct in THRESHOLD_PCTS:
        threshold = max_rms * pct
        print(f"\nExtracting regions at {pct*100:.0f}% threshold ({threshold:.6f})...")
        
        regions = extract_all_regions(
            rms_times, rms_values, threshold,
            DIAGNOSTIC_WINDOW_START, DIAGNOSTIC_WINDOW_END
        )
        
        regions = compute_gaps(regions)
        
        for region in regions:
            region["contains_anchor"] = check_contains_anchor(region, CTC_ANCHOR_TIME)
            region["relation_to_01_first"] = check_time_range_relation(ORIGINAL_01_FIRST, region)
            region["relation_to_01_second"] = check_time_range_relation(ORIGINAL_01_SECOND, region)
            region["relation_to_02"] = check_time_range_relation(ORIGINAL_02, region)
        
        all_regions_by_threshold[pct] = regions
        
        print(f"  Found {len(regions)} regions")
        for region in regions:
            print(f"    Region {region['region_id']}: {region['start_time']:.3f} ~ {region['end_time']:.3f}s "
                  f"({region['duration']*1000:.0f}ms), max RMS={region['max_rms']:.6f}, "
                  f"anchor={region['contains_anchor']}")
    
    print("\nWriting regions.csv...")
    with open(OUTPUT_DIR / "regions.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "threshold_pct", "region_id", "start_time", "end_time", "duration",
            "max_rms", "mean_rms", "gap_from_prev", "gap_to_next",
            "contains_anchor", "relation_to_01_first", "relation_to_01_second", "relation_to_02"
        ])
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
                    "gap_from_prev": f"{region['gap_from_prev']:.3f}" if region['gap_from_prev'] is not None else "",
                    "gap_to_next": f"{region['gap_to_next']:.3f}" if region['gap_to_next'] is not None else "",
                    "contains_anchor": region["contains_anchor"],
                    "relation_to_01_first": region["relation_to_01_first"],
                    "relation_to_01_second": region["relation_to_01_second"],
                    "relation_to_02": region["relation_to_02"],
                })
    
    print("Writing diagnostic WAV files...")
    
    regions_1pct = all_regions_by_threshold[0.01]
    anchor_regions = [r for r in regions_1pct if r["contains_anchor"]]
    
    wav_outputs = {}
    duplicate_tracking = {}
    
    if not anchor_regions:
        print("  WARNING: No region contains CTC anchor")
    else:
        anchor_region = anchor_regions[0]
        anchor_idx = anchor_region["region_id"]
        
        print(f"\n  Anchor region: {anchor_idx} ({anchor_region['start_time']:.3f} ~ {anchor_region['end_time']:.3f}s)")
        
        region_configs = []
        
        region_anchor_path = OUTPUT_DIR / "region_anchor.wav"
        region_configs.append(("region_anchor", anchor_region, region_anchor_path))
        
        if anchor_idx > 0:
            prev_region = regions_1pct[anchor_idx - 1]
            region_previous_path = OUTPUT_DIR / "region_previous.wav"
            region_configs.append(("region_previous", prev_region, region_previous_path))
            
            candidate_prev_anchor_path = OUTPUT_DIR / "candidate_previous_anchor.wav"
            candidate_prev_anchor_path = OUTPUT_DIR / "candidate_previous_anchor.wav"
            region_configs.append(("candidate_previous_anchor", 
                                  {"start_time": prev_region["start_time"], 
                                   "end_time": anchor_region["end_time"]},
                                  candidate_prev_anchor_path))
        
        if anchor_idx < len(regions_1pct) - 1:
            next_region = regions_1pct[anchor_idx + 1]
            region_next_path = OUTPUT_DIR / "region_next.wav"
            region_configs.append(("region_next", next_region, region_next_path))
            
            candidate_anchor_next_path = OUTPUT_DIR / "candidate_anchor_next.wav"
            region_configs.append(("candidate_anchor_next",
                                  {"start_time": anchor_region["start_time"],
                                   "end_time": next_region["end_time"]},
                                  candidate_anchor_next_path))
        
        if anchor_idx > 0 and anchor_idx < len(regions_1pct) - 1:
            prev_region = regions_1pct[anchor_idx - 1]
            next_region = regions_1pct[anchor_idx + 1]
            candidate_prev_anchor_next_path = OUTPUT_DIR / "candidate_previous_anchor_next.wav"
            region_configs.append(("candidate_previous_anchor_next",
                                  {"start_time": prev_region["start_time"],
                                   "end_time": next_region["end_time"]},
                                  candidate_prev_anchor_next_path))
        
        for label, region, output_path in region_configs:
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
            
            wav_outputs[label] = {
                "output_file": output_path.name,
                **meta,
                **verification,
            }
            
            sha256 = verification["sha256"]
            if sha256 in duplicate_tracking:
                duplicate_tracking[sha256].append(label)
            else:
                duplicate_tracking[sha256] = [label]
            
            print(f"  {output_path.name}: {region['start_time']:.3f} ~ {region['end_time']:.3f}s "
                  f"({meta['num_frames']} frames)")
            print(f"    SHA256: {sha256[:16]}...")
    
    print("\nAnalyzing CTC evidence in each region...")
    ctc_analysis = {}
    for pct, regions in all_regions_by_threshold.items():
        ctc_analysis[pct] = []
        for region in regions:
            analysis = analyze_ctc_in_region(ctc_chars, region)
            ctc_analysis[pct].append({
                "region_id": region["region_id"],
                "ctc_evidence": analysis,
            })
    
    def convert_numpy_types(obj):
        if isinstance(obj, dict):
            return {k: convert_numpy_types(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [convert_numpy_types(item) for item in obj]
        elif isinstance(obj, (np.bool_, np.integer, np.floating)):
            return obj.item()
        return obj
    
    results_json = {
        "experiment": "Round 22: Multi-Region Acoustic Activity Diagnosis",
        "sample": "030",
        "diagnostic_window": {
            "start": DIAGNOSTIC_WINDOW_START,
            "end": DIAGNOSTIC_WINDOW_END,
        },
        "original_01_ranges": {
            "first": list(ORIGINAL_01_FIRST),
            "second": list(ORIGINAL_01_SECOND),
            "union": list(ORIGINAL_01_UNION),
        },
        "original_02_range": list(ORIGINAL_02),
        "ctc_anchor": {
            "char": CTC_ANCHOR_CHAR,
            "frame": CTC_ANCHOR_FRAME,
            "time": CTC_ANCHOR_TIME,
        },
        "thresholds_pct": THRESHOLD_PCTS,
        "regions_by_threshold": {
            str(pct): all_regions_by_threshold[pct] for pct in THRESHOLD_PCTS
        },
        "ctc_analysis_by_threshold": ctc_analysis,
        "wav_outputs": wav_outputs,
        "duplicate_tracking": {k: v for k, v in duplicate_tracking.items() if len(v) > 1},
    }
    
    results_json = convert_numpy_types(results_json)
    
    with open(OUTPUT_DIR / "results.json", "w", encoding="utf-8") as f:
        json.dump(results_json, f, indent=2, ensure_ascii=False)
    
    print("\nResults saved to experiments/round22-multi-region-diagnosis/sample_030/")


if __name__ == "__main__":
    main()