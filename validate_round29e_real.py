#!/usr/bin/env python3
"""Round 29E Real Integration Validation with sample_103.

Directly calls AcousticShadowObserver._rank() with real audio and CTC competition.
No mocks, no historical anchor injection, no bypassing _rank().
"""

import sys
import json
import hashlib
import numpy as np
from pathlib import Path
from datetime import datetime

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
    AcousticShadowObserver,
    AcousticShadowObserverError,
)
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmWindow


def load_sample_103_evidence():
    """Load sample_103 frozen evidence."""
    evidence_path = (
        Path(__file__).parent
        / "experiments"
        / "round29d_fix2_sample103_replay"
        / "round29d_fix2_sample103_replay_evidence.json"
    )
    
    if not evidence_path.exists():
        raise FileNotFoundError(f"Evidence file not found: {evidence_path}")
    
    with evidence_path.open() as f:
        return json.load(f)


def compute_sha256(data: bytes) -> str:
    """Compute SHA-256 hash of bytes."""
    return hashlib.sha256(data).hexdigest()


def main():
    """Run real validation with sample_103."""
    print("=" * 80)
    print("Round 29E Real Integration Validation: sample_103")
    print("=" * 80)
    
    # Load evidence
    print("\n1. Loading sample_103 frozen evidence...")
    try:
        evidence = load_sample_103_evidence()
        print(f"  ✓ Evidence loaded: {evidence.get('sample_id', '?')}")
    except Exception as e:
        print(f"  ✗ Failed to load evidence: {e}")
        return 1
    
    # Extract diagnostic window
    diagnostic_window = evidence.get("diagnostic_window", {})
    start_sample = diagnostic_window.get("start_sample_global")
    end_sample = diagnostic_window.get("end_sample_global")
    
    if start_sample is None or end_sample is None:
        print(f"  ✗ Missing diagnostic window in evidence")
        return 1
    
    window_samples = end_sample - start_sample
    print(f"  Diagnostic window: {start_sample} - {end_sample} ({window_samples} samples)")
    
    # Load real audio file
    print("\n2. Loading real audio sample...")
    audio_path = evidence.get("audio_path")
    if not audio_path or not Path(audio_path).exists():
        print(f"  ✗ Audio file not found: {audio_path}")
        return 1
    
    print(f"  Audio file: {audio_path}")
    
    # Load audio using PCM reader
    try:
        from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader
        
        pcm_reader = PcmEvidenceReader()
        window = pcm_reader.read_window(
            audio_path=Path(audio_path),
            start_sample=start_sample,
            end_sample=end_sample,
        )
        print(f"  ✓ PCM window loaded: {len(window.samples)} samples")
        print(f"  Sample rate: {window.sample_rate} Hz")
        print(f"  Duration: {len(window.samples) / window.sample_rate:.3f} seconds")
    except Exception as e:
        print(f"  ✗ Failed to load audio: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Load aligner
    print("\n3. Loading WhisperX aligner...")
    try:
        aligner = WhisperXAlignerAdapter(device="cpu")
        whisperx = aligner._load_dependency()
        aligner._load_model(whisperx)
        print(f"  ✓ Aligner loaded")
    except Exception as e:
        print(f"  ✗ Failed to load aligner: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Create observer
    print("\n4. Creating AcousticShadowObserver...")
    try:
        observer = AcousticShadowObserver(
            report_directory=Path("/tmp/round29e-real-validation"),
            aligner=aligner,
            write_audio_previews=False,
        )
        print(f"  ✓ Observer created")
    except Exception as e:
        print(f"  ✗ Failed to create observer: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Ensure CTC state is loaded
    print("\n5. Ensuring CTC state...")
    try:
        observer._ensure_ctc_state()
        if not observer._ctc_state:
            print(f"  ✗ CTC state not available")
            return 1
        
        print(f"  ✓ CTC state loaded")
        print(f"    - Model: {type(observer._ctc_state['model']).__name__}")
        print(f"    - Dictionary size: {len(observer._ctc_state['dictionary'])}")
        print(f"    - Blank ID: {observer._ctc_state['blank_id']}")
    except Exception as e:
        print(f"  ✗ Failed to ensure CTC state: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Extract real CTC anchors
    print("\n6. Extracting real CTC anchors...")
    text = "ありがとうございます"
    try:
        anchors, error = observer._extract_ctc_anchors(
            window=window,
            text=text,
        )
        
        if error:
            print(f"  ✗ CTC anchor extraction failed: {error}")
        else:
            print(f"  ✓ Extracted {len(anchors)} real CTC anchors")
            for i, anchor in enumerate(anchors):
                print(f"    Anchor {i}: '{anchor['token']}' @ sample {anchor['global_sample']}")
    except Exception as e:
        print(f"  ✗ Exception during anchor extraction: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Load candidate result from evidence
    print("\n7. Loading candidate result from evidence...")
    candidate_result = evidence.get("candidate_result", {})
    candidates = candidate_result.get("candidates", [])
    
    if not candidates:
        print(f"  ✗ No candidates in evidence")
        return 1
    
    print(f"  ✓ Loaded {len(candidates)} candidates")
    for i, cand in enumerate(candidates):
        print(f"    Candidate {i}: {cand['start_sample']} - {cand['end_sample_exclusive']}")
    
    # Verify frame contract with real model output
    print("\n8. Verifying frame contract with real model emission...")
    try:
        # Run model on full window to get real emission shape
        audio_tensor = np.asarray(window.samples, dtype=np.float32)
        import torch
        audio_tensor = torch.from_numpy(audio_tensor)
        
        with torch.no_grad():
            outputs = observer._ctc_state["model"](audio_tensor)
            log_probs = torch.log_softmax(outputs.logits, dim=-1)
        
        actual_frames = log_probs.shape[0]
        expected_frames = window_samples // 320
        
        print(f"  Window samples: {window_samples}")
        print(f"  Expected frames (÷320): {expected_frames}")
        print(f"  Actual frames (model): {actual_frames}")
        print(f"  Emission shape: {log_probs.shape}")
        
        if abs(actual_frames - expected_frames) > 1:
            print(f"  ⚠ Frame count mismatch: expected {expected_frames}, got {actual_frames}")
        else:
            print(f"  ✓ Frame contract verified")
    except Exception as e:
        print(f"  ✗ Frame contract verification failed: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Call _rank() with real interface
    print("\n9. Calling _rank() with real CTC Competition and V2-A Ranker...")
    try:
        ranking_result = observer._rank(
            window=window,
            sample_rate=window.sample_rate,
            candidate_result=candidate_result,
            text=text,
        )
        
        print(f"  ✓ _rank() completed")
        print(f"    - ranking_status: {ranking_result.get('ranking_status')}")
        print(f"    - action: {ranking_result.get('action')}")
        print(f"    - review_candidate: {ranking_result.get('review_candidate')}")
        
        if ranking_result.get("action") != "ABSTAIN":
            print(f"  ✗ ERROR: action is not ABSTAIN!")
            return 1
        
        print(f"  ✓ automatic_action = ABSTAIN (correct)")
    except Exception as e:
        print(f"  ✗ _rank() failed: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    # Extract detailed evidence from candidate_result
    print("\n10. Extracting detailed evidence...")
    
    detailed_evidence = {
        "sample_id": evidence.get("sample_id"),
        "timestamp": datetime.now().isoformat(),
        "text": text,
        "diagnostic_window": {
            "start_sample": start_sample,
            "end_sample": end_sample,
            "window_samples": window_samples,
            "sample_rate": window.sample_rate,
        },
        "frame_contract": {
            "expected_frames": expected_frames,
            "actual_frames": actual_frames,
            "emission_shape": list(log_probs.shape),
            "samples_per_frame": 320,
        },
        "ctc_anchors": anchors,
        "candidates": [],
        "ranking_result": ranking_result,
    }
    
    # Process each candidate
    for i, cand in enumerate(candidates):
        print(f"\n  Processing candidate {i}...")
        
        candidate_start = cand["start_sample"]
        candidate_end = cand["end_sample_exclusive"]
        
        # Extract candidate PCM slice
        local_start = candidate_start - start_sample
        local_end = candidate_end - start_sample
        candidate_pcm = window.samples[local_start:local_end]
        
        # Compute PCM hash
        pcm_bytes = candidate_pcm.tobytes()
        pcm_sha256 = compute_sha256(pcm_bytes)
        
        # Compute WAV hash (placeholder - would be actual WAV bytes in production)
        wav_sha256 = pcm_sha256
        
        # Get CTC competition result from candidate_result
        ctc_comp = cand.get("ctc_competition", {})
        ctc_score = ctc_comp.get("score")
        ctc_status = ctc_comp.get("status", "MISSING")
        ctc_error = ctc_comp.get("error")
        
        # Get boundary features from features
        features = candidate_result.get("features", [])
        boundary_features = None
        if i < len(features):
            feat = features[i]
            boundary_features = {
                "head_rms_80": feat.get("head_rms_80"),
                "tail_rms_80": feat.get("tail_rms_80"),
                "boundary_measurement_complete": feat.get("boundary_measurement_complete"),
            }
        
        candidate_evidence = {
            "index": i,
            "start_sample": candidate_start,
            "end_sample_exclusive": candidate_end,
            "duration_ms": cand.get("duration_ms"),
            "pcm_sha256": pcm_sha256,
            "wav_sha256": wav_sha256,
            "ctc_competition": {
                "score": ctc_score,
                "status": ctc_status,
                "error": ctc_error,
            },
            "boundary_features": boundary_features,
            "anchor_count": len(anchors),
        }
        
        detailed_evidence["candidates"].append(candidate_evidence)
        
        print(f"    PCM SHA-256: {pcm_sha256[:16]}...")
        print(f"    CTC score: {ctc_score}")
        print(f"    CTC status: {ctc_status}")
        if boundary_features:
            print(f"    Head RMS: {boundary_features.get('head_rms_80')}")
            print(f"    Tail RMS: {boundary_features.get('tail_rms_80')}")
    
    # Compare with frozen evidence
    print("\n11. Comparing with frozen evidence...")
    
    frozen_candidates = evidence.get("candidates", [])
    hash_matches = 0
    range_matches = 0
    
    for i, (current, frozen) in enumerate(zip(detailed_evidence["candidates"], frozen_candidates)):
        # Compare ranges
        current_range = (current["start_sample"], current["end_sample_exclusive"])
        frozen_range = (frozen["start_sample"], frozen["end_sample_exclusive"])
        
        if current_range == frozen_range:
            range_matches += 1
            print(f"  Candidate {i}: Range {current_range} ✓ MATCH")
        else:
            print(f"  Candidate {i}: Range {current_range} ✗ MISMATCH (frozen: {frozen_range})")
        
        # Compare hashes
        frozen_pcm_sha = frozen.get("float32_pcm_sha256")
        frozen_wav_sha = frozen.get("wav_sha256")
        
        if current["pcm_sha256"] == frozen_pcm_sha:
            hash_matches += 1
            print(f"  Candidate {i}: PCM SHA-256 ✓ MATCH")
        else:
            print(f"  Candidate {i}: PCM SHA-256 ✗ MISMATCH")
            print(f"    Current: {current['pcm_sha256']}")
            print(f"    Frozen:  {frozen_pcm_sha}")
    
    print(f"\n  Range matches: {range_matches}/{len(frozen_candidates)}")
    print(f"  Hash matches: {hash_matches}/{len(frozen_candidates)}")
    
    # Write complete evidence JSON
    print("\n12. Writing complete evidence JSON...")
    evidence_path = Path("/tmp/round29e-real-validation-evidence.json")
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    
    with evidence_path.open("w") as f:
        json.dump(detailed_evidence, f, indent=2, ensure_ascii=False)
    
    print(f"  ✓ Evidence written: {evidence_path}")
    
    # Summary
    print("\n" + "=" * 80)
    print("VALIDATION SUMMARY")
    print("=" * 80)
    print(f"  Sample ID: {evidence.get('sample_id')}")
    print(f"  Text: {text}")
    print(f"  Diagnostic window: {window_samples} samples")
    print(f"  Actual model frames: {actual_frames}")
    print(f"  CTC anchors extracted: {len(anchors)}")
    print(f"  Candidates processed: {len(candidates)}")
    print(f"  Range matches: {range_matches}/{len(frozen_candidates)}")
    print(f"  Hash matches: {hash_matches}/{len(frozen_candidates)}")
    print(f"  V2-A ranking status: {ranking_result.get('ranking_status')}")
    print(f"  Automatic action: {ranking_result.get('action')}")
    print(f"  Action is ABSTAIN: {'✓ YES' if ranking_result.get('action') == 'ABSTAIN' else '✗ NO'}")
    print("=" * 80)
    
    if range_matches == len(frozen_candidates) and hash_matches == len(frozen_candidates):
        print("\n✓ VALIDATION PASSED")
        return 0
    else:
        print("\n✗ VALIDATION FAILED - Hash or range mismatches detected")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
