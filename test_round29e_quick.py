#!/usr/bin/env python3
"""Quick test for Round 29E integration."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

print("Testing Round 29E Integration...")
print("=" * 60)

# Test 1: Import observer
try:
    from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
        AcousticShadowObserver,
    )
    print("✓ Import observer: PASS")
except Exception as e:
    print(f"✗ Import observer: FAIL - {e}")
    sys.exit(1)

# Test 2: Check helper methods exist
try:
    observer = AcousticShadowObserver.__new__(AcousticShadowObserver)
    
    # Check methods exist
    assert hasattr(observer, '_build_target_ids_with_long_vowel')
    assert hasattr(observer, '_load_frozen_module')
    print("✓ Helper methods exist: PASS")
except Exception as e:
    print(f"✗ Helper methods: FAIL - {e}")
    sys.exit(1)

# Test 3: Test long vowel handling
try:
    # Create mock state
    observer._ctc_state = {
        "dictionary": {"あ": 1, "ありがとう": 2, "ー": 3},
        "blank_id": 0,
    }
    
    # Test long vowel handling
    ids = observer._build_target_ids_with_long_vowel(
        text="アーカイブ",
        dictionary={"ア": 1, "ー": 2, "カ": 3, "イ": 4, "ブ": 5},
    )
    assert len(ids) == 5
    print(f"✓ Long vowel handling: PASS - {len(ids)} tokens")
except Exception as e:
    print(f"✗ Long vowel handling: FAIL - {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

print("=" * 60)
print("Quick test complete: ALL TESTS PASS")
print("=" * 60)
