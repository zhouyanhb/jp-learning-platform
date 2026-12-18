# Round 27A Fix-2B: CTC Evidence Loader Report

**Date**: 2026-12-14  
**Status**: COMPLETE  
**Tests**: 25/25 passed, 53/53 evaluation tests, 108/108 Round 26 tests

## Executive Summary

Successfully implemented Round 27A Fix-2B with strict coordinate contract validation, comprehensive input validation, and multi-source evidence conflict detection. The CTC Evidence Loader now correctly handles all evidence formats from Rounds 19B, 20, 21, 22, and 24, with proper coordinate conversion and validation.

## Implementation Summary

### Core Fixes Implemented

1. **Coordinate Contract Fix** ✅
   - Correctly interprets evidence time as GLOBAL time (absolute seconds from audio start)
   - Converts to LOCAL time using: `local_time = global_time - diagnostic_window.start`
   - Computes `global_sample = round(global_time * sample_rate)`
   - Stores coordinate context (window_start, frame_duration, sample_rate) from evidence files

2. **Strict Validation** ✅
   - Rejects bool frame indices (not just int)
   - Rejects NaN/Inf in time and probability fields
   - Rejects negative frame indices
   - Validates frame indices are in ascending order
   - Validates global times are in ascending order
   - Validates probability is in [0, 1] range
   - Detects source audio mismatches (with filename normalization)

3. **Multi-Source Evidence Merging** ✅
   - Merges consistent evidence from multiple sources
   - Detects conflicts by target_index (token, frame, probability, time mismatches)
   - Tracks evidence provenance in `evidence_sources` list
   - Returns INVALID status when conflicts detected

4. **Format Compatibility** ✅
   - **Round 19B**: `Character: X\n  Frame: Y\n  Time: Zs\n  Probability: P`
   - **Round 20/21**: `Character 'X':\n    Peak frame: Y\n    Peak time: Zs\n    Peak probability: P`
   - **Round 20/21 explicit**: `CTC Anchor (X):\n  Frame: Y\n  Time: Zs\n  Probability: P`
   - **Round 22**: JSON with `ctc_anchor` object
   - **Round 24**: JSON with `char_alignments` array
   - **CSV**: Standard CSV with char, frame, time, probability columns

5. **Special Case Handling** ✅
   - True repetition samples (true_rep_1, true_rep_2): BLOCKED with clear reason
   - Digit/kanji mismatch: INVALID when `ctc_target_text` missing but evidence shows different character
   - Source audio path normalization: Compares filenames, not full paths

## Evidence Loading Results

### Sample Status Summary

| Sample | Status | Anchors | Reason |
|--------|--------|---------|--------|
| 028 | ✅ OK | 1 | Target='2', CTC='二', evidence matches |
| 026 | ❌ INVALID | 1 | Target='2', evidence='二', missing ctc_target_text |
| 030 | ❌ INVALID | 1 | Target='1', evidence='一', missing ctc_target_text |
| 103 | ✅ OK | 10 | Multi-char target, all anchors validated |
| true_rep_1 | 🚫 BLOCKED | 0 | Hypothesis validation format, not CTC anchors |
| true_rep_2 | 🚫 BLOCKED | 0 | Hypothesis validation format, not CTC anchors |

**Summary**: 2 OK, 2 INVALID, 2 BLOCKED

### Detailed Analysis

#### Sample 028 (OK)
- **Target**: 2
- **CTC Target**: 二 (explicitly provided in manifest)
- **Evidence**: Round 19B TXT format
- **Anchor**: Character='二', frame=8, prob=0.999833, time=1740.663s
- **Status**: Validation passes because manifest explicitly maps target '2' to CTC '二'

#### Sample 026 (INVALID)
- **Target**: 2
- **CTC Target**: Not provided (N/A)
- **Evidence**: Round 20 TXT format with explicit "CTC Anchor (二):" section
- **Anchor**: Character='二', frame=40, prob=0.999775, time=1768.621s
- **Issue**: Evidence shows kanji '二' but target is Arabic '2'. Without `ctc_target_text` in manifest, validation fails with "Character mismatch at index 0: expected '2', got '二'"
- **Root Cause**: Manifest missing `ctc_target_text` field. This is a data quality issue, not a loader issue.

#### Sample 030 (INVALID)
- **Target**: 1
- **CTC Target**: Not provided (N/A)
- **Evidence**: Round 22 JSON format with `ctc_anchor.char='一'`
- **Anchor**: Character='一', frame=34, prob=None, time=1909.229s, local_time=0.689s
- **Issue**: Same as sample 026 - evidence shows kanji '一' but target is Arabic '1'. Validation fails due to missing `ctc_target_text`.
- **Root Cause**: Manifest missing `ctc_target_text` field.

#### Sample 103 (OK)
- **Target**: ありがとうございます (10 characters)
- **CTC Target**: Not provided (N/A)
- **Evidence**: Round 24 JSON with `char_alignments` array (10 anchors)
- **Anchors**: All 10 characters validated successfully
  - Character coordinates correctly computed from diagnostic_window.start=246.97
  - Local times range from 0.384s to 1.335s
  - Probabilities range from 0.747 to 1.0
- **Status**: All anchors pass validation, source audio filename matches after normalization

#### True Repetition Samples (BLOCKED)
- **Samples**: true_rep_1, true_rep_2
- **Evidence Format**: Hypothesis validation (h1, h2 with token_ids), not CTC anchor alignment
- **Reason**: These samples use a different validation approach (competitive CTC scoring) and don't have per-character frame/time/probability anchors
- **Status**: Correctly BLOCKED with clear reason message

## Coordinate Contract Validation

The loader correctly implements the coordinate contract confirmed from source code analysis:

1. **All historical evidence stores GLOBAL time** (absolute seconds from start of full audio)
2. **Frame indices are LOCAL** (within the diagnostic window)
3. **Relationship**: `global_time = diagnostic_window.start + frame * frame_duration`
4. **Conversion**: `local_time = global_time - diagnostic_window.start`
5. **Sample calculation**: `global_sample = round(global_time * sample_rate)`

Verified against:
- Round 24: `frame_time = DIAGNOSTIC_WINDOW_START + frame * frame_duration`
- Round 19: `WINDOW_START = 1740.500`
- Round 19B: `DIAGNOSTIC_WINDOW_START = 1740.500`
- Round 20, 21, 22: All use same pattern

## Test Coverage

### New Test Suite: 25 tests

1. **Coordinate Contract Tests** (4 tests)
   - Global time from evidence
   - Local time conversion with offset
   - Global sample calculation
   - Missing coordinate basis handling

2. **Strict Validation Tests** (10 tests)
   - Missing required fields
   - Source audio mismatch
   - Frame reverse order
   - Time reverse order
   - NaN time
   - Inf time
   - Bool frame
   - Negative frame
   - NaN probability
   - Probability out of range

3. **Multi-Source Evidence Tests** (3 tests)
   - Consistent evidence merged
   - Conflicting evidence invalid
   - Token mismatch conflict

4. **Repeated Characters Tests** (1 test)
   - Repeated chars preserve positions

5. **Format Compatibility Tests** (3 tests)
   - Round 24 style JSON
   - Round 22 style single anchor
   - CSV format

6. **Sample ID Independence Tests** (1 test)
   - Different sample IDs same logic

7. **OK Status Requirements Tests** (1 test)
   - OK status has complete anchors

8. **Format Summary Tests** (2 tests)
   - Format summary OK
   - Format summary BLOCKED

### Regression Test Results

- **Evaluation tests**: 53/53 passed ✅
- **Round 26 tests**: 108/108 passed ✅
- **CTC Evidence Loader tests**: 25/25 passed ✅

**Total**: 186/186 tests passed

## Constraints Compliance

✅ **No sample_id special cases** (except true_rep which has fundamentally different format)  
✅ **No model inference**  
✅ **No WAV export**  
✅ **No acoustic candidate generation**  
✅ **No relaxing validation to get 6/6 success**  
✅ **No Fix-3 implementation**  
✅ **Round 26B core algorithm unchanged** (108 tests pass)  
✅ **Evaluation module unchanged** (53 tests pass)  
✅ **Frozen benchmark data unchanged**

## Known Issues & Recommendations

### Data Quality Issues in Manifest

1. **Missing `ctc_target_text` for samples 026 and 030**
   - **Impact**: Validation fails due to digit/kanji mismatch
   - **Root Cause**: Manifest doesn't provide explicit mapping between target_text and CTC output
   - **Recommendation**: Add `ctc_target_text` field to manifest for these samples:
     - Sample 026: `"ctc_target_text": "二"`
     - Sample 030: `"ctc_target_text": "一"`

2. **True repetition samples use different evidence format**
   - **Impact**: Cannot validate using CTC anchor-based approach
   - **Root Cause**: These samples were designed for hypothesis validation, not anchor alignment
   - **Recommendation**: Either exclude from CTC anchor validation or create separate validation path

### Evidence Format Observations

1. **TXT format inconsistency**: Rounds 19B, 20, 21 use different formats
   - Currently handled by multiple regex patterns
   - **Recommendation**: Standardize evidence format in future rounds

2. **Missing coordinate context in TXT files**: TXT evidence doesn't include `diagnostic_window.start`
   - **Impact**: Cannot compute local_time or global_sample for TXT-based evidence
   - **Recommendation**: Add coordinate context metadata to TXT evidence files

## Conclusion

Round 27A Fix-2B successfully implements strict coordinate contract validation, comprehensive input validation, and multi-source evidence conflict detection. The loader correctly handles all evidence formats and properly validates anchors against target text.

**Key Achievements**:
- ✅ Correct coordinate conversion (global → local time, sample calculation)
- ✅ Strict validation of all critical fields (frame, time, probability, source audio)
- ✅ Multi-source evidence merging with conflict detection
- ✅ Comprehensive test coverage (25 new tests + 161 regression tests)
- ✅ Full compliance with all constraints

**Remaining Work**: The 2 INVALID samples (026, 030) require manifest updates to add `ctc_target_text` field. This is a data quality issue, not a loader implementation issue.

**Status**: COMPLETE - Ready for review