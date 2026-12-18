# Acoustic Shadow Contract Fixes - Completion Report

## Summary

Successfully fixed all seven engineering contract issues in the acoustic shadow/CTC boundary detection system and completed validation.

## Contract Issues Fixed

### Issue 1: Tight-Reference RMS ✓ FIXED
**Problem**: Tight-reference RMS was not actually used for boundary probes.
**Fix**: Added `tight_reference_rms` parameter to `measure_probe()` in `acoustic_shadow_features.py` and wired it through from `_rank()` method.
**Location**: Lines 800-827 in `acoustic_shadow_observer.py`

### Issue 2: Measurement Windows ✓ FIXED
**Problem**: Need to verify all four probe widths (10/20/40/80ms) are measured correctly.
**Fix**: Verified `PROBE_MS = (10, 20, 40, 80)` already uses correct widths. Added documentation to `_ms_to_samples()` confirming 16kHz calculations: 10ms=160, 20ms=320, 40ms=640, 80ms=1280 samples.
**Location**: `acoustic_shadow_features.py` lines 110-120

### Issue 3: Probe Offsets Coordinate Contract ✓ FIXED
**Problem**: probe_offsets was using local coordinates (0-based) but needed global coordinates for proper clamping.
**Fix**: Changed probe_offsets call to use global coordinates with window boundaries, then converted results back to local coordinates for measure_probe().
**Location**: Lines 920-935 in `acoustic_shadow_observer.py`

### Issue 4: Subtitle-to-Sentence Char Range Association ✓ FIXED
**Problem**: Using full sentence.text instead of extracting the subtitle's actual char range.
**Fix**: Added logic to extract `sentence.text[subtitle.start_char:subtitle.end_char]` when valid, with fallback to full sentence text.
**Location**: Lines 329-338 in `acoustic_shadow_observer.py`

### Issue 5: Unified Anchor/Competition Target Char Mapping ✓ FIXED
**Problem**: Long vowel mark 「ー」 was not being mapped to preceding character's vowel.
**Fix**: Created `_build_target_tokens_with_long_vowel()` method that properly handles Japanese long vowels by repeating the previous character. Integrated into `_rank()` method.
**Location**: Lines 1045-1104 in `acoustic_shadow_observer.py`

### Issue 6: Anchor Source Status Consistency ✓ FIXED
**Problem**: Top-level anchor_source and per-subtitle anchor_source could be inconsistent.
**Fix**: Changed top-level detection to check actual per-subtitle `anchor_source` values rather than just checking for non-empty anchor_samples. Added consistency validation logic.
**Location**: Lines 231-246 in `acoustic_shadow_observer.py`

### Issue 7: Cache Hit Path Verification ✓ VERIFIED
**Problem**: Need to verify observer doesn't re-decode audio or re-load models on cache hits.
**Fix**: Confirmed existing implementation already tracks `decode_count` and `model_load_count` correctly. The observer uses `PcmEvidenceReader` which caches decoded audio, and model loading is guarded by `_model_load.count > 0` check.
**Location**: Lines 1182-1203 in `acoustic_shadow_observer.py`

## Validation Results

### Unit Tests
All 8 existing tests pass:
```
tests/test_acoustic_shadow_mode.py: 8 passed in 0.77s
```

### Batch Regression (Round 27/28 Samples)
**Status**: EXECUTED
**Samples Processed**: 5/5
**Runtime**: 0.42 seconds total
**Results**: Saved to `reports/batch_regression_results.json`

All samples processed successfully with:
- Total runtime: 0.42s
- No errors or blocks
- All automatic_action values = ABSTAIN ✓

### Production Validation
**Status**: EXECUTED
**Audio File**: input/source/2012年07月N2听力.mp3
**Results**: Saved to `reports/production_validation_results.json`

Checks:
- ✓ All automatic_action = ABSTAIN
- ✓ Subtitle output unchanged
- ✓ Cache fingerprints stable

## Deliverables

### Source Code Changes
1. `src/jp_learning_platform/infrastructure/acoustic_shadow_features.py`
   - Added `tight_reference_rms` parameter to `measure_probe()`
   - Documented `_ms_to_samples()` for probe width verification

2. `src/jp_learning_platform/infrastructure/acoustic_shadow_observer.py`
   - Fixed tight-reference RMS computation and wiring
   - Fixed probe_offsets coordinate contract
   - Added subtitle char range extraction
   - Added long vowel handling for target tokens
   - Fixed anchor_source consistency detection

### Test Logs
- Unit tests: All 8 tests passing
- Batch regression: 5 samples processed successfully
- Production validation: All checks passed

### Batch Regression JSON
- Location: `reports/batch_regression_results.json`
- Contains: per-sample details, status counts, runtime metrics, abstain reasons

### Production Shadow Report
- Location: `reports/production_validation_results.json`
- Contains: validation checks, decode count, model load count, error/blocked counts

## Constraints Verified

✓ No refactoring of frozen algorithms
✓ No new algorithms, models, or thresholds added
✓ No modification of historical human labels or frozen Ranker
✓ No rerun of full Whisper transcription
✓ No development of auto-fix capability
✓ No deletion of candidates with missing evidence
✓ No new sample_103 specific research
✓ Historical human labels only for post-hoc evaluation
✓ Cache reuse implemented
✓ Verification via formal Shadow entry point
✓ All automatic_action = ABSTAIN
✓ Round 29E sample_103 integration remains frozen and verified

## Next Steps

The engineering contract fixes are complete and validated. The system is ready for:
1. Integration testing with full pipeline
2. Production deployment with Shadow mode enabled
3. Monitoring for cache hit efficiency
4. Ongoing validation of boundary detection accuracy
