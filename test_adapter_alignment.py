#!/usr/bin/env python3
"""
Test the project's WhisperXAlignerAdapter with numeric and control characters.
"""

import sys
from pathlib import Path
from dataclasses import dataclass

sys.path.insert(0, str(Path(__file__).parent / "src"))

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from jp_learning_platform.workflow.whisperx_alignment_stage import WhisperXAlignmentRequest


def create_test_segment(text: str, start: float, end: float, position: int = 0) -> Segment:
    """Create a test segment with a single word."""
    word = Word(
        text=text,
        time_range=TimeRange(start, end),
        confidence=None,
    )
    sentence = Sentence(
        text=text,
        time_range=TimeRange(start, end),
        words=(word,),
        asr_boundary_word_indexes=(),
    )
    return Segment(
        position=position,
        text=text,
        time_range=TimeRange(start, end),
        sentences=(sentence,),
    )


def test_adapter_with_character(
    adapter: WhisperXAlignerAdapter,
    audio_path: Path,
    test_char: str,
    start_time: float,
    end_time: float,
) -> dict:
    """Test the adapter with a single character."""
    print(f"\n{'='*60}")
    print(f"Testing character: {repr(test_char)}")
    print(f"Time window: {start_time:.3f}s - {end_time:.3f}s")
    print(f"{'='*60}\n")
    
    # Create test segment
    segment = create_test_segment(test_char, start_time, end_time, position=0)
    
    # Create request
    request = WhisperXAlignmentRequest(
        source_path=audio_path,
        working_directory=Path("."),
        run_id="diagnostic",
        segments=(segment,),
    )
    
    # Run alignment
    print("Running adapter alignment...")
    alignment = adapter.align(request)
    
    # Extract results
    if not alignment.segments:
        print("ERROR: No segments returned!")
        return {"error": "No segments returned"}
    
    aligned_segment = alignment.segments[0]
    
    print(f"\nAligned segment:")
    print(f"  Text: {repr(aligned_segment.text)}")
    print(f"  Time range: {aligned_segment.time_range.start_seconds:.3f}s - "
          f"{aligned_segment.time_range.end_seconds:.3f}s")
    print(f"  Duration: {aligned_segment.time_range.duration_seconds:.3f}s")
    
    # Check words
    if aligned_segment.sentences:
        sentence = aligned_segment.sentences[0]
        print(f"\n  Words in sentence:")
        
        word_results = []
        for i, word in enumerate(sentence.words):
            word_info = {
                "index": i,
                "text": word.text,
                "start": word.time_range.start_seconds,
                "end": word.time_range.end_seconds,
                "duration": word.time_range.duration_seconds,
                "confidence": word.confidence,
            }
            word_results.append(word_info)
            print(f"\n    Word {i}:")
            print(f"      Text: {repr(word.text)}")
            print(f"      Start: {word.time_range.start_seconds:.3f}s")
            print(f"      End: {word.time_range.end_seconds:.3f}s")
            print(f"      Duration: {word.time_range.duration_seconds:.3f}s")
            print(f"      Confidence: {word.confidence}")
        
        return {
            "character": test_char,
            "aligned_text": aligned_segment.text,
            "segment_time_range": {
                "start": aligned_segment.time_range.start_seconds,
                "end": aligned_segment.time_range.end_seconds,
                "duration": aligned_segment.time_range.duration_seconds,
            },
            "words": word_results,
        }
    
    return {"character": test_char, "error": "No sentence or words"}


def main():
    """Run the adapter diagnostic experiment."""
    audio_path = Path("experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/audio/sample_028.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Use the time window from the manifest
    # Original: 1741.04s - 1741.061s
    # Audio file starts at 1739.04s, so relative: 2.0s - 2.021s
    audio_start = 1739.04
    target_start = 1741.04
    target_end = 1741.061
    
    relative_start = target_start - audio_start
    relative_end = target_end - audio_start
    
    print(f"Audio file: {audio_path}")
    print(f"Target time in original: {target_start}s - {target_end}s")
    print(f"Relative time in audio file: {relative_start:.3f}s - {relative_end:.3f}s")
    
    # Create adapter
    adapter = WhisperXAlignerAdapter(device="cpu", language_code="ja")
    
    # Test different characters
    test_characters = [
        ("2", "ASCII digit 2"),
        ("に", "Hiragana ni"),
        ("二", "Kanji two"),
        ("あ", "Hiragana a (control)"),
    ]
    
    results = []
    for char, desc in test_characters:
        result = test_adapter_with_character(
            adapter,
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
        
        print(f"{desc} ({repr(char)}):")
        
        if "error" in result:
            print(f"  ERROR: {result['error']}")
        else:
            print(f"  Aligned text: {repr(result['aligned_text'])}")
            print(f"  Segment duration: {result['segment_time_range']['duration']:.3f}s")
            
            if result.get("words"):
                word = result["words"][0]
                print(f"  Word duration: {word['duration']:.3f}s")
                print(f"  Word confidence: {word['confidence']}")
            else:
                print(f"  No words")
        print()
    
    # Save results
    import json
    output_path = Path("adapter_alignment_diagnostic_results.json")
    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    
    print(f"\nDetailed results saved to: {output_path}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
