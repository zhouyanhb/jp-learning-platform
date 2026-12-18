#!/usr/bin/env python3
"""
Round 9b: Trace full sentence CTC alignment to understand duration inflation.

The previous experiment (trace_ctc_digit_inflation.py) showed that individual
digit windows produce very low CTC scores but short durations (30ms, 27ms).

However, production output shows 60ms and 80ms durations. This suggests the
inflation happens during full sentence alignment, not in isolated windows.

This script:
1. Extracts full sentence audio for both samples
2. Runs whisperx.align() on the complete sentence
3. Traces CTC emission and backtrack for the entire sentence
4. Analyzes how merge_repeats handles the target digit within context
5. Compares isolated vs contextual alignment results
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
        "sentence_text": "2 用事が終わったらまた来れば",
        "word_time_range": {"start": 1768.71, "end": 1768.77},
        "sentence_time_range": {"start": 1768.71, "end": 1771.5},
        "work_dir": "output/jlpt-n2/.work/20261113_105032_585579/2016年07月N2听力",
    },
    "sample_030": {
        "source": "input/source/2015年12月N2听力.mp3",
        "position": 332,
        "target_char": "1",
        "sentence_text": "1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良",
        "word_time_range": {"start": 1909.44, "end": 1909.52},
        "sentence_time_range": {"start": 1909.44, "end": 1918.33},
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


def extract_audio_segment(pcm, start_seconds, end_seconds):
    """Extract a time segment from full audio."""
    f1 = int(start_seconds * SAMPLE_RATE)
    f2 = int(end_seconds * SAMPLE_RATE)
    return pcm[f1:f2]


def analyze_alignment_result(res, target_char, target_start_in_window):
    """Analyze whisperx alignment result."""
    seg = res["segments"][0]
    
    analysis = {
        "segment_text": seg["text"],
        "words": [],
        "chars": [],
    }
    
    for w in seg.get("words", []):
        word_analysis = {
            "word": w["word"],
            "start": float(w["start"]),
            "end": float(w["end"]),
            "duration": float(w["end"]) - float(w["start"]),
            "score": float(w["score"]),
        }
        analysis["words"].append(word_analysis)
        
        if w["word"] == target_char:
            analysis["target_word"] = word_analysis
    
    for c in seg.get("chars", []):
        char_analysis = {
            "char": c["char"],
            "start": float(c["start"]) if "start" in c else None,
            "end": float(c["end"]) if "end" in c else None,
            "duration": (float(c["end"]) - float(c["start"])) if "start" in c and "end" in c else None,
            "score": float(c["score"]) if "score" in c else None,
        }
        analysis["chars"].append(char_analysis)
        
        if c["char"] == target_char and "start" in c and "end" in c:
            analysis["target_char"] = char_analysis
    
    return analysis


def trace_full_sentence(sample_id, config):
    """Trace CTC alignment for full sentence."""
    import whisperx
    from whisperx.alignment import get_trellis, backtrack, merge_repeats
    
    print(f"\n{'='*80}")
    print(f"TRACING FULL SENTENCE FOR {sample_id}")
    print(f"Position: {config['position']}")
    print(f"Target character: {repr(config['target_char'])}")
    print(f"Sentence: {repr(config['sentence_text'])}")
    print(f"{'='*80}\n")
    
    source_path = ROOT / config["source"]
    if not source_path.exists():
        print(f"ERROR: Source not found: {source_path}")
        return None
    
    print(f"Loading waveform from {source_path}...")
    pcm = load_waveform(source_path)
    print(f"Loaded {len(pcm)} samples ({len(pcm)/SAMPLE_RATE:.3f}s)")
    
    sent_start = config["sentence_time_range"]["start"]
    sent_end = config["sentence_time_range"]["end"]
    sent_duration = sent_end - sent_start
    
    print(f"\nExtracting sentence segment [{sent_start:.3f}s - {sent_end:.3f}s] ({sent_duration:.3f}s)...")
    sentence_audio = extract_audio_segment(pcm, sent_start, sent_end)
    print(f"Extracted {len(sentence_audio)} samples ({len(sentence_audio)/SAMPLE_RATE:.3f}s)")
    
    print(f"\nLoading alignment model...")
    model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    dictionary = metadata["dictionary"]
    blank_id = dictionary["<pad>"]
    target_id = dictionary[config["target_char"]]
    
    print(f"Target char '{config['target_char']}' -> id {target_id}")
    
    print(f"\nRunning whisperx.align() on full sentence...")
    audio_t = torch.from_numpy(sentence_audio).unsqueeze(0)
    
    res = whisperx.align(
        [{"start": 0.0, "end": sent_duration, "text": config["sentence_text"]}],
        model, metadata, audio_t, "cpu",
        return_char_alignments=True,
    )
    
    alignment_analysis = analyze_alignment_result(res, config["target_char"], None)
    
    print(f"\nWhisperX alignment result:")
    print(f"  Segment text: {repr(alignment_analysis['segment_text'])}")
    print(f"  Total words: {len(alignment_analysis['words'])}")
    print(f"  Total chars: {len(alignment_analysis['chars'])}")
    
    if "target_word" in alignment_analysis:
        tw = alignment_analysis["target_word"]
        print(f"\n  Target word '{config['target_char']}':")
        print(f"    Start: {tw['start']:.3f}s")
        print(f"    End: {tw['end']:.3f}s")
        print(f"    Duration: {tw['duration']*1000:.1f}ms")
        print(f"    Score: {tw['score']}")
    
    if "target_char" in alignment_analysis:
        tc = alignment_analysis["target_char"]
        print(f"\n  Target char '{config['target_char']}':")
        print(f"    Start: {tc['start']:.3f}s")
        print(f"    End: {tc['end']:.3f}s")
        print(f"    Duration: {tc['duration']*1000:.1f}ms")
        print(f"    Score: {tc['score']}")
    
    print(f"\nExtracting CTC emission matrix...")
    length = sentence_audio.shape[-1]
    wav = torch.from_numpy(sentence_audio)
    if length < 400:
        wav = torch.nn.functional.pad(wav, (0, 400 - length))
    wav = wav.unsqueeze(0)
    
    with torch.inference_mode():
        emissions = model(wav).logits
    
    emissions = torch.log_softmax(emissions, dim=-1)
    emission = emissions[0].cpu().detach()
    
    print(f"Emission shape: {emission.shape}")
    
    frame_rate = emission.shape[0] / sent_duration
    print(f"Frame rate: {frame_rate:.2f} Hz ({1000/frame_rate:.1f}ms per frame)")
    
    print(f"\nRunning CTC backtrack on full sentence...")
    tokens = list(range(1, len(dictionary)))
    trellis = get_trellis(emission, tokens, blank_id)
    path = backtrack(trellis, emission, tokens, blank_id)
    
    if path is None:
        print("ERROR: Backtrack returned None")
        backtrack_analysis = None
    else:
        print(f"Backtrack path length: {len(path)} frames")
        
        merged = merge_repeats(path, [config["sentence_text"]])
        
        print(f"\nmerge_repeats result: {len(merged)} segments")
        
        target_segments = []
        for seg in merged:
            if seg.label == config["target_char"]:
                target_segments.append(seg)
                print(f"  Found target segment: {repr(seg.label)} [{seg.start}, {seg.end}) score={seg.score:.6f}")
        
        if not target_segments:
            print("  WARNING: No target character segment found in merge_repeats!")
        
        target_frame_info = None
        if target_segments:
            seg = target_segments[0]
            duration_ms = (seg.end - seg.start) / frame_rate * 1000
            
            print(f"\n  Target segment details:")
            print(f"    Label: {repr(seg.label)}")
            print(f"    Start frame: {seg.start}")
            print(f"    End frame (exclusive): {seg.end}")
            print(f"    Duration: {seg.end - seg.start} frames ({duration_ms:.1f}ms)")
            print(f"    Score: {seg.score}")
            
            target_frame_info = {
                "label": seg.label,
                "start_frame": seg.start,
                "end_frame": seg.end,
                "duration_frames": seg.end - seg.start,
                "duration_ms": duration_ms,
                "score": float(seg.score),
                "start_time_in_window": seg.start / frame_rate,
                "end_time_in_window": seg.end / frame_rate,
            }
        
        backtrack_analysis = {
            "path_length": len(path),
            "total_segments": len(merged),
            "target_segments": target_frame_info,
        }
    
    print(f"\nComparing with production output...")
    production_word_start = config["word_time_range"]["start"]
    production_word_end = config["word_time_range"]["end"]
    production_duration_ms = (production_word_end - production_word_start) * 1000
    
    print(f"  Production word: [{production_word_start:.3f}, {production_word_end:.3f}] ({production_duration_ms:.1f}ms)")
    
    if backtrack_analysis and backtrack_analysis.get("target_segments"):
        ts = backtrack_analysis["target_segments"]
        backtrack_start_abs = sent_start + ts["start_time_in_window"]
        backtrack_end_abs = sent_start + ts["end_time_in_window"]
        
        print(f"  Backtrack (contextual): [{backtrack_start_abs:.3f}, {backtrack_end_abs:.3f}] ({ts['duration_ms']:.1f}ms)")
        print(f"  Difference: {(ts['duration_ms'] - production_duration_ms):.1f}ms")
    
    return {
        "sample_id": sample_id,
        "source_audio": {
            "path": str(source_path.relative_to(ROOT)),
            "sha256": sha256(source_path),
        },
        "position": config["position"],
        "target_char": config["target_char"],
        "sentence_text": config["sentence_text"],
        "sentence_window": {
            "start": sent_start,
            "end": sent_end,
            "duration": sent_duration,
        },
        "word_window_production": config["word_time_range"],
        "alignment_analysis": alignment_analysis,
        "backtrack_analysis": backtrack_analysis,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    
    print("="*80)
    print("ROUND 9b: FULL SENTENCE CTC ALIGNMENT TRACING")
    print("="*80)
    
    results = []
    
    for sample_id, config in SAMPLES.items():
        result = trace_full_sentence(sample_id, config)
        if result:
            results.append(result)
    
    payload = {
        "round": "9b",
        "purpose": "Trace full sentence CTC alignment to understand digit duration inflation",
        "method": "Run whisperx.align() on complete sentence, analyze merge_repeats for target character",
        "samples": results,
    }
    
    output_path = OUT / "full_sentence_alignment_tracing.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nWrote results to {output_path}")
    
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    for result in results:
        sample_id = result["sample_id"]
        print(f"\n{sample_id}:")
        print(f"  Sentence: {repr(result['sentence_text'][:50])}...")
        print(f"  Target: {repr(result['target_char'])}")
        
        if result["backtrack_analysis"] and result["backtrack_analysis"].get("target_segments"):
            ts = result["backtrack_analysis"]["target_segments"]
            print(f"  Contextual backtrack duration: {ts['duration_ms']:.1f}ms")
            print(f"  Production duration: {(result['word_window_production']['end'] - result['word_window_production']['start']) * 1000:.1f}ms")
        else:
            print(f"  Target segment not found in backtrack")


if __name__ == "__main__":
    sys.exit(main() or 0)
