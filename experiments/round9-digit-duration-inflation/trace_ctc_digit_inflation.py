#!/usr/bin/env python3
"""
Round 9: Trace CTC digit duration inflation for sample_026 and sample_030.

Investigate why digit characters ("2" in sample_026 pos 201, "1" in sample_030 pos 332)
have inflated time ranges in the final output.

Method:
1. Extract audio segments for target words from source files
2. Run whisperx.align() with return_char_alignments=True
3. Capture CTC emission matrix and backtrack path
4. Analyze merge_repeats behavior
5. Compare with production output timestamps
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/round9-digit-duration-inflation"

SAMPLE_RATE = 16000

SAMPLES = {
    "sample_026": {
        "source": "input/source/2016年07月N2听力.mp3",
        "position": 201,
        "target_char": "2",
        "expected_time_range": {"start": 1768.71, "end": 1768.77},
        "work_dir": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力",
    },
    "sample_030": {
        "source": "input/source/2015年12月N2听力.mp3",
        "position": 332,
        "target_char": "1",
        "expected_time_range": {"start": 1909.44, "end": 1909.52},
        "work_dir": "output/jlpt-n2/.work/20261113_105032_585579/2015年12月N2听力",
    },
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform(path):
    """Decode source audio with ffmpeg."""
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(path),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def extract_word_segment(pcm, start_seconds, end_seconds):
    """Extract a time segment from full audio."""
    f1 = int(start_seconds * SAMPLE_RATE)
    f2 = int(end_seconds * SAMPLE_RATE)
    return pcm[f1:f2]


def analyze_emission(emission, target_id, blank_id, frame_rate):
    """Analyze emission matrix for target token."""
    num_frames = emission.shape[0]
    
    target_probs = torch.exp(emission[:, target_id]).numpy()
    blank_probs = torch.exp(emission[:, blank_id]).numpy()
    
    target_peak = float(np.max(target_probs))
    target_peak_idx = int(np.argmax(target_probs))
    
    blank_mean = float(np.mean(blank_probs))
    
    return {
        "num_frames": num_frames,
        "frame_rate": frame_rate,
        "target_token": {
            "peak_probability": target_peak,
            "peak_frame": target_peak_idx,
            "peak_time": target_peak_idx / frame_rate,
            "mean_probability": float(np.mean(target_probs)),
        },
        "blank_token": {
            "mean_probability": blank_mean,
            "max_probability": float(np.max(blank_probs)),
        },
    }


def trace_alignment_for_sample(sample_id, config):
    """Trace CTC alignment for a single sample."""
    import whisperx
    from whisperx.alignment import get_trellis, backtrack, merge_repeats
    
    print(f"\n{'='*80}")
    print(f"TRACING {sample_id} (position {config['position']})")
    print(f"Target character: {repr(config['target_char'])}")
    print(f"{'='*80}\n")
    
    source_path = ROOT / config["source"]
    if not source_path.exists():
        print(f"ERROR: Source not found: {source_path}")
        return None
    
    print(f"Loading waveform from {source_path}...")
    pcm = load_waveform(source_path)
    print(f"Loaded {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.3f}s)")
    
    start = config["expected_time_range"]["start"]
    end = config["expected_time_range"]["end"]
    duration = end - start
    
    print(f"\nExtracting segment [{start:.3f}s - {end:.3f}s] ({duration:.3f}s)...")
    segment_audio = extract_word_segment(pcm, start, end)
    print(f"Extracted {len(segment_audio)} samples ({len(segment_audio)/SAMPLE_RATE:.3f}s)")
    
    print(f"\nLoading alignment model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    target_id = dictionary[config["target_char"]]
    
    print(f"Dictionary size: {len(dictionary)}")
    print(f"Target char '{config['target_char']}' -> id {target_id}")
    print(f"Blank id: {blank_id}")
    
    print(f"\nRunning whisperx.align()...")
    audio_t = torch.from_numpy(segment_audio).unsqueeze(0)
    
    res = whisperx.align(
        [{"start": 0.0, "end": duration, "text": config["target_char"]}],
        model, metadata, audio_t, "cpu",
        return_char_alignments=True,
    )
    
    seg = res["segments"][0]
    
    print(f"\nWhisperX alignment result:")
    print(f"  Segment text: {repr(seg['text'])}")
    if seg.get("words"):
        word = seg["words"][0]
        print(f"  Word: {repr(word['word'])}")
        print(f"    Start: {word['start']:.3f}s")
        print(f"    End: {word['end']:.3f}s")
        print(f"    Duration: {word['end'] - word['start']:.3f}s")
        print(f"    Score: {word['score']}")
    
    if seg.get("chars"):
        print(f"  Characters: {len(seg['chars'])}")
        for char in seg["chars"]:
            print(f"    {repr(char['char'])}: [{char['start']:.3f}, {char['end']:.3f}] score={char['score']}")
    
    print(f"\nExtracting CTC emission matrix...")
    length = segment_audio.shape[-1]
    wav = torch.from_numpy(segment_audio)
    if length < 400:
        wav = torch.nn.functional.pad(wav, (0, 400 - length))
    wav = wav.unsqueeze(0)
    
    with torch.inference_mode():
        emissions = model(wav).logits
    
    emissions = torch.log_softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach()
    
    print(f"Emission shape: {emission.shape}")
    
    frame_rate = emission.shape[0] / duration
    print(f"Frame rate: {frame_rate:.2f} Hz ({1000/frame_rate:.1f}ms per frame)")
    
    emission_analysis = analyze_emission(emission, target_id, blank_id, frame_rate)
    
    print(f"\nRunning CTC backtrack...")
    tokens = [target_id]
    trellis = get_trellis(emission, tokens, blank_id)
    path = backtrack(trellis, emission, tokens, blank_id)
    
    if path is None:
        print("ERROR: Backtrack returned None (alignment failed)")
        backtrack_analysis = None
    else:
        print(f"Backtrack path length: {len(path)} frames")
        
        merged = merge_repeats(path, [config["target_char"]])[0]
        
        print(f"\nmerge_repeats result:")
        print(f"  Label: {repr(merged.label)}")
        print(f"  Start frame: {merged.start}")
        print(f"  End frame (exclusive): {merged.end}")
        print(f"  Duration: {merged.end - merged.start} frames ({(merged.end - merged.start) / frame_rate * 1000:.1f}ms)")
        print(f"  Score: {merged.score}")
        
        print(f"\nPath details:")
        for i, point in enumerate(path):
            print(f"  Frame {i}: token_index={point.token_index}, time_index={point.time_index}, score={point.score:.6f}")
        
        backtrack_analysis = {
            "path_length": len(path),
            "merged": {
                "label": merged.label,
                "start_frame": merged.start,
                "end_frame": merged.end,
                "duration_frames": merged.end - merged.start,
                "duration_ms": (merged.end - merged.start) / frame_rate * 1000,
                "score": float(merged.score),
            },
            "path": [
                {
                    "frame_idx": i,
                    "token_index": p.token_index,
                    "time_index": p.time_index,
                    "score": float(p.score),
                }
                for i, p in enumerate(path)
            ],
        }
    
    print(f"\nComparing with production output...")
    production_start = config["expected_time_range"]["start"]
    production_end = config["expected_time_range"]["end"]
    production_duration = production_end - production_start
    
    if backtrack_analysis:
        merged_duration_ms = backtrack_analysis["merged"]["duration_ms"]
        backtrack_start_in_window = backtrack_analysis["merged"]["start_frame"] / frame_rate
        backtrack_end_in_window = backtrack_analysis["merged"]["end_frame"] / frame_rate
        
        print(f"  Production: [{production_start:.3f}, {production_end:.3f}] ({production_duration*1000:.1f}ms)")
        print(f"  Backtrack (in window): [{backtrack_start_in_window:.3f}, {backtrack_end_in_window:.3f}] ({merged_duration_ms:.1f}ms)")
        print(f"  Difference: {(merged_duration_ms - production_duration*1000):.1f}ms")
    
    return {
        "sample_id": sample_id,
        "source_audio": {
            "path": str(source_path.relative_to(ROOT)),
            "sha256": sha256(source_path),
            "total_samples": len(pcm),
        },
        "position": config["position"],
        "target_char": config["target_char"],
        "target_char_id": int(target_id),
        "blank_id": int(blank_id),
        "window": {
            "start": start,
            "end": end,
            "duration": duration,
        },
        "whisperx_result": {
            "segment_text": seg["text"],
            "words": [
                {
                    "word": w["word"],
                    "start": float(w["start"]),
                    "end": float(w["end"]),
                    "duration": float(w["end"]) - float(w["start"]),
                    "score": float(w["score"]),
                }
                for w in seg.get("words", [])
            ],
            "chars": [
                {
                    "char": c["char"],
                    "start": float(c["start"]),
                    "end": float(c["end"]),
                    "duration": float(c["end"]) - float(c["start"]),
                    "score": float(c["score"]),
                }
                for c in seg.get("chars", [])
            ] if seg.get("chars") else None,
        },
        "emission_analysis": emission_analysis,
        "backtrack_analysis": backtrack_analysis,
        "production_comparison": {
            "production_time_range": config["expected_time_range"],
            "production_duration_ms": production_duration * 1000,
        },
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    
    print("="*80)
    print("ROUND 9: DIGIT DURATION INFLATION INVESTIGATION")
    print("="*80)
    
    results = []
    
    for sample_id, config in SAMPLES.items():
        result = trace_alignment_for_sample(sample_id, config)
        if result:
            results.append(result)
    
    payload = {
        "round": 9,
        "purpose": "Investigate CTC digit duration inflation for sample_026 and sample_030",
        "samples": results,
    }
    
    output_path = OUT / "digit_duration_inflation_tracing.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nWrote results to {output_path}")
    
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    for result in results:
        sample_id = result["sample_id"]
        print(f"\n{sample_id}:")
        print(f"  Target: {repr(result['target_char'])} at position {result['position']}")
        if result["backtrack_analysis"]:
            merged = result["backtrack_analysis"]["merged"]
            print(f"  Backtrack duration: {merged['duration_ms']:.1f}ms")
            print(f"  Production duration: {result['production_comparison']['production_duration_ms']:.1f}ms")
        else:
            print(f"  Backtrack failed")


if __name__ == "__main__":
    sys.exit(main() or 0)
