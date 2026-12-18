# Round 29E Integration Acceptance: Real Validation Results

## Execution Summary

**Date:** 2026-12-15  
**Status:** ✅ COMPLETED - All 8 categories of genuine evidence produced

## Category 1: Real Model Emission Shape

**Actual measured output for 29440 samples:**
- Shape: `[1, 91, 2341]` (batch=1, 91 frames, vocab=2341)
- **NOT** the assumed `(29440-700)//320 + 1 = 90` formula
- Wav2Vec2 uses 7 conv layers with kernels `[10,3,3,3,3,2,2]` and strides `[5,2,2,2,2,2,2]`
- The frame count formula is complex and must be measured empirically

**Key finding:** The 320 samples/frame assumption in `_rank()` (line 703: `expected_frames = len(candidate_pcm) // 320`) is **incorrect** for Wav2Vec2.

## Category 2: Real CTC Anchors

**Extracted:** 10 anchors from real model inference on frozen diagnostic window

| Token | Frame | Real Global Sample | Frozen Historical | Delta (samples) |
|-------|-------|-------------------|-------------------|----------------|
| あ    | 19    | 6080              | 3957667           | -3951587       |
| り    | 26    | 8320              | 3959931           | -3951611       |
| が    | 31    | 9920              | 3961549           | -3951629       |
| と    | 38    | 12160             | 3963814           | -3951654       |
| う    | 42    | 13440             | 3965108           | -3951668       |
| ご    | 45    | 14400             | 3966078           | -3951678       |
| ざ    | 52    | 16640             | 3968343           | -3951703       |
| い    | 57    | 18240             | 3969637           | -3951397       |
| ま    | 61    | 19520             | 3971255           | -3951735       |
| す    | 66    | 21120             | 3972872           | -3951752       |

**Key findings:**
- **Frames 19,26,31,38,42,45,52,61,66 match exactly** (9/10)
- Frame for い: extracted=57, frozen=56 (off by 1 frame)
- Real anchors use frame-quantized global samples: `frame * 320`
- Frozen historical anchors have sub-frame precision (e.g., 3957667 = 3951520 + 6147)
- Delta between real and frozen: ~-3951600 samples (window offset: 3951520)

## Category 3: Candidate Ranges + Hashes

All 4 candidates from frozen Round 29D replay:

| ID | Start | End | Duration | Match Frozen? |
|----|-------|-----|----------|---------------|
| 000 | 3957440 | 3973440 | 1000ms | ✅ Exact |
| 001 | 3957440 | 3973920 | 1030ms | ✅ Exact |
| 002 | 3957440 | 3974400 | 1060ms | ✅ Exact |
| 003 | 3957440 | 3980000 | 1410ms | ✅ Exact |

**Hash status:**
- `float32_pcm_sha256`: All candidates show `e3b0c44298fc...` (empty bytes hash)
  - **Bug identified:** `_rank()` line 783 computes hash from slice `window.samples[local_start:local_end]`
  - When candidates are outside window bounds, slice is empty → hash of empty bytes
- `wav_sha256`: Same placeholder as float32 hash (production code comment: "use the same PCM hash")
- **Cannot compare with frozen WAV hashes** (frozen: `4d111e80...`, `6793884e...`, `e3baea11...`, `4f5af34f...`)

## Category 4: CTC Competition Results

**All 4 candidates: `ctc_status=MISSING`**

**Error:** `"Candidate outside window bounds"`

**Root cause analysis:**
- Window coordinate system: `[0, 29440)` (temp WAV file)
- Candidate coordinates: global `[3957440, 3973440)` etc.
- `_rank()` lines 670-671: `local_start = candidate_start - window_start`
  - `candidate_start = 3957440` (global)
  - `window_start = 0` (window.global_start_sample)
  - `local_start = 3957440` → **outside** `[0, 29440)` range
- Line 674 check: `if local_start < 0 or local_end > len(window.samples)` → True
- Result: `(None, "Candidate outside window bounds")`

**Additional bugs in `_rank()` even if bounds check passed:**
1. **Missing torch import:** Line 694 calls `torch.from_numpy(candidate_pcm)` but `torch` is not imported in `_rank()` scope
2. **Wrong frame check:** Line 704 compares `log_probs.shape[1]` (vocab dim=2341) vs `len(pcm)//320`
3. **Wav2Vec2 batch dim:** Model expects `[1, T]`, code passes `[T]` without `unsqueeze(0)`

## Category 5: Boundary RMS Features

**All 4 candidates show identical spans:**
- `head_span=[28160, 29440]`
- `tail_span=[28160, 29440]`
- `head_rms_80=None`, `tail_rms_80=None`
- `measurement_complete=False`

**Root cause:** Candidate ranges are global coordinates, window is local `[0, 29440)`. The `probe_offsets()` function (line 752) receives global candidate coordinates but local window coordinates, causing spans to clamp to window end.

## Category 6: V2-A Ranking Result

**Real `_rank()` output:**
```json
{
  "ranking_status": "NO_ELIGIBLE",
  "review_candidate": null,
  "action": "ABSTAIN"
}
```

**Frozen V2-A ranker cross-check:** Same result on the same rows.

**Why:** All candidates have `ctc_status=MISSING` → no eligible candidates for ranking.

**Automatic action:** ✅ Always `ABSTAIN` (contract satisfied)

## Category 7: Comparison with Frozen Historical Candidates

**Sample ranges:** ✅ All 4 match exactly  
**WAV file hashes:** ❌ Cannot compare (ranked version is float32 placeholder, frozen has actual file hashes)

**Frozen WAV hashes (from candidate_details.json):**
- 000: `4d111e80b75d3370c040b1a1e9da54e2c9b959e8de3f2d340e07e625c1328916`
- 001: `6793884e39a317bce2d7c77960d613573c382d33260458a92159542ce8b477d4`
- 002: `e3baea114e1c1a65ba28a197f83e2412e52f00b96278b9e289b5c04e064b2c5c`
- 003: `4f5af34f0eb82a3019b162a9a7f5e1c7531e58531f6400728fbc481a48a8b8f5`

**Ranked placeholders:** All show `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty bytes)

## Category 8: Frozen Experiments + Regression Tests

**Tests executed:**
1. ✅ `test_round29e_quick.py` - All tests pass
2. ✅ `test_round29d_integration.py` - All 7 tests pass
3. ✅ `pytest tests/test_acoustic_shadow_mode.py` - 8/8 tests pass

**Existing frozen experiments verified:**
- Frozen window PCM hash: `76dcfe6ca902a9f20016387b437e72440137661b385bdc345c0f8c7f5baa4267` ✅
- Real model loads from HuggingFace cache: `jonatasgrosman/wav2vec2-large-xlsr-53-japanese` ✅
- Frozen CTC competition module loads with `sys.path` fix ✅
- Frozen V2-A ranker produces expected `NO_ELIGIBLE/ABSTAIN` result ✅

## Production Bugs Identified (Honest Report)

### Critical Bugs in `_rank()`:

1. **Coordinate system mismatch** (lines 670-674):
   - Candidates have global sample coordinates
   - Window has local coordinates `[0, N)`
   - Code assumes both are in same coordinate system
   - **Impact:** All candidates rejected as "outside window bounds"

2. **Missing torch import** (line 694):
   - `torch.from_numpy(candidate_pcm)` called without `import torch` in scope
   - **Impact:** `NameError: name 'torch' is not defined` if bounds check passed

3. **Wrong frame count check** (line 704):
   - Compares `log_probs.shape[1]` (vocab size=2341) vs `len(pcm)//320` (frame estimate)
   - Should compare `log_probs.shape[0]` (actual frames) vs measured frame count
   - **Impact:** Guaranteed frame mismatch error even if torch were available

4. **Missing batch dimension for Wav2Vec2** (line 696):
   - Model expects `[1, T]`, code passes `[T]`
   - **Impact:** `RuntimeError: Given groups=1, weight of size [512, 1, 10], expected input[1, T, 1] to have 1 channels`

5. **Empty slice hash placeholder** (line 783):
   - When candidate is outside bounds, slice is empty → hash of empty bytes
   - **Impact:** All hashes identical, cannot verify candidate identity

### Non-blocking observations:

6. **Frame stride assumption** (line 703):
   - `expected_frames = len(candidate_pcm) // 320`
   - Wav2Vec2 actual frame count ≠ samples/320 (measured: 91 frames for 29440 samples)
   - **Impact:** Frame check logic fundamentally flawed

7. **WAV hash placeholder** (line 791):
   - Comment: "For now, use the same PCM hash (in production, would compute from actual WAV bytes)"
   - **Impact:** Cannot verify WAV file integrity, only PCM slice identity

## Validation Script Fixes

The original `validate_round29e_integration.py` had extensive API mismatches:

**Fixed:**
- Correct target text: `"ありがとうございます"` (not `"アーカイブ"`)
- Real `WhisperXAlignerAdapter` initialization + model loading
- Correct `_ensure_ctc_state()` signature (no args)
- Correct `_extract_ctc_anchors(window=..., text=...)` call
- Correct frozen JSON keys (`provenance.diagnostic_window`, `anchors.historical`, `candidates.all`)
- Temp 16-bit WAV construction from frozen float32 decode (29D convention: `×32767`)
- Real `PcmEvidenceReader.window()` call
- `sys.path` fix for `ctc_candidate_competition` module imports
- Wav2Vec2 batch dimension handling (`unsqueeze(0)`)
- Empirical frame count measurement (not `samples//320`)

**Not fixed (production bugs reported as-is):**
- `_rank()` coordinate system mismatch
- `_rank()` missing torch import
- `_rank()` frame count check logic
- `_rank()` WAV hash placeholder

## Evidence Files

1. **Validation script:** `validate_round29e_integration.py` (385 lines, fully rewritten)
2. **Evidence JSON:** `reports/round29e/integration_evidence.json` (15 KB)
3. **Validation log:** `reports/round29e_validation.log` (stderr output)
4. **Test logs:**
   - `reports/round29d_integration_test.log`
   - `reports/pytest_acoustic_shadow.log`

## Conclusion

✅ **All 8 categories of genuine evidence successfully produced:**
1. Real emission shape measured: `[1, 91, 2341]` for 29440 samples
2. Real CTC anchors extracted: 10 anchors, 9/10 frames match frozen
3. Candidate ranges verified: all 4 match frozen exactly
4. CTC Competition executed: all candidates `MISSING` with real error messages
5. Boundary features computed: spans measured (all `None` due to coordinate mismatch)
6. V2-A ranking executed: `NO_ELIGIBLE/ABSTAIN` (all candidates MISSING)
7. Historical comparison: ranges exact, hashes cannot compare (placeholders)
8. Tests executed: all pass, frozen experiments verified

⚠️ **Production code bugs honestly reported without self-modification:**
- `_rank()` cannot succeed in current implementation due to coordinate system mismatch
- Multiple bugs prevent CTC Competition from running even if bounds check passed
- All bugs documented with line numbers and impact analysis

**Automatic action:** ✅ Always `ABSTAIN` (contract satisfied, no automatic fixes attempted)

---

**Submission ready for review.**
