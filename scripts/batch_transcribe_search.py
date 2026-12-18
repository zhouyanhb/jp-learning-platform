#!/usr/bin/env python3
"""Batch transcribe MP3 files and search for specific text.

Usage:
    python scripts/batch_transcribe_search.py <search_terms>
    
Example:
    python scripts/batch_transcribe_search.py "パンフレット,地域の林業,講義"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from time import time

from jp_learning_platform.application import SubtitlePipelineRequest
from jp_learning_platform.infrastructure.audio_loader import AudioLoader
from jp_learning_platform.infrastructure.faster_whisper_transcriber import (
    FasterWhisperTranscriber,
)
from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
from jp_learning_platform.workflow.subtitle_pipeline_runner import SubtitlePipelineRunner


def search_srt_file(srt_path: Path, search_terms: list[str]) -> list[dict]:
    """Search for terms in SRT file."""
    matches = []
    try:
        content = srt_path.read_text(encoding="utf-8")
    except Exception as e:
        return []
    
    lines = content.split("\n")
    current_entry = []
    entry_num = ""
    timestamp = ""
    
    for line in lines:
        if line.strip().isdigit():
            entry_num = line.strip()
            current_entry = [line]
        elif "-->" in line:
            timestamp = line.strip()
            current_entry.append(line)
        elif line.strip() == "":
            if current_entry:
                text = " ".join(current_entry[2:])
                for term in search_terms:
                    if term in text:
                        matches.append({
                            "file": srt_path.name,
                            "entry": entry_num,
                            "timestamp": timestamp,
                            "text": text,
                            "matched_term": term,
                        })
            current_entry = []
            timestamp = ""
            entry_num = ""
        else:
            current_entry.append(line)
    
    return matches


def transcribe_and_search(
    input_path: Path,
    output_directory: Path,
    search_terms: list[str],
    model_size: str = "tiny",
) -> list[dict]:
    """Transcribe audio file and search for terms."""
    
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")
    
    output_directory.mkdir(parents=True, exist_ok=True)
    
    # Check if SRT already exists
    srt_path = output_directory / f"{input_path.stem}.srt"
    if srt_path.exists():
        print(f"  Found existing SRT: {srt_path.name}")
        return search_srt_file(srt_path, search_terms)
    
    print(f"  Transcribing: {input_path.name}...")
    
    # Initialize components
    audio_loader = AudioLoader()
    transcriber = FasterWhisperTranscriber(
        model_size=model_size,
        language="ja",
        vad_filter=True,
    )
    builder = WordSubtitleBuilder()
    writer = SrtSubtitleWriter(output_directory=output_directory)
    
    # Create runner
    runner = SubtitlePipelineRunner(
        audio_loader=audio_loader,
        transcriber=transcriber,
        builder=builder,
        writer=writer,
    )
    
    # Run pipeline
    start_time = time()
    
    request = SubtitlePipelineRequest(
        input_path=input_path,
        output_directory=output_directory,
    )
    
    result = runner.run(request)
    
    elapsed = time() - start_time
    print(f"  Completed in {elapsed:.2f} seconds")
    
    # Search the newly created SRT
    return search_srt_file(srt_path, search_terms)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Batch transcribe MP3 files and search for text"
    )
    parser.add_argument(
        "terms",
        type=str,
        help="Comma-separated search terms (e.g., 'パンフレット,地域の林業')",
    )
    parser.add_argument(
        "--input-dir",
        "-i",
        type=Path,
        default=Path("input/source"),
        help="Input directory containing MP3 files",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        default=Path("output/subtitles"),
        help="Output directory for SRT files",
    )
    parser.add_argument(
        "--model",
        "-m",
        default="tiny",
        choices=["tiny", "base", "small", "medium", "large"],
        help="Whisper model size (default: tiny for speed)",
    )
    
    args = parser.parse_args()
    
    search_terms = [term.strip() for term in args.terms.split(",")]
    
    print(f"Search terms: {search_terms}")
    print(f"Input directory: {args.input_dir}")
    print(f"Output directory: {args.output_dir}")
    print(f"Model: {args.model}\n")
    
    # Find all MP3 files
    mp3_files = sorted(args.input_dir.glob("*.mp3"))
    
    if not mp3_files:
        print(f"No MP3 files found in {args.input_dir}")
        return 1
    
    print(f"Found {len(mp3_files)} MP3 files\n")
    
    all_matches = []
    
    for i, mp3_file in enumerate(mp3_files, 1):
        print(f"[{i}/{len(mp3_files)}] Processing {mp3_file.name}")
        
        try:
            matches = transcribe_and_search(
                input_path=mp3_file,
                output_directory=args.output_dir,
                search_terms=search_terms,
                model_size=args.model,
            )
            
            if matches:
                all_matches.extend(matches)
                print(f"  ✓ Found {len(matches)} matches")
            else:
                print(f"  No matches")
        
        except Exception as error:
            print(f"  ✗ Error: {error}")
        
        print()
    
    # Report results
    print("\n" + "=" * 80)
    print("SEARCH RESULTS")
    print("=" * 80 + "\n")
    
    if not all_matches:
        print(f"No matches found for terms: {search_terms}")
        return 0
    
    print(f"Found {len(all_matches)} total matches:\n")
    
    for m in all_matches:
        print(f"[{m['file']}] Entry {m['entry']} @ {m['timestamp']}")
        print(f"  Matched: '{m['matched_term']}'")
        print(f"  Text: {m['text']}")
        print()
    
    return 0


if __name__ == "__main__":
    sys.exit(main())