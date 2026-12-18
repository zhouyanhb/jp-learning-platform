#!/usr/bin/env python3
"""
Round 4: CTC Path Tracing Diagnostic - Direct model inference to capture emissions.

This script directly calls the alignment model to capture:
1. Real CTC emission matrix
2. Per-frame probabilities for target tokens
3. Trellis and backtrack results
4. merge_repeats results
5. ratio and timestamp calculation

Experiments:
A: Digit real speech window (1740.500-1741.040), kanji "二", score=0.925, 21ms
B: Digit silent window (1741.040-1741.440), kanji "二", score=0.0, 21ms
C: Positive control - normal non-digit single character (if available)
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
from whisperx.alignment import align, get_trellis, backtrack, merge_repeats
from whisperx.audio import SAMPLE_RATE


def extract_audio_segment(audio_path: Path, start_sec: float, end_sec: float) -> np.ndarray:
    """Extract a time segment from audio file."""
    audio = whisperx.load_audio(str(audio_path))
    sample_rate = 16000
    start_sample = int(start_sec * sample_rate)
    end_sample = int(end_sec * sample_rate)
    return audio[start_sample:end_sample]


def analyze_ctc_alignment(
    audio_segment: np.ndarray,
    text: str,
    align_model,
    metadata,
    absolute_start: float,
    absolute_end: float,
    experiment_label: str,
):
    """Analyze CTC alignment with full emission capture."""
    
    print(f"\n{'='*80}")
    print(f"EXPERIMENT {experiment_label}")
    print(f"{'='*80}")
    print(f"Text: {repr(text)}")
    print(f"Absolute time: {absolute_start:.3f}s - {absolute_end:.3f}s")
    print(f"Duration: {absolute_end - absolute_start:.3f}s")
    print(f"{'='*80}\n")
    
    # Convert to torch tensor
    audio_tensor = torch.from_numpy(audio_segment).unsqueeze(0)
    
    # Pad if necessary
    if audio_tensor.shape[-1] < 400:
        lengths = torch.as_tensor([audio_tensor.shape[-1]])
        audio_tensor = torch.nn.functional.pad(audio_tensor, (0, 400 - audio_tensor.shape[-1]))
    else:
        lengths = None
    
    # Get emissions from model
    print("[STEP 1] Running CTC model forward pass...")
    with torch.inference_mode():
        emissions = align_model(audio_tensor.to("cpu")).logits
        emissions = torch.log_softmax(emissions, dim=-1)
    
    emission = emissions[0].cpu().detach().numpy()
    print(f"  Emission shape: {emission.shape}")
    print(f"  Number of frames: {emission.shape[0]}")
    print(f"  Number of tokens: {emission.shape[1]}")
    
    # Get dictionary and target token IDs
    dictionary = metadata["dictionary"]
    target_tokens = {
        "blank": 0,
        "2": dictionary.get("2", -1),
        "に": dictionary.get("に", -1),
        "二": dictionary.get("二", -1),
        "２": dictionary.get("２", -1),
    }
    
    print(f"\n[STEP 2] Target token IDs:")
    for name, token_id in target_tokens.items():
        print(f"  {name}: {token_id}")
    
    # Analyze emission matrix
    print(f"\n[STEP 3] Emission matrix analysis:")
    frame_rate = 50.0  # 20ms per frame
    num_frames = emission.shape[0]
    
    emission_data = []
    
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
            if token_id >= 0 and token_id < emission.shape[1]:
                frame_data['probabilities'][token_name] = float(frame_emission[token_id])
        
        emission_data.append(frame_data)
        
        # Print first, middle, and last few frames
        if frame_idx < 3 or frame_idx == num_frames // 2 or frame_idx >= num_frames - 3:
            print(f"\n  Frame {frame_idx} [{frame_data['time_start']:.3f}s - {frame_data['time_end']:.3f}s]:")
            for token_name, prob in frame_data['probabilities'].items():
                print(f"    {token_name}: {prob:.6f}")
            top3_str = [(item['idx'], f"{item['prob']:.4f}") for item in frame_data['top_3']]
            print(f"    Top-3: {top3_str}")
    
    # Build tokens for alignment
    print(f"\n[STEP 4] Building tokens for alignment...")
    text_clean = text
    has_wildcard = any(c not in dictionary for c in text_clean)
    
    # Convert back to torch for trellis/backtrack functions
    emission_torch = torch.from_numpy(emission)
    
    if has_wildcard:
        print(f"  WARNING: Text contains characters not in dictionary - using wildcard")
        # Add wildcard column
        non_blank_mask = torch.ones(emission_torch.shape[1], dtype=torch.bool)
        non_blank_mask[0] = False
        wildcard_col = emission_torch[:, non_blank_mask].max(dim=1).values
        emission_torch = torch.cat([emission_torch, wildcard_col.unsqueeze(1)], dim=1)
        wildcard_id = emission_torch.shape[1] - 1
        tokens = [dictionary.get(c, wildcard_id) for c in text_clean]
    else:
        tokens = [dictionary[c] for c in text_clean]
    
    print(f"  Tokens: {tokens}")
    print(f"  Extended emission shape: {emission_torch.shape}")
    
    # Run trellis and backtrack
    print(f"\n[STEP 5] Running trellis and backtrack...")
    trellis = get_trellis(emission_torch, tokens, 0)
    print(f"  Trellis shape: {trellis.shape}")
    
    path = backtrack(trellis, emission_torch, tokens, 0)
    
    if path is None:
        print(f"  ERROR: Backtrack failed!")
        backtrack_success = False
    else:
        print(f"  Backtrack success: {len(path)} steps")
        backtrack_success = True
    
    # Merge repeats
    print(f"\n[STEP 6] Merging repeats...")
    char_segments = merge_repeats(path, text_clean)
    
    print(f"  Character segments: {len(char_segments)}")
    for i, seg in enumerate(char_segments):
        print(f"    Segment {i}: start={seg.start}, end={seg.end}, score={seg.score}")
    
    # Calculate ratio and timestamps
    print(f"\n[STEP 7] Calculating timestamps...")
    duration = absolute_end - absolute_start
    ratio = duration * audio_tensor.size(0) / (trellis.size(0) - 1)
    print(f"  Duration: {duration:.3f}s")
    print(f"  Waveform samples: {audio_tensor.size(0)}")
    print(f"  Trellis frames: {trellis.size(0)}")
    print(f"  Ratio: {ratio:.6f}")
    
    print(f"\n[STEP 8] Final character timestamps:")
    for i, char_seg in enumerate(char_segments):
        start_time = char_seg.start * ratio + absolute_start
        end_time = char_seg.end * ratio + absolute_start
        char_duration = end_time - start_time
        print(f"  Char '{text_clean[i]}': [{start_time:.3f}, {end_time:.3f}] "
              f"duration={char_duration:.3f}s ({char_duration*1000:.1f}ms) score={char_seg.score:.6f}")
    
    # Save emission data to CSV
    csv_path = Path(f"emission_data_{experiment_label.replace(' ', '_').replace('(', '').replace(')', '').replace(',', '')}.csv")
    with open(csv_path, 'w', newline='') as f:
        fieldnames = ['frame_idx', 'time_start', 'time_end'] + list(target_tokens.keys()) + ['top1_idx', 'top1_prob', 'top2_idx', 'top2_prob', 'top3_idx', 'top3_prob']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        
        for frame_data in emission_data:
            row = {
                'frame_idx': frame_data['frame_idx'],
                'time_start': frame_data['time_start'],
                'time_end': frame_data['time_end'],
            }
            row.update(frame_data['probabilities'])
            
            for i, item in enumerate(frame_data['top_3']):
                row[f'top{i+1}_idx'] = item['idx']
                row[f'top{i+1}_prob'] = item['prob']
            
            writer.writerow(row)
    
    print(f"\n[SAVED] Emission data saved to: {csv_path}")
    
    return {
        'experiment_label': experiment_label,
        'text': text,
        'emission_data': emission_data,
        'char_segments': char_segments,
        'ratio': ratio,
        'backtrack_success': backtrack_success,
        'csv_path': str(csv_path),
    }


def find_positive_control_sample():
    """Find a normal non-digit single character with good alignment from history."""
    
    print(f"\n{'='*80}")
    print(f"SEARCHING FOR POSITIVE CONTROL SAMPLE")
    print(f"{'='*80}\n")
    
    whisper_path = Path("output/jlpt-n2/.work/20261113_105032_585579/2014年12月N2听力/01_whisper.json")
    align_path = Path("output/jlpt-n2/.work/20261113_105032_585579/2014年12月N2听力/02_align.json")
    
    with open(whisper_path) as f:
        whisper_data = json.load(f)
    
    with open(align_path) as f:
        align_data = json.load(f)
    
    whisper_segments = whisper_data.get('context', {}).get('document', {}).get('segments', [])
    align_segments = align_data.get('context', {}).get('document', {}).get('segments', [])
    
    candidates = []
    
    for i, seg in enumerate(whisper_segments):
        sentences = seg.get('sentences', [])
        if not sentences:
            continue
        
        text = sentences[0].get('text', '').strip()
        
        # Single character, not a digit, not punctuation, not whitespace
        if (len(text) == 1 and 
            text not in '0123456789０１２３４５６７８９' and 
            not text.isspace() and
            text not in '。，、？！'):
            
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
                        
                        if conf and conf > 0.8 and dur > 0.05:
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
    
    candidates.sort(key=lambda x: x['confidence'], reverse=True)
    
    print(f"\nTop 5 candidates:")
    for i, cand in enumerate(candidates[:5]):
        print(f"\n  {i+1}. Position {cand['position']}: {repr(cand['text'])}")
        print(f"     Whisper: {cand['start']:.3f}s - {cand['end']:.3f}s ({cand['duration']*1000:.0f}ms)")
        print(f"     Align:   {cand['align_start']:.3f}s - {cand['align_end']:.3f}s ({cand['align_duration']*1000:.0f}ms)")
        print(f"     Confidence: {cand['confidence']:.4f}")
    
    return candidates[0]


def main():
    """Run CTC path tracing diagnostic."""
    
    print("="*80)
    print("ROUND 4: CTC PATH TRACING DIAGNOSTIC")
    print("="*80)
    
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
    
    print("\nLoading alignment model...")
    align_model, metadata = whisperx.load_align_model(language_code="ja", device="cpu")
    print("Model loaded.\n")
    
    # Find positive control
    positive_control = find_positive_control_sample()
    
    results = []
    
    # Experiment A: Real speech window
    audio_a = extract_audio_segment(audio_path, 1740.500, 1741.040)
    result_a = analyze_ctc_alignment(
        audio_a,
        "二",
        align_model,
        metadata,
        1740.500,
        1741.040,
        "A (Real speech, kanji 二)",
    )
    results.append(result_a)
    
    # Experiment B: Silent window
    audio_b = extract_audio_segment(audio_path, 1741.040, 1741.440)
    result_b = analyze_ctc_alignment(
        audio_b,
        "二",
        align_model,
        metadata,
        1741.040,
        1741.440,
        "B (Silent window, kanji 二)",
    )
    results.append(result_b)
    
    # Experiment C: Positive control
    if positive_control:
        audio_c = extract_audio_segment(audio_path, positive_control['start'], positive_control['end'])
        result_c = analyze_ctc_alignment(
            audio_c,
            positive_control['text'],
            align_model,
            metadata,
            positive_control['start'],
            positive_control['end'],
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
        char_segments = result['char_segments']
        backtrack_success = result['backtrack_success']
        
        print(f"\n{label}:")
        print(f"  Text: {repr(text)}")
        print(f"  Backtrack success: {backtrack_success}")
        print(f"  Character segments: {len(char_segments)}")
        
        if char_segments:
            total_duration = sum(seg.end - seg.start for seg in char_segments) * result['ratio']
            avg_score = sum(seg.score for seg in char_segments) / len(char_segments)
            print(f"  Total aligned duration: {total_duration:.3f}s ({total_duration*1000:.1f}ms)")
            print(f"  Average score: {avg_score:.6f}")
    
    print("\n" + "="*80)
    print("DIAGNOSTIC COMPLETE")
    print("="*80)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
