#!/usr/bin/env python3
"""
Round 2 Diagnostic (Fixed): CTC acoustic analysis with relative time coordinates.
"""

import sys
import json
import numpy as np
from pathlib import Path
import torch

sys.path.insert(0, str(Path(__file__).parent / "src"))

import whisperx
from whisperx.alignment import align


def extract_audio_segment(audio_path: Path, start_sec: float, end_sec: float) -> np.ndarray:
    """Extract a time segment from audio file."""
    audio = whisperx.load_audio(str(audio_path))
    
    # whisperx.load_audio returns audio at 16kHz
    sample_rate = 16000
    start_sample = int(start_sec * sample_rate)
    end_sample = int(end_sec * sample_rate)
    
    return audio[start_sample:end_sample]


def analyze_alignment(
    audio_path: Path,
    segment_start: float,
    segment_end: float,
    text: str,
    align_model,
    metadata,
    use_relative_time: bool = True,
):
    """Analyze alignment with proper time handling."""
    
    print(f"\n{'='*80}")
    print(f"Analysis: {repr(text)} at {segment_start:.3f}s - {segment_end:.3f}s")
    print(f"Relative time mode: {use_relative_time}")
    print(f"{'='*80}\n")
    
    # Extract audio segment
    audio_segment = extract_audio_segment(audio_path, segment_start, segment_end)
    actual_duration = len(audio_segment) / 16000
    print(f"Audio segment duration: {actual_duration:.3f}s")
    
    # Prepare span with appropriate time coordinates
    if use_relative_time:
        # Use 0-based relative time
        span_start = 0.0
        span_end = actual_duration
    else:
        # Use absolute time
        span_start = segment_start
        span_end = segment_end
    
    span = {
        "text": text,
        "start": span_start,
        "end": span_end,
        "words": [],
    }
    
    print(f"Span passed to aligner: start={span_start:.3f}, end={span_end:.3f}")
    
    # Run alignment
    aligned = align(
        [span],
        align_model,
        metadata,
        audio_segment,
        "cpu",
        return_char_alignments=True,
        print_progress=False,
    )
    
    # Extract results
    segments = aligned.get("segments", [])
    if not segments:
        print("ERROR: No segments returned!")
        return None
    
    segment = segments[0]
    words = segment.get("words", [])
    chars = segment.get("chars", [])
    
    print(f"\nResult:")
    print(f"  Text: {repr(segment['text'])}")
    print(f"  Start: {segment['start']:.3f}")
    print(f"  End: {segment['end']:.3f}")
    print(f"  Duration: {segment['end'] - segment['start']:.3f}s")
    
    if words:
        word = words[0]
        print(f"\n  Word: {repr(word.get('word'))}")
        print(f"    Start: {word.get('start')}")
        print(f"    End: {word.get('end')}")
        if word.get('start') is not None and word.get('end') is not None:
            print(f"    Duration: {word['end'] - word['start']:.3f}s")
        print(f"    Score: {word.get('score')}")
    
    if chars:
        print(f"\n  Characters aligned: {len(chars)}")
        for i, char in enumerate(chars[:5]):  # Show first 5
            print(f"    Char {i}: {repr(char.get('char'))} "
                  f"[{char.get('start')}, {char.get('end')}] score={char.get('score')}")
    
    return {
        "segment": segment,
        "words": words,
        "chars": chars,
    }


def main():
    """Run diagnostic with proper time handling."""
    
    audio_path = Path("input/source/2014年12月N2听力.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Load model
    print("Loading alignment model...")
    align_model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    print("Model loaded.\n")
    
    # Target window
    target_start = 1741.040
    target_end = 1741.440
    
    print("="*80)
    print("TEST 1: Original 400ms window with RELATIVE time (0-based)")
    print("="*80)
    
    result_rel = analyze_alignment(
        audio_path,
        target_start,
        target_end,
        "2",
        align_model,
        metadata,
        use_relative_time=True,
    )
    
    print("\n" + "="*80)
    print("TEST 2: Original 400ms window with ABSOLUTE time")
    print("="*80)
    
    result_abs = analyze_alignment(
        audio_path,
        target_start,
        target_end,
        "2",
        align_model,
        metadata,
        use_relative_time=False,
    )
    
    print("\n" + "="*80)
    print("TEST 3: Expanded window (1740.5 - 1742.0) with RELATIVE time")
    print("="*80)
    
    result_expanded = analyze_alignment(
        audio_path,
        1740.5,
        1742.0,
        "2",
        align_model,
        metadata,
        use_relative_time=True,
    )
    
    # Test different characters
    print("\n" + "="*80)
    print("TEST 4: Different character representations (relative time)")
    print("="*80)
    
    test_chars = [
        ("2", "ASCII digit"),
        ("に", "Hiragana ni"),
        ("二", "Kanji two"),
        ("２", "Full-width 2"),
    ]
    
    for char, desc in test_chars:
        analyze_alignment(
            audio_path,
            target_start,
            target_end,
            char,
            align_model,
            metadata,
            use_relative_time=True,
        )
    
    # Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    if result_rel and result_rel["words"]:
        word = result_rel["words"][0]
        duration = word.get("end", 0) - word.get("start", 0)
        print(f"\nRelative time (0-based):")
        print(f"  Duration: {duration:.3f}s")
        print(f"  Score: {word.get('score')}")
    
    if result_expanded and result_expanded["words"]:
        word = result_expanded["words"][0]
        duration = word.get("end", 0) - word.get("start", 0)
        print(f"\nExpanded window (1.5s):")
        print(f"  Duration: {duration:.3f}s")
        print(f"  Score: {word.get('score')}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
