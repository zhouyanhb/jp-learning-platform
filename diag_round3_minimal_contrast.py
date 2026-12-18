#!/usr/bin/env python3
"""
Round 3 Minimal Contrast Experiment: Align digits in human-confirmed window.

Based on human listening verification:
- Digit "2" is actually located at 1740.500-1741.040 (540ms)
- Original Whisper window 1741.040-1741.440 is silent
- This experiment tests alignment on the CORRECT audio window
"""

import sys
import json
import numpy as np
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

import whisperx
from whisperx.alignment import align


def extract_audio_segment(audio_path: Path, start_sec: float, end_sec: float) -> np.ndarray:
    """Extract a time segment from audio file."""
    audio = whisperx.load_audio(str(audio_path))
    sample_rate = 16000
    start_sample = int(start_sec * sample_rate)
    end_sample = int(end_sec * sample_rate)
    return audio[start_sample:end_sample]


def align_text(
    audio_path: Path,
    absolute_start: float,
    absolute_end: float,
    text: str,
    align_model,
    metadata,
    test_label: str,
):
    """Align a text string in a specific time window."""
    
    print(f"\n{'='*80}")
    print(f"Test: {test_label}")
    print(f"Text: {repr(text)}")
    print(f"Absolute time: {absolute_start:.3f}s - {absolute_end:.3f}s")
    print(f"{'='*80}\n")
    
    # Extract audio segment
    audio_segment = extract_audio_segment(audio_path, absolute_start, absolute_end)
    actual_duration = len(audio_segment) / 16000
    
    print(f"Audio duration: {actual_duration:.3f}s")
    print(f"Audio samples: {len(audio_segment)}")
    
    # Use RELATIVE time (0-based) for WhisperX
    span = {
        "text": text,
        "start": 0.0,
        "end": actual_duration,
        "words": [],
    }
    
    print(f"Span for aligner: start=0.000, end={actual_duration:.3f}")
    
    # Run alignment with character-level details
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
    
    print(f"\nWhisperX Raw Result:")
    print(f"  Segment text: {repr(segment['text'])}")
    print(f"  Segment start: {segment['start']:.3f}")
    print(f"  Segment end: {segment['end']:.3f}")
    print(f"  Segment duration: {segment['end'] - segment['start']:.3f}s")
    
    if words:
        word = words[0]
        print(f"\n  Word: {repr(word.get('word'))}")
        print(f"    Start: {word.get('start')}")
        print(f"    End: {word.get('end')}")
        if word.get('start') is not None and word.get('end') is not None:
            duration = word['end'] - word['start']
            print(f"    Duration: {duration:.3f}s")
            print(f"    Duration (ms): {duration*1000:.1f}ms")
        print(f"    Score: {word.get('score')}")
        print(f"    Score type: {type(word.get('score'))}")
    else:
        print("\n  No words returned!")
    
    if chars:
        print(f"\n  Character alignments ({len(chars)}):")
        for i, char in enumerate(chars):
            char_start = char.get('start')
            char_end = char.get('end')
            char_score = char.get('score')
            
            print(f"    Char {i}: {repr(char.get('char'))}")
            if char_start is not None and char_end is not None:
                print(f"      Start: {char_start:.3f}")
                print(f"      End: {char_end:.3f}")
                print(f"      Duration: {char_end - char_start:.3f}s ({(char_end - char_start)*1000:.1f}ms)")
            else:
                print(f"      Start: {char_start}")
                print(f"      End: {char_end}")
            print(f"      Score: {char_score}")
    else:
        print("\n  No character alignments returned!")
    
    # Calculate absolute times
    if words and words[0].get('start') is not None and words[0].get('end') is not None:
        word_start_rel = words[0]['start']
        word_end_rel = words[0]['end']
        word_start_abs = absolute_start + word_start_rel
        word_end_abs = absolute_start + word_end_rel
        
        print(f"\n  Absolute time mapping:")
        print(f"    Word start (absolute): {word_start_abs:.3f}s")
        print(f"    Word end (absolute): {word_end_abs:.3f}s")
        print(f"    Window start (absolute): {absolute_start:.3f}s")
        print(f"    Window end (absolute): {absolute_end:.3f}s")
        print(f"    Offset from window start: {word_start_rel:.3f}s")
    
    return {
        "test_label": test_label,
        "text": text,
        "input_window": {
            "absolute_start": absolute_start,
            "absolute_end": absolute_end,
            "relative_start": 0.0,
            "relative_end": actual_duration,
        },
        "segment": segment,
        "words": words,
        "chars": chars,
    }


def main():
    """Run minimal contrast experiment on human-confirmed window."""
    
    audio_path = Path("input/source/2014年12月N2听力.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Load alignment model
    print("Loading alignment model...")
    align_model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    print("Model loaded.\n")
    
    # Human-confirmed window containing digit "2"
    human_confirmed_start = 1740.500
    human_confirmed_end = 1741.040
    
    print("="*80)
    print("ROUND 3: MINIMAL CONTRAST EXPERIMENT")
    print("="*80)
    print(f"\nHuman-confirmed digit location: {human_confirmed_start:.3f}s - {human_confirmed_end:.3f}s")
    print(f"Duration: {human_confirmed_end - human_confirmed_start:.3f}s")
    print(f"\nComparing with historical results:")
    print(f"  Historical: 1741.040-1741.440 (400ms) → 21ms, score=0.0")
    print(f"  This experiment: {human_confirmed_start:.3f}-{human_confirmed_end:.3f} ({(human_confirmed_end-human_confirmed_start)*1000:.0f}ms)")
    
    # Test all four character representations
    test_cases = [
        ("2", "ASCII digit"),
        ("に", "Hiragana 'ni'"),
        ("二", "Kanji 'two'"),
        ("２", "Full-width digit"),
    ]
    
    results = []
    
    for char, desc in test_cases:
        result = align_text(
            audio_path,
            human_confirmed_start,
            human_confirmed_end,
            char,
            align_model,
            metadata,
            test_label=desc,
        )
        if result:
            results.append(result)
    
    # Summary comparison
    print("\n" + "="*80)
    print("SUMMARY: Comparison with Historical Results")
    print("="*80)
    
    print(f"\nHistorical result (silent window 1741.040-1741.440):")
    print(f"  All characters → 21ms, score=0.0")
    
    print(f"\nCurrent results (human-confirmed window {human_confirmed_start:.3f}-{human_confirmed_end:.3f}):")
    
    for result in results:
        words = result["words"]
        if words:
            word = words[0]
            duration = word.get("end", 0) - word.get("start", 0)
            score = word.get("score")
            
            print(f"\n  {result['test_label']} ({repr(result['text'])}):")
            print(f"    Duration: {duration:.3f}s ({duration*1000:.1f}ms)")
            print(f"    Score: {score}")
            
            # Check if still 20-21ms
            if 0.019 <= duration <= 0.022:
                print(f"    ⚠️  Still in 20-21ms range!")
            elif duration > 0.022:
                print(f"    ✓ Duration increased beyond 21ms")
            
            # Check score
            if score == 0.0:
                print(f"    ⚠️  Score still 0.0")
            elif score is not None and score > 0:
                print(f"    ✓ Score is non-zero")
        else:
            print(f"\n  {result['test_label']} ({repr(result['text'])}):")
            print(f"    ⚠️  No alignment result!")
    
    print("\n" + "="*80)
    print("EXPERIMENT COMPLETE")
    print("="*80)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
