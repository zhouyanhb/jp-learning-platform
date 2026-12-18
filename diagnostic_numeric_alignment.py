#!/usr/bin/env python3
"""
Diagnostic experiment: Test WhisperX alignment with numeric and non-numeric characters.

This script tests the alignment behavior for:
- ASCII digit "2"
- Hiragana "に"
- Kanji "二"
- A control hiragana character

It uses the audio sample from stable_id: 2014年12月N2听力_nov13_663f6743_295_296
"""

import sys
import json
from pathlib import Path

import whisperx
import torch
from dataclasses import asdict

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter


def create_test_span(text: str, start: float, end: float) -> dict:
    """Create a test span for alignment."""
    return {
        "text": text,
        "start": start,
        "end": end,
        "words": [],
    }


def test_alignment_with_character(
    audio_path: Path,
    test_char: str,
    start_time: float,
    end_time: float,
    device: str = "cpu",
) -> dict:
    """Test alignment with a single character."""
    print(f"\n{'='*60}")
    print(f"Testing character: {repr(test_char)}")
    print(f"Time window: {start_time:.3f}s - {end_time:.3f}s")
    print(f"{'='*60}\n")
    
    # Load audio
    audio = whisperx.load_audio(str(audio_path))
    
    # Load model
    align_model, metadata = whisperx.load_align_model(
        language_code="ja",
        device=device,
    )
    
    # Check character in dictionary
    dictionary = metadata.get("dictionary", {})
    in_dict = test_char in dictionary
    print(f"Character in dictionary: {in_dict}")
    if in_dict:
        print(f"Token IDs: {dictionary[test_char]}")
    
    # Create test span
    test_span = create_test_span(test_char, start_time, end_time)
    
    # Run alignment
    print("\nRunning alignment...")
    aligned = whisperx.align(
        [test_span],
        align_model,
        metadata,
        audio,
        device,
    )
    
    # Extract results
    segments = aligned.get("segments", [])
    if not segments:
        print("ERROR: No segments returned!")
        return {"error": "No segments returned"}
    
    segment = segments[0]
    words = segment.get("words", [])
    
    print(f"\nAlignment result:")
    print(f"  Text: {repr(segment.get('text'))}")
    print(f"  Start: {segment.get('start')}")
    print(f"  End: {segment.get('end')}")
    print(f"  Number of words: {len(words)}")
    
    word_results = []
    for i, word in enumerate(words):
        word_info = {
            "index": i,
            "text": word.get("word"),
            "start": word.get("start"),
            "end": word.get("end"),
            "score": word.get("score"),
            "probability": word.get("probability"),
        }
        word_results.append(word_info)
        print(f"\n  Word {i}:")
        print(f"    Text: {repr(word.get('word'))}")
        print(f"    Start: {word.get('start')}")
        print(f"    End: {word.get('end')}")
        print(f"    Score: {word.get('score')}")
        print(f"    Probability: {word.get('probability')}")
        duration = word.get("end", 0) - word.get("start", 0)
        print(f"    Duration: {duration:.3f}s")
    
    return {
        "character": test_char,
        "in_dictionary": in_dict,
        "token_ids": dictionary.get(test_char) if in_dict else None,
        "segments": segments,
        "words": word_results,
    }


def main():
    """Run the diagnostic experiment."""
    audio_path = Path("experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/audio/sample_028.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Use the time window from the manifest
    # left_sentence_start: 1741.04, left_sentence_end: 1741.061
    # But the audio file starts at 1739.04, so we need to adjust
    audio_start = 1739.04
    target_start = 1741.04
    target_end = 1741.061
    
    # Convert to audio file relative time
    relative_start = target_start - audio_start
    relative_end = target_end - audio_start
    
    print(f"Audio file: {audio_path}")
    print(f"Audio file starts at: {audio_start}s")
    print(f"Target time in original: {target_start}s - {target_end}s")
    print(f"Relative time in audio file: {relative_start:.3f}s - {relative_end:.3f}s")
    
    # Test different characters
    test_characters = [
        ("2", "ASCII digit 2"),
        ("に", "Hiragana ni"),
        ("二", "Kanji two"),
        ("あ", "Hiragana a (control)"),
    ]
    
    results = []
    for char, desc in test_characters:
        result = test_alignment_with_character(
            audio_path,
            char,
            relative_start,
            relative_end,
        )
        result["description"] = desc
        results.append(result)
    
    # Summary
    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}\n")
    
    for result in results:
        char = result.get("character", "?")
        desc = result.get("description", "?")
        in_dict = result.get("in_dictionary", False)
        
        print(f"{desc} ({repr(char)}):")
        print(f"  In dictionary: {in_dict}")
        
        if "error" in result:
            print(f"  ERROR: {result['error']}")
        elif result.get("words"):
            word = result["words"][0]
            print(f"  Aligned text: {repr(word['text'])}")
            print(f"  Duration: {word['end'] - word['start']:.3f}s")
            print(f"  Score: {word['score']}")
        else:
            print(f"  No words returned")
        print()
    
    # Save detailed results
    output_path = Path("numeric_alignment_diagnostic_results.json")
    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    
    print(f"\nDetailed results saved to: {output_path}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
