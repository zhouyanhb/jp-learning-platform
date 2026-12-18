#!/usr/bin/env python3
"""
Round 9: Actual CTC path trace for sample_026 and sample_030.

This script wraps whisperx.alignment functions to capture REAL execution data:
- get_trellis
- backtrack  
- merge_repeats

It captures the actual inputs/outputs from whisperx.align() calls,
then validates the backtrack path point-by-point.

Constraints:
- No independent token construction or CTC alignment flow
- No additional model forward passes
- Only wraps and observes real whisperx calls
- Results written to actual_path_trace/ subdirectory
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Any, Optional
import numpy as np
import torch


class CustomJSONEncoder(json.JSONEncoder):
    """JSON encoder that handles PyTorch tensors and numpy types."""
    
    def default(self, obj):
        if isinstance(obj, torch.Tensor):
            return obj.tolist()
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, (np.integer, np.floating)):
            return obj.item()
        return super().default(obj)

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "experiments/round9-digit-duration-inflation/actual_path_trace"

SAMPLE_RATE = 16000

SAMPLES = {
    "sample_026": {
        "source": "input/source/2016年07月N2听力.mp3",
        "position": 201,
        "target_char": "2",
        "sentence_text": "2 用事が終わったらまた来れば",
        "window": {"start": 1768.710, "end": 1771.500},
    },
    "sample_030": {
        "source": "input/source/2015年12月N2听力.mp3",
        "position": 332,
        "target_char": "1",
        "sentence_text": "1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良",
        "window": {"start": 1909.440, "end": 1918.330},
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


def extract_audio_segment(pcm, start_seconds, end_seconds):
    """Extract a time segment from full audio."""
    f1 = int(start_seconds * SAMPLE_RATE)
    f2 = int(end_seconds * SAMPLE_RATE)
    return pcm[f1:f2]


class CTCTracer:
    """Wrapper to capture real CTC alignment internals."""
    
    def __init__(self, alignment_module):
        self.alignment_module = alignment_module
        self.original_functions = {}
        self.captured_data = {
            "get_trellis_calls": [],
            "backtrack_calls": [],
            "merge_repeats_calls": [],
        }
    
    def wrap(self):
        """Wrap the alignment functions."""
        self.original_functions["get_trellis"] = self.alignment_module.get_trellis
        self.original_functions["backtrack"] = self.alignment_module.backtrack
        self.original_functions["merge_repeats"] = self.alignment_module.merge_repeats
        
        self.alignment_module.get_trellis = self._traced_get_trellis
        self.alignment_module.backtrack = self._traced_backtrack
        self.alignment_module.merge_repeats = self._traced_merge_repeats
    
    def unwrap(self):
        """Restore original functions."""
        for name, func in self.original_functions.items():
            setattr(self.alignment_module, name, func)
    
    def _traced_get_trellis(self, emission, tokens, blank=0):
        """Traced version of get_trellis."""
        result = self.original_functions["get_trellis"](emission, tokens, blank)
        
        self.captured_data["get_trellis_calls"].append({
            "emission_shape": list(emission.shape),
            "tokens": tokens[:10] if len(tokens) > 10 else tokens,  # First 10 tokens
            "tokens_length": len(tokens),
            "blank": blank,
            "trellis_shape": list(result.shape),
        })
        
        return result
    
    def _traced_backtrack(self, trellis, emission, tokens, blank_id=0):
        """Traced version of backtrack."""
        result = self.original_functions["backtrack"](trellis, emission, tokens, blank_id)
        
        # Capture emission for later analysis - convert to float for serialization
        emission_float = emission.detach().cpu().numpy().tolist() if isinstance(emission, torch.Tensor) else emission
        
        self.captured_data["backtrack_calls"].append({
            "trellis_shape": list(trellis.shape),
            "emission_shape": list(emission.shape),
            "tokens": tokens[:10] if len(tokens) > 10 else tokens,
            "tokens_length": len(tokens),
            "blank_id": blank_id,
            "result_is_none": result is None,
            "path_length": len(result) if result is not None else 0,
            "path": [
                {
                    "token_index": int(p.token_index),
                    "time_index": int(p.time_index),
                    "score": float(p.score),
                }
                for p in (result or [])
            ],
        })
        
        # Store emission for analysis
        self.captured_data["emission"] = emission
        self.captured_data["tokens"] = tokens
        self.captured_data["blank_id"] = blank_id
        
        return result
    
    def _traced_merge_repeats(self, path, transcript):
        """Traced version of merge_repeats."""
        result = self.original_functions["merge_repeats"](path, transcript)
        
        self.captured_data["merge_repeats_calls"].append({
            "path_length": len(path),
            "transcript": transcript,
            "result_count": len(result),
            "result": [
                {
                    "label": seg.label,
                    "start": seg.start,
                    "end": seg.end,
                    "score": float(seg.score),
                }
                for seg in result
            ],
        })
        
        return result


def analyze_backtrack_path(path, emission, tokens, blank_id, target_char, transcript):
    """Analyze backtrack path point-by-point."""
    analysis = {
        "total_frames": len(path),
        "target_char": target_char,
        "path_details": [],
        "stay_frames": 0,
        "change_frames": 0,
        "target_change_frames": 0,
        "target_blank_frames": 0,
    }
    
    # Find target character index in transcript
    target_indices = []
    for i, char in enumerate(transcript):
        if char == target_char:
            target_indices.append(i)
    
    analysis["target_indices_in_transcript"] = target_indices
    
    for i, point in enumerate(path):
        time_idx = point.time_index
        token_idx = point.token_index
        
        # Get emissions for this frame - convert to float
        emission_at_frame = emission[time_idx]
        blank_prob = float(torch.exp(emission_at_frame[blank_id]).item())
        target_probs = [
            float(torch.exp(emission_at_frame[tokens[token_idx]]).item())
            if token_idx < len(tokens) else 0.0
        ]
        
        # Determine if this is a stay or change
        if i == 0:
            transition_type = "start"
        else:
            prev_point = path[i - 1]
            if prev_point.token_index == token_idx:
                transition_type = "stay"
                analysis["stay_frames"] += 1
            else:
                transition_type = "change"
                analysis["change_frames"] += 1
        
        # Check if this is a target character frame
        is_target = token_idx in target_indices
        if is_target:
            if transition_type == "change":
                analysis["target_change_frames"] += 1
            else:
                analysis["target_blank_frames"] += 1
        
        point_data = {
            "frame_index": i,
            "time_index": int(time_idx),
            "token_index": int(token_idx),
            "token_in_transcript": transcript[token_idx] if token_idx < len(transcript) else "?",
            "transition_type": transition_type,
            "is_target_char": is_target,
            "blank_probability": blank_prob,
            "token_probability": target_probs[0],
            "point_score": float(point.score),
        }
        
        analysis["path_details"].append(point_data)
    
    # Calculate contributions
    if analysis["target_change_frames"] > 0:
        change_contrib = [
            p for p in analysis["path_details"]
            if p["is_target_char"] and p["transition_type"] == "change"
        ]
        analysis["target_change_scores"] = [p["point_score"] for p in change_contrib]
        analysis["mean_target_change_score"] = float(np.mean([p["point_score"] for p in change_contrib])) if change_contrib else 0.0
    else:
        analysis["target_change_scores"] = []
        analysis["mean_target_change_score"] = 0.0
    
    if analysis["target_blank_frames"] > 0:
        blank_contrib = [
            p for p in analysis["path_details"]
            if p["is_target_char"] and p["transition_type"] == "stay"
        ]
        analysis["target_blank_scores"] = [p["point_score"] for p in blank_contrib]
        analysis["mean_target_blank_score"] = float(np.mean([p["point_score"] for p in blank_contrib])) if blank_contrib else 0.0
    else:
        analysis["target_blank_scores"] = []
        analysis["mean_target_blank_score"] = 0.0
    
    return analysis


def trace_sample(sample_id, config):
    """Trace actual CTC alignment for a sample."""
    import whisperx
    import whisperx.alignment as alignment_module
    
    print(f"\n{'='*80}")
    print(f"TRACING {sample_id}")
    print(f"Position: {config['position']}")
    print(f"Target: {repr(config['target_char'])}")
    print(f"Sentence: {repr(config['sentence_text'])}")
    print(f"{'='*80}\n")
    
    source_path = ROOT / config["source"]
    if not source_path.exists():
        print(f"ERROR: Source not found: {source_path}")
        return None
    
    print(f"Loading waveform...")
    pcm = load_waveform(source_path)
    
    start = config["window"]["start"]
    end = config["window"]["end"]
    duration = end - start
    
    print(f"Extracting [{start:.3f}s - {end:.3f}s] ({duration:.3f}s)...")
    segment_audio = extract_audio_segment(pcm, start, end)
    
    print(f"Loading alignment model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    target_id = dictionary[config["target_char"]]
    
    print(f"Target '{config['target_char']}' -> id {target_id}")
    
    # Create tracer
    tracer = CTCTracer(alignment_module)
    tracer.wrap()
    
    try:
        print(f"\nRunning whisperx.align()...")
        audio_t = torch.from_numpy(segment_audio).unsqueeze(0)
        
        res = whisperx.align(
            [{"start": 0.0, "end": duration, "text": config["sentence_text"]}],
            model, metadata, audio_t, "cpu",
            return_char_alignments=True,
        )
        
        seg = res["segments"][0]
        
        print(f"\nWhisperX result:")
        print(f"  Words: {len(seg.get('words', []))}")
        print(f"  Chars: {len(seg.get('chars', []))}")
        
        # Find target in chars
        target_found = False
        for c in seg.get("chars", []):
            if c["char"] == config["target_char"] and "start" in c and "end" in c:
                print(f"  Target char '{config['target_char']}':")
                print(f"    Start: {c['start']:.3f}s")
                print(f"    End: {c['end']:.3f}s")
                print(f"    Duration: {(c['end'] - c['start'])*1000:.1f}ms")
                print(f"    Score: {c['score']}")
                target_found = True
                break
        
        if not target_found:
            print(f"  WARNING: Target char not found or missing timestamps")
        
        # Check if functions were called
        print(f"\nCaptured calls:")
        print(f"  get_trellis: {len(tracer.captured_data['get_trellis_calls'])}")
        print(f"  backtrack: {len(tracer.captured_data['backtrack_calls'])}")
        print(f"  merge_repeats: {len(tracer.captured_data['merge_repeats_calls'])}")
        
        if len(tracer.captured_data["backtrack_calls"]) == 0:
            print("ERROR: backtrack was not called!")
            return None
        
        # Get backtrack result
        backtrack_data = tracer.captured_data["backtrack_calls"][0]
        
        if backtrack_data["result_is_none"]:
            print("ERROR: backtrack returned None!")
            return None
        
        print(f"\nBacktrack path: {backtrack_data['path_length']} frames")
        
        # Analyze path
        if "emission" in tracer.captured_data:
            emission = tracer.captured_data["emission"]
            tokens = tracer.captured_data["tokens"]
            blank_id_captured = tracer.captured_data["blank_id"]
            
            print(f"\nAnalyzing backtrack path...")
            
            # Reconstruct path objects from captured data
            from whisperx.alignment import Point
            path = [
                Point(p["token_index"], p["time_index"], p["score"])
                for p in backtrack_data["path"]
            ]
            
            # Build transcript from tokens
            # Note: tokens is the vocabulary token list, not the transcript
            # We need to get the actual transcript from the alignment call
            # For now, use the sentence text
            transcript = config["sentence_text"]
            
            path_analysis = analyze_backtrack_path(
                path, emission, tokens, blank_id_captured,
                config["target_char"], transcript
            )
            
            print(f"\nPath analysis:")
            print(f"  Total frames: {path_analysis['total_frames']}")
            print(f"  Stay frames: {path_analysis['stay_frames']}")
            print(f"  Change frames: {path_analysis['change_frames']}")
            print(f"  Target char indices in transcript: {path_analysis['target_indices_in_transcript']}")
            print(f"  Target change frames: {path_analysis['target_change_frames']}")
            print(f"  Target blank frames: {path_analysis['target_blank_frames']}")
            
            if path_analysis["target_change_frames"] > 0:
                print(f"  Mean target change score: {path_analysis['mean_target_change_score']:.6f}")
            if path_analysis["target_blank_frames"] > 0:
                print(f"  Mean target blank score: {path_analysis['mean_target_blank_score']:.6f}")
            
            # Check merge_repeats
            if len(tracer.captured_data["merge_repeats_calls"]) > 0:
                merge_data = tracer.captured_data["merge_repeats_calls"][0]
                print(f"\nmerge_repeats result: {merge_data['result_count']} segments")
                
                # Find target in merge results
                for seg_result in merge_data["result"]:
                    if seg_result["label"] == config["target_char"]:
                        duration_ms = (seg_result["end"] - seg_result["start"]) * 20  # Assuming ~20ms per frame
                        print(f"  Target segment: [{seg_result['start']}, {seg_result['end']})")
                        print(f"    Duration: {seg_result['end'] - seg_result['start']} frames")
                        print(f"    Score: {seg_result['score']:.6f}")
                        break
        else:
            print("WARNING: emission not captured")
            path_analysis = None
        
        return {
            "sample_id": sample_id,
            "source_audio": {
                "path": str(source_path.relative_to(ROOT)),
                "sha256": sha256(source_path),
            },
            "position": config["position"],
            "target_char": config["target_char"],
            "sentence_text": config["sentence_text"],
            "window": config["window"],
            "whisperx_result": {
                "words_count": len(seg.get("words", [])),
                "chars_count": len(seg.get("chars", [])),
                "target_char_found": target_found,
            },
            "captured_calls": tracer.captured_data,
            "path_analysis": path_analysis,
        }
    
    finally:
        tracer.unwrap()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    
    print("="*80)
    print("ROUND 9: ACTUAL CTC PATH TRACE")
    print("="*80)
    
    # Trace sample_026 first
    sample_id = "sample_026"
    config = SAMPLES[sample_id]
    
    result = trace_sample(sample_id, config)
    
    if result:
        output_path = OUT / f"{sample_id}_actual_path_trace.json"
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, cls=CustomJSONEncoder))
        print(f"\nWrote results to {output_path}")
    else:
        print("\nERROR: Trace failed")
        return 1
    
    # Now trace sample_030
    sample_id = "sample_030"
    config = SAMPLES[sample_id]
    
    result = trace_sample(sample_id, config)
    
    if result:
        output_path = OUT / f"{sample_id}_actual_path_trace.json"
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, cls=CustomJSONEncoder))
        print(f"\nWrote results to {output_path}")
    else:
        print("\nERROR: Trace failed")
        return 1
    
    print("\n" + "="*80)
    print("DONE")
    print("="*80)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
