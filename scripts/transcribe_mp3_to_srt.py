#!/usr/bin/env python3
"""Transcribe MP3 audio to SRT subtitle file.

Usage:
    python scripts/transcribe_mp3_to_srt.py <input.mp3> [--output <output.srt>]
    
Example:
    python scripts/transcribe_mp3_to_srt.py "input/source/2025年12月N2听力.mp3"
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


def transcribe_audio(
    input_path: Path,
    output_directory: Path | None = None,
    model_size: str = "medium",
) -> Path:
    """Transcribe audio file to SRT subtitle."""
    
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")
    
    if output_directory is None:
        output_directory = Path("output")
    
    output_directory.mkdir(parents=True, exist_ok=True)
    
    print(f"Loading audio: {input_path}")
    print(f"Output directory: {output_directory}")
    print(f"Whisper model: {model_size}")
    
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
    print("\nStarting transcription pipeline...")
    
    request = SubtitlePipelineRequest(
        input_path=input_path,
        output_directory=output_directory,
    )
    
    result = runner.run(request)
    
    elapsed = time() - start_time
    print(f"\n✓ Transcription completed in {elapsed:.2f} seconds")
    
    # Return first output path (assuming single file input)
    return result.items[0].output_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Transcribe MP3 audio to SRT subtitle file"
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Input audio file (MP3, WAV, etc.)",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("output"),
        help="Output directory for SRT file (default: output/)",
    )
    parser.add_argument(
        "--model",
        "-m",
        default="medium",
        choices=["tiny", "base", "small", "medium", "large"],
        help="Whisper model size (default: medium)",
    )
    
    args = parser.parse_args()
    
    try:
        output_path = transcribe_audio(
            input_path=args.input,
            output_directory=args.output,
            model_size=args.model,
        )
        print(f"\n✓ SRT file generated: {output_path}")
        return 0
    except Exception as error:
        print(f"\n✗ Error: {error}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
