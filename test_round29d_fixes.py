#!/usr/bin/env python3
"""Quick test to verify CTC extraction fixes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from jp_learning_platform.domain.models import TimeRange, Sentence, Subtitle

# Test 1: Load aligner and extract CTC state
print("1. Loading WhisperX Aligner...")
try:
    aligner = WhisperXAlignerAdapter(device="cpu")
    whisperx = aligner._load_dependency()
    aligner._load_model(whisperx)
    print("✓ Aligner loaded")
except Exception as e:
    print(f"✗ Failed to load aligner: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test 2: Create observer and extract CTC state
print("\n2. Testing CTC state extraction...")
observer = AcousticShadowObserver(
    report_directory=Path("/tmp/round29d-fix-test"),
    aligner=aligner,
    write_audio_previews=False,
)

try:
    observer._ensure_ctc_state()
    if observer._ctc_state:
        print("✓ CTC state extracted")
        print(f"  - Vocabulary size: {len(observer._ctc_state['vocabulary'])}")
        print(f"  - Blank ID: {observer._ctc_state['blank_id']}")
    else:
        print("✗ CTC state is None")
        sys.exit(1)
except Exception as e:
    print(f"✗ CTC state extraction failed: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test 3: Test CTC inference with synthetic audio
print("\n3. Testing CTC inference...")
try:
    import torch
    from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmWindow
    
    # Create synthetic 3-second audio at 16kHz
    sample_rate = 16000
    duration_samples = 3 * sample_rate
    synthetic_pcm = torch.zeros(duration_samples, dtype=torch.float32).numpy()
    
    # Create PcmWindow
    window = PcmWindow(
        global_start_sample=0,
        global_end_sample_exclusive=duration_samples,
        samples=synthetic_pcm,
    )
    
    # Test anchor extraction
    anchor_evidence, error = observer._extract_ctc_anchors(
        window=window,
        text="こんにちは"
    )
    
    if error:
        print(f"⚠ Anchor extraction returned error (expected for silence): {error}")
    else:
        print(f"✓ Anchor extraction succeeded: {len(anchor_evidence)} anchors")
        
except Exception as e:
    print(f"✗ CTC inference test failed: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

print("\n✓ All basic tests passed!")
