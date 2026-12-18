#!/usr/bin/env python3
"""
Round 2 Diagnostic: CTC acoustic analysis and detailed alignment tracing.

This script investigates the true root cause of the 21ms alignment anomaly
by examining CTC emissions, frame-level probabilities, and alignment internals.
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


def analyze_ctc_emissions(
    audio_path: Path,
    start_time: float,
    end_time: float,
    text: str,
    align_model,
    metadata,
):
    """Perform detailed CTC analysis on a specific time window."""
    
    print(f"\n{'='*80}")
    print(f"CTC Analysis: {repr(text)} at {start_time:.3f}s - {end_time:.3f}s")
    print(f"{'='*80}\n")
    
    # Extract audio segment
    audio_segment = extract_audio_segment(audio_path, start_time, end_time)
    print(f"Audio segment shape: {audio_segment.shape}")
    print(f"Audio segment duration: {len(audio_segment) / 16000:.3f}s")
    
    # Run alignment with character-level details
    span = {
        "text": text,
        "start": start_time,
        "end": end_time,
        "words": [],
    }
    
    aligned = align(
        [span],
        align_model,
        metadata,
        audio_segment,
        "cpu",
        return_char_alignments=True,
        print_progress=True,
    )
    
    # Extract results
    segments = aligned.get("segments", [])
    if not segments:
        print("ERROR: No segments returned!")
        return None
    
    segment = segments[0]
    words = segment.get("words", [])
    chars = segment.get("chars", [])
    
    print(f"\nAligned segment:")
    print(f"  Text: {repr(segment['text'])}")
    print(f"  Start: {segment['start']}")
    print(f"  End: {segment['end']}")
    print(f"  Duration: {segment['end'] - segment['start']:.3f}s")
    
    print(f"\nWords ({len(words)}):")
    for i, word in enumerate(words):
        print(f"  Word {i}: {repr(word.get('word'))}")
        print(f"    Start: {word.get('start')}")
        print(f"    End: {word.get('end')}")
        print(f"    Duration: {word.get('end', 0) - word.get('start', 0):.3f}s")
        print(f"    Score: {word.get('score')}")
    
    print(f"\nCharacter alignments ({len(chars)}):")
    for i, char in enumerate(chars):
        print(f"  Char {i}: {repr(char.get('char'))}")
        print(f"    Start: {char.get('start')}")
        print(f"    End: {char.get('end')}")
        if char.get('start') is not None and char.get('end') is not None:
            print(f"    Duration: {char['end'] - char['start']:.3f}s")
        print(f"    Score: {char.get('score')}")
        print(f"    Word index: {char.get('word-idx')}")
    
    return {
        "segment": segment,
        "words": words,
        "chars": chars,
    }


def analyze_frame_probabilities(
    audio_path: Path,
    start_time: float,
    end_time: float,
    target_chars: list,
    align_model,
    metadata,
):
    """Analyze frame-level probabilities for specific characters."""
    
    print(f"\n{'='*80}")
    print(f"Frame-level probability analysis")
    print(f"{'='*80}\n")
    
    # Extract audio
    audio_segment = extract_audio_segment(audio_path, start_time, end_time)
    
    # Get model internals
    dictionary = metadata["dictionary"]
    
    # This is a simplified analysis - in reality we'd need to hook into the model
    # For now, just document what we know
    print("Target characters and their token IDs:")
    for char in target_chars:
        token_id = dictionary.get(char)
        print(f"  {repr(char)}: token_id={token_id}")
    
    print("\nNote: Detailed frame-level analysis requires instrumenting the CTC model forward pass.")
    print("The emission matrix shape would be [batch, frames, num_tokens]")
    print(f"Expected frames for {end_time - start_time:.3f}s window: ~{int((end_time - start_time) * 50)}")
    print("(Based on 20ms hop length)")


def main():
    """Run comprehensive CTC diagnostic."""
    
    # Paths
    audio_path = Path("input/source/2014年12月N2听力.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Load alignment model
    print("Loading alignment model...")
    align_model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    print("Model loaded.\n")
    
    # Target window from 01_whisper
    target_start = 1741.040
    target_end = 1741.440
    
    print("="*80)
    print("TASK 1: Analyze original 400ms window from 01_whisper")
    print("="*80)
    
    result_original = analyze_ctc_emissions(
        audio_path,
        target_start,
        target_end,
        "2",
        align_model,
        metadata,
    )
    
    # Test expanded window
    print("\n" + "="*80)
    print("TASK 2: Test expanded window (1740.5 - 1742.0)")
    print("="*80)
    
    result_expanded = analyze_ctc_emissions(
        audio_path,
        1740.5,
        1742.0,
        "2",
        align_model,
        metadata,
    )
    
    # Test different text representations
    print("\n" + "="*80)
    print("TASK 3: Test different character representations")
    print("="*80)
    
    test_cases = [
        ("2", "ASCII digit"),
        ("に", "Hiragana"),
        ("二", "Kanji"),
        ("２", "Full-width digit"),
    ]
    
    for text, desc in test_cases:
        analyze_ctc_emissions(
            audio_path,
            target_start,
            target_end,
            text,
            align_model,
            metadata,
        )
    
    # Frame analysis
    print("\n" + "="*80)
    print("TASK 4: Frame-level analysis")
    print("="*80)
    
    analyze_frame_probabilities(
        audio_path,
        target_start,
        target_end,
        ["2", "に", "二", "２"],
        align_model,
        metadata,
    )
    
    # Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    if result_original:
        words = result_original["words"]
        if words:
            word = words[0]
            duration = word.get("end", 0) - word.get("start", 0)
            print(f"\nOriginal 400ms window:")
            print(f"  Aligned duration: {duration:.3f}s")
            print(f"  Score: {word.get('score')}")
    
    if result_expanded:
        words = result_expanded["words"]
        if words:
            word = words[0]
            duration = word.get("end", 0) - word.get("start", 0)
            print(f"\nExpanded 1500ms window:")
            print(f"  Aligned duration: {duration:.3f}s")
            print(f"  Score: {word.get('score')}")
    
    print("\nDiagnostic complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
