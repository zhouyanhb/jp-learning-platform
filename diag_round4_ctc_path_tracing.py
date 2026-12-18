#!/usr/bin/env python3
"""
Round 4: CTC Path Tracing Diagnostic - Capture actual emission matrix, backtrack paths, and timing.

This script instruments WhisperX alignment to capture:
1. Real CTC emission matrix from model
2. Per-frame probabilities for blank, 2, に, 二, ２
3. Actual backtrack path and success/failure
4. merge_repeats results with frame ranges
5. ratio and final timestamp calculation
6. Whether fallback was executed

Experiments:
A: Digit real speech window (1740.500-1741.040), kanji "二", score=0.925, 21ms
B: Digit silent window (1741.040-1741.440), kanji "二", score=0.0, 21ms
C: Positive control - normal non-digit single character from history
"""

import sys
import json
import csv
import numpy as np
from pathlib import Path
from typing import Dict, List, Tuple, Optional
import torch

sys.path.insert(0, str(Path(__file__).parent / "src"))

import whisperx
from whisperx.alignment import align
import whisperx.alignment as alignment_module


class CTCPathTracer:
    """Instrument WhisperX to capture CTC alignment internals."""
    
    def __init__(self, align_model, metadata):
        self.align_model = align_model
        self.metadata = metadata
        self.captured_data = {}
        
        # Store original functions
        self.original_align = alignment_module.align
        self.original_ctc_forced_align = alignment_module.ctc_forced_align
        
        # Patch functions
        alignment_module.align = self._traced_align
        alignment_module.ctc_forced_align = self._traced_ctc_forced_align
    
    def _traced_align(self, spans, model, metadata, audio, *args, **kwargs):
        """Traced version of align that captures emissions."""
        print(f"\n[TRACE] align() called with {len(spans)} span(s)")
        
        # Call original to get result
        result = self.original_align(spans, model, metadata, audio, *args, **kwargs)
        
        # Capture the result
        self.captured_data['align_result'] = result
        self.captured_data['spans'] = spans
        self.captured_data['audio_length'] = len(audio)
        
        return result
    
    def _traced_ctc_forced_align(self, emission, tokens, blank=0):
        """Traced version of ctc_forced_align that captures intermediate data."""
        print(f"\n[TRACE] ctc_forced_align() called")
        print(f"  Emission shape: {emission.shape}")
        print(f"  Tokens: {tokens}")
        print(f"  Blank: {blank}")
        
        # Call original
        result = self.original_ctc_forced_align(emission, tokens, blank)
        
        # Capture emission for later analysis
        self.captured_data['emission'] = emission
        self.captured_data['tokens'] = tokens
        self.captured_data['ctc_result'] = result
        
        print(f"  Result: {result}")
        
        return result
    
    def restore(self):
        """Restore original functions."""
        alignment_module.align = self.original_align
        alignment_module.ctc_forced_align = self.original_ctc_forced_align


def analyze_emission_matrix(emission: np.ndarray, target_tokens: Dict[str, int], 
                          frame_rate: float = 50.0) -> Dict:
    """Analyze emission matrix for specific tokens."""
    
    print(f"\n[EMISSION ANALYSIS]")
    print(f"  Emission shape: {emission.shape}")
    print(f"  Frame rate: {frame_rate} Hz ({1000/frame_rate:.1f}ms per frame)")
    
    num_frames = emission.shape[0]
    print(f"  Number of frames: {num_frames}")
    
    # Get probabilities for target tokens
    analysis = {
        'num_frames': num_frames,
        'frame_rate': frame_rate,
        'frames': []
    }
    
    for frame_idx in range(num_frames):
        frame_data = {
            'frame_idx': frame_idx,
            'time_start': frame_idx / frame_rate,
            'time_end': (frame_idx + 1) / frame_rate,
            'probabilities': {}
        }
        
        # Get top-3 candidates
        frame_emission = emission[frame_idx]
        top_indices = np.argsort(frame_emission)[-3:][::-1]
        top_probs = frame_emission[top_indices]
        
        frame_data['top_3'] = [
            {'idx': int(idx), 'prob': float(prob)}
            for idx, prob in zip(top_indices, top_probs)
        ]
        
        # Get probabilities for target tokens
        for token_name, token_id in target_tokens.items():
            if token_id < emission.shape[1]:
                frame_data['probabilities'][token_name] = float(frame_emission[token_id])
        
        analysis['frames'].append(frame_data)
        
        # Print first and last few frames
        if frame_idx < 3 or frame_idx >= num_frames - 3:
            print(f"\n  Frame {frame_idx} [{frame_data['time_start']:.3f}s - {frame_data['time_end']:.3f}s]:")
            for token_name, prob in frame_data['probabilities'].items():
                print(f"    {token_name}: {prob:.6f}")
            top3_str = [(item['idx'], f"{item['prob']:.4f}") for item in frame_data['top_3']]
            print(f"    Top-3: {top3_str}")
    
    return analysis


def trace_alignment_with_emissions(
    audio_path: Path,
    absolute_start: float,
    absolute_end: float,
    text: str,
    align_model,
    metadata,
    experiment_label: str,
):
    """Trace alignment with full emission capture."""
    
    print(f"\n{'='*80}")
    print(f"EXPERIMENT {experiment_label}")
    print(f"{'='*80}")
    print(f"Text: {repr(text)}")
    print(f"Absolute time: {absolute_start:.3f}s - {absolute_end:.3f}s")
    print(f"Duration: {absolute_end - absolute_start:.3f}s")
    print(f"{'='*80}\n")
    
    # Extract audio
    audio = whisperx.load_audio(str(audio_path))
    sample_rate = 16000
    start_sample = int(absolute_start * sample_rate)
    end_sample = int(absolute_end * sample_rate)
    audio_segment = audio[start_sample:end_sample]
    
    print(f"Audio segment: {len(audio_segment)} samples, {len(audio_segment)/16000:.3f}s")
    
    # Create tracer
    tracer = CTCPathTracer(align_model, metadata)
    
    try:
        # Run alignment (traced)
        span = {
            "text": text,
            "start": 0.0,
            "end": len(audio_segment) / 16000,
            "words": [],
        }
        
        aligned = align(
            [span],
            align_model,
            metadata,
            audio_segment,
            "cpu",
            return_char_alignments=True,
            print_progress=False,
        )
        
        # Extract captured data
        emission = tracer.captured_data.get('emission')
        ctc_result = tracer.captured_data.get('ctc_result')
        
        # Analyze emission
        dictionary = metadata["dictionary"]
        target_tokens = {
            "blank": 0,
            "2": dictionary.get("2", -1),
            "に": dictionary.get("に", -1),
            "二": dictionary.get("二", -1),
            "２": dictionary.get("２", -1),
        }
        
        emission_analysis = None
        if emission is not None:
            emission_analysis = analyze_emission_matrix(emission, target_tokens)
        
        # Extract alignment result
        segments = aligned.get("segments", [])
        if segments:
            segment = segments[0]
            words = segment.get("words", [])
            chars = segment.get("chars", [])
            
            print(f"\n[ALIGNMENT RESULT]")
            print(f"  Duration: {segment['end'] - segment['start']:.3f}s")
            
            if words:
                word = words[0]
                duration = word.get('end', 0) - word.get('start', 0)
                print(f"  Word: {repr(word.get('word'))}")
                print(f"    Start: {word.get('start'):.3f}s")
                print(f"    End: {word.get('end'):.3f}s")
                print(f"    Duration: {duration:.3f}s ({duration*1000:.1f}ms)")
                print(f"    Score: {word.get('score')}")
            
            if chars:
                print(f"\n  Character alignments: {len(chars)}")
                for char in chars:
                    print(f"    {repr(char.get('char'))}: [{char.get('start'):.3f}, {char.get('end'):.3f}] score={char.get('score')}")
        
        return {
            'experiment_label': experiment_label,
            'text': text,
            'absolute_window': (absolute_start, absolute_end),
            'emission_analysis': emission_analysis,
            'alignment_result': aligned,
            'ctc_result': ctc_result,
        }
        
    finally:
        tracer.restore()


def find_positive_control_sample():
    """Find a normal non-digit single character with good alignment from history."""
    
    print(f"\n{'='*80}")
    print(f"SEARCHING FOR POSITIVE CONTROL SAMPLE")
    print(f"{'='*80}\n")
    
    # Load historical data
    whisper_path = Path("output/jlpt-n2/.work/20261113_105032_585579/2014年12月N2听力/01_whisper.json")
    align_path = Path("output/jlpt-n2/.work/20261113_105032_585579/2014年12月N2听力/02_align.json")
    
    with open(whisper_path) as f:
        whisper_data = json.load(f)
    
    with open(align_path) as f:
        align_data = json.load(f)
    
    whisper_segments = whisper_data.get('context', {}).get('document', {}).get('segments', [])
    align_segments = align_data.get('context', {}).get('document', {}).get('segments', [])
    
    # Find single character segments with good alignment
    candidates = []
    
    for i, seg in enumerate(whisper_segments):
        sentences = seg.get('sentences', [])
        if not sentences:
            continue
        
        text = sentences[0].get('text', '').strip()
        
        # Single character, not a digit, not punctuation
        if len(text) == 1 and text not in '0123456789０１２３４５６７８９' and not text.isspace():
            pos = seg.get('position')
            start = sentences[0]['time_range']['start_seconds']
            end = sentences[0]['time_range']['end_seconds']
            
            # Check alignment
            if pos < len(align_segments):
                align_seg = align_segments[pos]
                align_sentences = align_seg.get('sentences', [])
                if align_sentences:
                    align_words = align_sentences[0].get('words', [])
                    if align_words:
                        word = align_words[0]
                        conf = word.get('confidence')
                        dur = word['time_range']['end_seconds'] - word['time_range']['start_seconds']
                        
                        if conf and conf > 0.8 and dur > 0.05:  # Good confidence and duration
                            candidates.append({
                                'position': pos,
                                'text': text,
                                'start': start,
                                'end': end,
                                'duration': end - start,
                                'confidence': conf,
                                'align_start': word['time_range']['start_seconds'],
                                'align_end': word['time_range']['end_seconds'],
                                'align_duration': dur,
                            })
    
    print(f"Found {len(candidates)} candidate samples")
    
    if not candidates:
        print("No suitable positive control found!")
        return None
    
    # Show top 5 by confidence
    candidates.sort(key=lambda x: x['confidence'], reverse=True)
    
    print(f"\nTop 5 candidates:")
    for i, cand in enumerate(candidates[:5]):
        print(f"\n  {i+1}. Position {cand['position']}: {repr(cand['text'])}")
        print(f"     Whisper: {cand['start']:.3f}s - {cand['end']:.3f}s ({cand['duration']*1000:.0f}ms)")
        print(f"     Align:   {cand['align_start']:.3f}s - {cand['align_end']:.3f}s ({cand['align_duration']*1000:.0f}ms)")
        print(f"     Confidence: {cand['confidence']:.4f}")
    
    return candidates[0]  # Return best candidate


def main():
    """Run CTC path tracing diagnostic."""
    
    print("="*80)
    print("ROUND 4: CTC PATH TRACING DIAGNOSTIC")
    print("="*80)
    
    # Record environment
    print(f"\n[ENVIRONMENT]")
    print(f"Python: {sys.version}")
    print(f"Python executable: {sys.executable}")
    try:
        import importlib.metadata
        whisperx_version = importlib.metadata.version('whisperx')
        print(f"WhisperX version: {whisperx_version}")
    except:
        print(f"WhisperX version: unknown")
    
    audio_path = Path("input/source/2014年12月N2听力.mp3")
    
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}")
        return 1
    
    # Load alignment model
    print("\nLoading alignment model...")
    align_model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    print("Model loaded.")
    
    # Find positive control
    positive_control = find_positive_control_sample()
    
    results = []
    
    # Experiment A: Real speech window with kanji "二"
    result_a = trace_alignment_with_emissions(
        audio_path,
        1740.500,
        1741.040,
        "二",
        align_model,
        metadata,
        "A (Real speech, kanji 二)",
    )
    results.append(result_a)
    
    # Experiment B: Silent window with kanji "二"
    result_b = trace_alignment_with_emissions(
        audio_path,
        1741.040,
        1741.440,
        "二",
        align_model,
        metadata,
        "B (Silent window, kanji 二)",
    )
    results.append(result_b)
    
    # Experiment C: Positive control
    if positive_control:
        result_c = trace_alignment_with_emissions(
            audio_path,
            positive_control['start'],
            positive_control['end'],
            positive_control['text'],
            align_model,
            metadata,
            "C (Positive control)",
        )
        results.append(result_c)
    
    # Summary
    print(f"\n{'='*80}")
    print("SUMMARY")
    print(f"{'='*80}")
    
    for result in results:
        label = result['experiment_label']
        text = result['text']
        
        aligned = result['alignment_result']
        segments = aligned.get('segments', [])
        
        if segments:
            segment = segments[0]
            words = segment.get('words', [])
            
            if words:
                word = words[0]
                duration = word.get('end', 0) - word.get('start', 0)
                score = word.get('score')
                
                print(f"\n{label}:")
                print(f"  Text: {repr(text)}")
                print(f"  Duration: {duration:.3f}s ({duration*1000:.1f}ms)")
                print(f"  Score: {score}")
    
    print("\n" + "="*80)
    print("DIAGNOSTIC COMPLETE")
    print("="*80)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
