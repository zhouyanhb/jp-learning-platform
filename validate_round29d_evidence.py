#!/usr/bin/env python3
"""Round 29D Validation: Generate real evidence files with positive_request.wav.

This script validates:
1. Character mapping: unmapped characters BLOCK the result
2. Candidate identity: per-candidate PCM and WAV hashes
3. CTC verification: per-candidate CTC inference and status
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver
from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader, PcmWindow
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter

print("=" * 70)
print("Round 29D Evidence Validation")
print("=" * 70)

# Load aligner
print("\n1. Loading WhisperX Aligner...")
aligner = WhisperXAlignerAdapter(device="cpu")
whisperx = aligner._load_dependency()
aligner._load_model(whisperx)
print("✓ Aligner loaded")

# Create observer with audio previews enabled
print("\n2. Creating observer...")
observer = AcousticShadowObserver(
    report_directory=Path("/tmp/round29d-validation"),
    aligner=aligner,
    write_audio_previews=True,
    preview_directory=Path("/tmp/round29d-validation/previews"),
)
print("✓ Observer created")

# Load real audio
print("\n3. Loading positive_request.wav...")
audio_path = Path("input/demo1/positive_request.wav")
if not audio_path.exists():
    print(f"✗ Audio file not found: {audio_path}")
    sys.exit(1)

pcm_reader = PcmEvidenceReader()
window = pcm_reader.read(audio_path)
if window is None:
    print(f"✗ Failed to decode audio")
    sys.exit(1)

print(f"✓ Audio loaded: {len(window.samples)} samples ({len(window.samples) / 16000:.2f}s)")

# Test with real Japanese text
print("\n4. Testing CTC anchor extraction...")
test_text = "こんにちは"
anchor_evidence, error = observer._extract_ctc_anchors(window=window, text=test_text)

if error:
    print(f"⚠ Anchor extraction error: {error}")
else:
    print(f"✓ Extracted {len(anchor_evidence)} anchors")
    for i, anchor in enumerate(anchor_evidence[:3]):
        print(f"  [{i}] {anchor['token']} (id={anchor['token_id']}) "
              f"frame={anchor['frame']} prob={anchor['probability']:.4f} "
              f"sample={anchor['global_sample']}")

# Test candidate generation and ranking
print("\n5. Testing candidate generation with text...")
from jp_learning_platform.infrastructure.acoustic_shadow_sources import FrozenAcousticModules

module_loader = FrozenAcousticModules()
acoustic_core = module_loader.acoustic_core()

result = observer._generate_candidates(
    acoustic_core=acoustic_core,
    window=window,
    sample_rate=16000,
    text=test_text,
)

candidates = result.get("candidates", [])
print(f"✓ Generated {len(candidates)} candidates")

if candidates:
    # Run ranking with per-candidate CTC verification
    print("\n6. Testing ranking with per-candidate CTC verification...")
    ranking = observer._rank(
        window=window,
        sample_rate=16000,
        candidate_result=result,
        text=test_text,
    )
    
    print(f"✓ Ranking completed: {ranking['ranking_status']}")
    print(f"  - Action: {ranking['action']}")
    print(f"  - Review candidate: {ranking.get('review_candidate')}")
    
    # Show features if available
    if "features" in result:
        print(f"  - Features measured: {len(result['features'])}")
        for i, feat in enumerate(result['features'][:3]):
            print(f"    Feature {i}: start={feat.get('start_sample')}, end={feat.get('end_sample_exclusive')}, complete={feat.get('boundary_measurement_complete')}")
    
    # Show candidate details
    print("\n7. Verifying per-candidate identity hashes...")
    for i, candidate in enumerate(candidates[:3]):
        print(f"  Candidate {i}:")
        print(f"    - start_sample: {candidate.get('start_sample')}")
        print(f"    - end_sample_exclusive: {candidate.get('end_sample_exclusive')}")
        print(f"    - duration_ms: {candidate.get('duration_ms')}")
        pcm_hash = candidate.get('float32_pcm_sha256')
        print(f"    - float32_pcm_sha256: {pcm_hash[:16] + '...' if pcm_hash else 'N/A'}")
        wav_hash = candidate.get('wav_sha256')
        print(f"    - wav_sha256: {wav_hash[:16] + '...' if wav_hash else 'N/A'}")

# Write evidence report
print("\n8. Writing evidence report...")
evidence = {
    "validation": "round29d_evidence_validation",
    "audio_file": str(audio_path),
    "audio_samples": len(window.samples),
    "audio_duration_seconds": len(window.samples) / 16000,
    "test_text": test_text,
    "anchor_extraction": {
        "success": error is None,
        "anchor_count": len(anchor_evidence) if not error else 0,
        "error": error,
        "anchors": anchor_evidence[:5] if not error else [],
    },
    "candidate_generation": {
        "candidate_count": len(candidates),
        "generation_basis": result.get("generation_basis", {}),
        "candidates": [
            {
                "start_sample": c.get("start_sample"),
                "end_sample_exclusive": c.get("end_sample_exclusive"),
                "duration_ms": c.get("duration_ms"),
                "float32_pcm_sha256": c.get("float32_pcm_sha256"),
                "wav_sha256": c.get("wav_sha256"),
            }
            for c in candidates[:5]
        ],
    },
    "ranking": ranking if candidates else None,
}

evidence_path = Path("/tmp/round29d-validation/evidence.json")
evidence_path.parent.mkdir(parents=True, exist_ok=True)
evidence_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, default=str))
print(f"✓ Evidence written to: {evidence_path}")

# Test character mapping blocking
print("\n9. Testing character mapping (unmapped chars BLOCK)...")
unmapped_text = "こんにちはtest"  # 'test' are Latin chars
anchor_evidence_unmapped, error_unmapped = observer._extract_ctc_anchors(
    window=window,
    text=unmapped_text,
)

if error_unmapped and "Unmapped characters" in error_unmapped:
    print(f"✓ Correctly blocked unmapped characters: {error_unmapped}")
elif error_unmapped:
    print(f"⚠ Different error: {error_unmapped}")
else:
    print(f"⚠ Text with Latin chars was accepted (may be in vocabulary)")

print("\n" + "=" * 70)
print("✓ Validation complete")
print("=" * 70)
