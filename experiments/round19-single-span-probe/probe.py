"""Round 19: Single span probe for position 285/295."""

import csv
import subprocess
from pathlib import Path

import numpy as np
import torch
import whisperx

MP3_PATH = Path("../../input/source/2014年12月N2听力.mp3")
WINDOW_START = 1740.500
WINDOW_END = 1741.440
TARGET_CHARS = ["2", "二", "に"]

OUTPUT_DIR = Path(__file__).parent


def decode_audio_window(mp3_path: Path, start: float, end: float) -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error",
        "-ss", str(start), "-t", str(end - start),
        "-i", str(mp3_path),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ]
    result = subprocess.run(cmd, check=True, capture_output=True)
    return np.frombuffer(result.stdout, dtype=np.float32)


def compute_rms(audio: np.ndarray, window_ms: float = 20.0, step_ms: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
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
        times.append(WINDOW_START + (i + window_samples / 2) / 16000)
    
    return np.array(rms_values), np.array(times)


def main():
    print("Loading CTC model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    
    print(f"Decoding audio window {WINDOW_START:.3f} ~ {WINDOW_END:.3f}...")
    audio = decode_audio_window(MP3_PATH, WINDOW_START, WINDOW_END)
    print(f"Audio length: {len(audio)} samples ({len(audio)/16000:.3f}s)")
    
    wav = torch.from_numpy(audio).unsqueeze(0)
    
    print("Running CTC forward pass...")
    with torch.inference_mode():
        emissions = model(wav).logits
    
    emissions = torch.softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach().numpy()
    num_frames = emission.shape[0]
    print(f"CTC frames: {num_frames}")
    
    frame_duration = len(audio) / num_frames / 16000
    print(f"Frame duration: {frame_duration*1000:.3f}ms")
    
    print("\nExtracting per-frame probabilities for target characters...")
    char_data = {}
    for char in TARGET_CHARS:
        if char not in dictionary:
            print(f"Warning: character '{char}' not in dictionary")
            continue
        
        token_id = dictionary[char]
        probs = emission[:, token_id]
        
        peak_frame = int(np.argmax(probs))
        peak_prob = float(probs[peak_frame])
        peak_time = WINDOW_START + peak_frame * frame_duration
        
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
        
        print(f"\nCharacter '{char}':")
        print(f"  Token ID: {token_id}")
        print(f"  Peak frame: {peak_frame}, probability: {peak_prob:.6f}")
        print(f"  Peak time: {peak_time:.3f}s")
        print(f"  Mean probability: {mean_prob:.6f}")
        print(f"  Max probability: {max_prob:.6f}")
    
    print("\nComputing RMS envelope...")
    rms_values, rms_times = compute_rms(audio)
    print(f"RMS frames: {len(rms_values)}")
    if len(rms_values) > 0:
        print(f"RMS range: {rms_values.min():.6f} ~ {rms_values.max():.6f}")
    
    print("\nSaving results...")
    
    result_lines = []
    result_lines.append("Round 19: Single Span Probe")
    result_lines.append(f"Window: {WINDOW_START:.3f} ~ {WINDOW_END:.3f}s")
    result_lines.append(f"Audio length: {len(audio)} samples ({len(audio)/16000:.3f}s)")
    result_lines.append(f"CTC frames: {num_frames} ({frame_duration*1000:.3f}ms per frame)")
    result_lines.append("")
    
    for char, data in char_data.items():
        result_lines.append(f"Character '{char}':")
        result_lines.append(f"  Peak frame: {data['peak_frame']}")
        result_lines.append(f"  Peak time: {data['peak_time']:.3f}s")
        result_lines.append(f"  Peak probability: {data['peak_prob']:.6f}")
        result_lines.append(f"  Mean probability: {data['mean_prob']:.6f}")
        result_lines.append("")
    
    if len(rms_values) > 0:
        result_lines.append("RMS Analysis:")
        rms_peak_idx = int(np.argmax(rms_values))
        result_lines.append(f"  Peak RMS: {rms_values[rms_peak_idx]:.6f} at {rms_times[rms_peak_idx]:.3f}s")
        result_lines.append(f"  RMS mean: {np.mean(rms_values):.6f}")
        result_lines.append("")
        
        result_lines.append("CTC Peak vs Acoustic Activity Correlation:")
        for char, data in char_data.items():
            peak_time = data['peak_time']
            closest_rms_idx = np.argmin(np.abs(rms_times - peak_time))
            rms_at_peak = rms_values[closest_rms_idx]
            rms_percentile = (np.sum(rms_values <= rms_at_peak) / len(rms_values)) * 100
            
            result_lines.append(f"\n  Character '{char}':")
            result_lines.append(f"    CTC peak time: {peak_time:.3f}s")
            result_lines.append(f"    Nearest RMS time: {rms_times[closest_rms_idx]:.3f}s")
            result_lines.append(f"    RMS at CTC peak: {rms_at_peak:.6f}")
            result_lines.append(f"    RMS percentile: {rms_percentile:.1f}%")
    
    with open(OUTPUT_DIR / "results.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(result_lines))
    
    csv_rows = []
    for char, data in char_data.items():
        for frame_idx, prob in enumerate(data["probs"]):
            frame_time = WINDOW_START + frame_idx * frame_duration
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
    
    if len(rms_values) > 0:
        with open(OUTPUT_DIR / "rms_envelope.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time", "rms"])
            for t, rms in zip(rms_times, rms_values):
                writer.writerow([f"{t:.6f}", f"{rms:.8f}"])
    
    print("\nResults saved to experiments/round19-single-span-probe/")


if __name__ == "__main__":
    main()