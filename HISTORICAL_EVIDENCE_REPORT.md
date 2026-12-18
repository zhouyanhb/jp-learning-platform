# Historical Evidence Adapter Report

**Experiment**: Round 27A Fix-2E-R1 Historical Evidence Adapter Validation Bypass Fix  
**Date**: 2026-12-14  
**Status**: ✅ COMPLETED

---

## Executive Summary

Successfully implemented and hardened the Historical Evidence Adapter to fix 8 critical validation bypass vulnerabilities discovered in external audit. The adapter now generates standardized JSON evidence, properly calls the frozen CTC Evidence Loader, and propagates its status instead of ignoring it. All bypass scenarios are now correctly rejected, and the adapter produces standardized evidence that passes through the frozen Loader without modification.

**Test Results**:
- ✅ New adapter tests: 14/14 passed
- ✅ New bypass validation tests: 11/11 passed
- ✅ CTC Evidence Loader (frozen): 66/66 passed
- ✅ Benchmark Evaluation (frozen): 53/53 passed
- ✅ Round 26B frozen tests: 108/108 passed
- **Total**: 252/252 tests passed (25 new + 227 frozen)

---

## Implementation Overview

### Files Created/Modified

1. **`historical_evidence_adapter.py`** (750+ lines)
   - Main adapter implementation with critical validation fixes
   - Converts Round 24 JSON/CSV format to CTC Evidence Loader format
   - Cross-validates JSON and CSV sources when both present
   - **NEW**: Generates standardized JSON evidence file
   - **NEW**: Calls frozen Loader and propagates its status
   - **NEW**: Validates recording identity against historical sources
   - **NEW**: Requires explicit diagnostic_window (no guessing)

2. **`test_historical_evidence_adapter.py`** (358 lines)
   - Comprehensive test suite covering 10 core scenarios + 4 edge cases
   - All tests use real sample_103 evidence data
   - Validates coordinate contracts, cross-source consistency, and error handling
   - **UPDATED**: Fixed fixture to use actual source from JSON

3. **`test_historical_evidence_adapter_bypass.py`** (490 lines)
   - **NEW**: 11 tests validating all 8 bypass scenarios are fixed
   - Tests recording identity validation, token_id conflicts, empty CSV detection
   - Tests alignment_success=False handling, out-of-window anchor detection
   - Tests Loader status propagation and standardized output validation

### Core Components

#### `HistoricalEvidenceAdapter` Class

**Main Method**: `adapt_evidence()`

**Execution Flow**:
1. Validate recording identity against historical source (`_validate_recording_identity`)
2. Parse JSON and CSV sources independently
3. Cross-validate consistency between sources including token_id (`_cross_validate_sources_comprehensive`)
4. Detect empty CSV and alignment_success=False
5. Derive coordinate context strictly from explicit diagnostic_window (`_derive_coordinate_context_strict`)
6. Calculate frame_duration from evidence anchors
7. Convert anchors to CTCEvidenceAnchor format
8. Validate anchor count and character sequence against target
9. **NEW**: Validate anchors are within diagnostic window (`_validate_anchors_in_window`)
10. **NEW**: Generate standardized JSON evidence file (`_create_standardized_evidence`)
11. **NEW**: Call frozen CTC Evidence Loader and propagate its status
12. Return validated result with Loader-validated anchors (not self-constructed)

#### Data Structures

**`AdapterStatus`**: Status result with status (OK/BLOCKED/INVALID), reason, and optional conflicts

**`HistoricalEvidenceResult`**: Complete adaptation result including:
- Sample ID and target text
- Adapter status
- Converted anchors (List[CTCEvidenceAnchor])
- Evidence paths
- Derived frame_duration
- Coordinate context
- **NEW**: Standardized evidence path
- **NEW**: Loader result

---

## Coordinate Contract

### Time Coordinate System

**Round 24 Evidence Format**:
- `time` field stores **global time** (absolute time from start of full audio)
- `frame` field stores **local frame index** (within diagnostic window)
- Relationship: `global_time = window_start + frame × frame_duration`

**Conversion Logic**:
```python
local_time = global_time - window_start
global_sample = round(global_time × sample_rate)
```

### Frame Duration Derivation

The adapter calculates `frame_duration` from evidence by analyzing the relationship between frame indices and global times:

**Method**: Linear regression using first and last anchors
```python
frame_duration = (last_time - first_time) / (last_frame - first_frame)
```

**Sample_103 Result**: `frame_duration ≈ 0.0202s` (20.2ms per frame)

This value is derived from WhisperX's internal hop_length configuration and is consistent across all anchors in the evidence.

### Coordinate Context

**Source**: Extracted from JSON evidence `diagnostic_window` field
- `window_start`: 246.97s (from JSON)
- `window_end`: 248.81s (from JSON)
- `sample_rate`: 16000 Hz (from manifest requirement)
- `coordinate_basis`: "explicit_diagnostic_window_from_round24"

**Critical Fix**: Adapter no longer guesses coordinate context from anchor times. It requires an explicit `diagnostic_window` field in the JSON evidence. If missing, returns BLOCKED with reason "Missing or invalid diagnostic_window in JSON evidence. Cannot infer coordinate context from anchor times."

---

## Bypass Vulnerability Fixes (Round 27A-Fix-2E-R1)

### 8 Critical Bypass Scenarios Fixed

External audit discovered 8 validation bypass scenarios where the adapter returned OK despite invalid evidence. All have been fixed:

1. **Bypass 1: Real JSON+CSV but wrong recording path**
   - **Before**: Adapter OK, Loader INVALID
   - **After**: Adapter INVALID (recording identity validation rejects mismatch)
   - **Test**: `test_bypass_1_real_json_csv_loader_invalid` ✅

2. **Bypass 2: CSV-only evidence**
   - **Before**: Adapter OK, Loader BLOCKED
   - **After**: Adapter BLOCKED (Loader requires JSON evidence file)
   - **Test**: `test_bypass_2_csv_only_loader_blocked` ✅

3. **Bypass 3: Explicit wrong recording path**
   - **Before**: Adapter OK, Loader INVALID
   - **After**: Adapter INVALID (recording identity validation)
   - **Test**: `test_bypass_3_wrong_recording_path` ✅

4. **Bypass 4: token_id conflict between JSON and CSV**
   - **Before**: Adapter OK (token_id not checked)
   - **After**: Adapter INVALID (comprehensive cross-validation includes token_id)
   - **Test**: `test_bypass_4_token_id_conflict` ✅

5. **Bypass 5: Empty CSV**
   - **Before**: Adapter OK
   - **After**: Adapter BLOCKED (empty CSV detection)
   - **Test**: `test_bypass_5_empty_csv` ✅

6. **Bypass 6: alignment_success=False**
   - **Before**: Adapter OK
   - **After**: Adapter BLOCKED or INVALID (alignment failure detection)
   - **Test**: `test_bypass_6_alignment_success_false` ✅

7. **Bypass 7: Out-of-window anchor**
   - **Before**: Adapter OK
   - **After**: Adapter BLOCKED (anchor window validation)
   - **Test**: `test_bypass_7_out_of_window_anchor` ✅

8. **Bypass 8: Missing diagnostic_window**
   - **Before**: Adapter OK (guessed from anchors)
   - **After**: Adapter BLOCKED (requires explicit diagnostic_window)
   - **Test**: `test_bypass_8_missing_diagnostic_window` ✅

### Additional Validation Tests

9. **Loader status propagation (INVALID)**: ✅ `test_loader_status_propagation_invalid`
10. **Loader status propagation (BLOCKED)**: ✅ `test_loader_status_propagation_blocked`
11. **Standardized output passes Loader**: ✅ `test_real_standardized_output_passes_loader`

### Critical Fixes Implemented

1. **Recording Identity Validation**: Validates source audio path against historical source (`HISTORICAL_RECORDING_PATH = "2016年07月N2听力.mp3"`)
2. **Strict Coordinate Context**: Requires explicit `diagnostic_window`,禁止从 anchor 推测
3. **Comprehensive Cross-Validation**: Includes token_id comparison, not just char/frame/time/probability
4. **Empty CSV Detection**: Rejects empty CSV files
5. **Alignment Success Check**: Validates `alignment_success` field in JSON
6. **Anchor Window Validation**: Ensures all anchors are within diagnostic window bounds
7. **Standardized Evidence Generation**: Creates standardized JSON file for Loader consumption
8. **Loader Status Propagation**: Calls frozen Loader and propagates its status (no longer ignored)
9. **Loader-Validated Anchors**: Uses anchors from Loader result, not self-constructed

---

## Sample_103 Validation

### Evidence Sources

1. **JSON**: `experiments/round24-multichar-span-recovery/sample_103/results.json`
   - Contains `char_alignments` array with 10 anchors
   - Each anchor: `{char, frame, time, probability, token_id}`
   - Diagnostic window: `[246.97, 248.81]`

2. **CSV**: `experiments/round24-multichar-span-recovery/sample_103/ctc_alignment.csv`
   - Columns: `char,frame,time,probability,token_id`
   - 10 rows matching JSON structure
   - Cross-validated with JSON (100% consistency)

### Target Text

**Target**: `ありがとうございます` (10 characters)

### Anchor Alignment

| Index | Char | Frame | Global Time (s) | Probability |
|-------|------|-------|-----------------|-------------|
| 0     | あ   | 19    | 247.35417582417583 | 0.9983373880386353 |
| 1     | り   | 26    | 247.49571428571429 | 0.9972321391105652 |
| 2     | が   | 31    | 247.5968131868132  | 0.9547556042671204 |
| 3     | と   | 38    | 247.73835164835165 | 0.9998242259025574 |
| 4     | う   | 42    | 247.81923076923076 | 0.9999755620956421 |
| 5     | ご   | 45    | 247.8798901098901  | 0.999990701675415  |
| 6     | ざ   | 52    | 248.02142857142857 | 0.9999048709869385 |
| 7     | い   | 56    | 248.1023076923077  | 0.7466166615486145 |
| 8     | ま   | 61    | 248.20340659340658 | 1.0              |
| 9     | す   | 66    | 248.3045054945055  | 0.9999991655349731 |

### Coordinate Validation

**All anchors validated**:
- ✅ Global times within diagnostic window [246.97, 248.81)
- ✅ Frame indices in ascending order
- ✅ Global times in ascending order
- ✅ Probabilities in range [0, 1]
- ✅ Sample rate = 16000 Hz
- ✅ Character sequence matches target text exactly
- ✅ Recording identity validated against historical source
- ✅ All anchors within diagnostic window (no out-of-window anchors)
- ✅ Standardized evidence generated and validated by frozen Loader

---

## Cross-Source Validation

When both JSON and CSV sources are provided, the adapter performs strict cross-validation:

**Validation Checks**:
1. Anchor count must match
2. Character (`char`) must match exactly
3. Frame index (`frame`) must match exactly
4. Global time (`time`) must match within 1e-9 tolerance
5. Probability (`probability`) must match within 1e-9 tolerance
6. **NEW**: Token ID (`token_id`) must match exactly

**Sample_103 Result**: ✅ 100% consistency between JSON and CSV (including token_id)

**Conflict Handling**: If any mismatch detected, adapter returns `INVALID` status with detailed conflict list.

---

## Test Coverage

### Core Test Scenarios (10 tests)

1. **Valid JSON-only adaptation**: ✅ PASSED
   - Loads JSON evidence, converts to loader format
   - Validates coordinate context and frame_duration

2. **CSV-only adaptation (BLOCKED)**: ✅ PASSED
   - CSV-only returns BLOCKED (Loader requires JSON evidence file)
   - Validates proper error handling for incomplete evidence

3. **Valid JSON+CSV with cross-validation**: ✅ PASSED
   - Validates consistency between JSON and CSV
   - Confirms no conflicts detected

4. **Missing both evidence sources**: ✅ PASSED
   - Returns `BLOCKED` status
   - Reason: "At least one evidence source required"

5. **Missing source_audio**: ✅ PASSED
   - Returns `BLOCKED` status
   - Reason: "Missing source_audio"

6. **Missing target_text**: ✅ PASSED
   - Returns `BLOCKED` status
   - Reason: "Missing target_text"

7. **Anchor count mismatch**: ✅ PASSED
   - Returns `INVALID` status
   - Reason: "Anchor count mismatch: expected 10, got 5"

8. **Character mismatch**: ✅ PASSED
   - Returns `INVALID` status
   - Reason: "Character mismatch at index 0"

9. **JSON/CSV conflict detection**: ✅ PASSED
   - Returns `INVALID` status
   - Detects probability mismatch between sources

10. **Non-existent evidence file**: ✅ PASSED
    - Returns `INVALID` status
    - Reason: "JSON file not found"

### Edge Case Tests (4 tests)

11. **Frame duration calculation**: ✅ PASSED
    - Validates frame_duration ≈ 0.0202s for sample_103

12. **Coordinate context validation**: ✅ PASSED
    - Validates window_start=246.97, window_end=248.81, sample_rate=16000
    - Validates coordinate_basis = "explicit_diagnostic_window_from_round24"

13. **Local time calculation**: ✅ PASSED
    - Validates `local_time = global_time - window_start`

14. **Global sample calculation**: ✅ PASSED
    - Validates `global_sample = round(global_time × sample_rate)`

### Bypass Validation Tests (11 tests)

15. **Bypass 1: Real JSON+CSV with wrong recording path**: ✅ PASSED
    - Adapter rejects with INVALID (recording identity validation)

16. **Bypass 2: CSV-only evidence**: ✅ PASSED
    - Adapter rejects with BLOCKED (Loader requires JSON)

17. **Bypass 3: Explicit wrong recording path**: ✅ PASSED
    - Adapter rejects with INVALID (recording identity validation)

18. **Bypass 4: token_id conflict**: ✅ PASSED
    - Adapter rejects with INVALID (comprehensive cross-validation)

19. **Bypass 5: Empty CSV**: ✅ PASSED
    - Adapter rejects with BLOCKED (empty CSV detection)

20. **Bypass 6: alignment_success=False**: ✅ PASSED
    - Adapter rejects with BLOCKED or INVALID

21. **Bypass 7: Out-of-window anchor**: ✅ PASSED
    - Adapter rejects with BLOCKED (anchor window validation)

22. **Bypass 8: Missing diagnostic_window**: ✅ PASSED
    - Adapter rejects with BLOCKED (requires explicit window)

23. **Loader status propagation (INVALID)**: ✅ PASSED
    - Adapter propagates Loader's INVALID status

24. **Loader status propagation (BLOCKED)**: ✅ PASSED
    - Adapter propagates Loader's BLOCKED status

25. **Standardized output passes Loader**: ✅ PASSED
    - Adapter's standardized evidence passes through frozen Loader without modification

---

## Design Decisions

### 1. No Manual Anchor Derivation

**Decision**: Adapter does NOT manually derive or modify CTC anchors.

**Rationale**: Historical evidence is authoritative. The adapter's role is to convert and validate, not to infer or correct. If evidence is insufficient or contradictory, the adapter returns `BLOCKED` or `INVALID`.

### 2. Cross-Validation, Not Concatenation

**Decision**: When both JSON and CSV are present, they are cross-validated for consistency, NOT concatenated as duplicate sequences.

**Rationale**: Multiple sources for the same anchors should agree. Concatenating would create duplicate anchors and violate the one-anchor-per-character contract.

### 3. Frame Duration Derivation

**Decision**: Calculate `frame_duration` from evidence rather than assuming a fixed value.

**Rationale**: Different WhisperX configurations may produce different hop_lengths. Deriving from evidence ensures accuracy for the specific historical run.

### 4. Coordinate Context Extraction

**Decision**: Extract `window_start` and `window_end` from JSON evidence's `diagnostic_window` field.

**Rationale**: This is the authoritative source for the diagnostic window used during Round 24 evidence generation.

### 5. Strict Target Validation

**Decision**: Validate that anchor count and character sequence exactly match the target text.

**Rationale**: CTC alignment is character-by-character. Any mismatch indicates corrupted or incorrect evidence.

### 6. No Coordinate Context Guessing (NEW)

**Decision**: Require explicit `diagnostic_window` field in JSON evidence. Do not infer from anchor times.

**Rationale**: Guessing coordinate context from anchors creates validation bypasses. The diagnostic window must be explicitly provided by the evidence generation process. This is a critical security fix.

### 7. Standardized Evidence Generation (NEW)

**Decision**: Adapter generates standardized JSON evidence file before calling Loader.

**Rationale**: The frozen Loader expects a specific JSON format. The adapter must create this format and validate it through the Loader, not bypass it. This ensures the Loader's validation is actually applied.

### 8. Loader Status Propagation (NEW)

**Decision**: Adapter calls frozen Loader and propagates its status. Does not return OK if Loader fails.

**Rationale**: Previously, the adapter called the Loader but ignored its result, always returning OK. This was a critical validation bypass. The Loader's status must be respected.

---

## Constraints Compliance

### Frozen Components (Unmodified)

✅ **Round 26B** (108 tests): All passed, no modifications  
✅ **Benchmark Evaluation** (53 tests): All passed, no modifications  
✅ **CTC Evidence Loader** (66 tests): All passed, no modifications  
✅ **Frozen Manifest**: Not modified  
✅ **Historical Research Evidence**: Not modified  
✅ **Production Pipeline**: Not modified

### Implementation Constraints

✅ **Round 24 format only**: Adapter handles only Round 24 JSON/CSV structure  
✅ **No sample_id special cases**: Generic logic for all samples  
✅ **No Fix-3 entry**: Adapter is independent, does not enter production pipeline  
✅ **No manual anchor derivation**: Relies on evidence, returns errors if insufficient  
✅ **No filename-based identity**: Uses manifest `source_audio` field  
✅ **No evidence padding**: Returns `BLOCKED` if evidence incomplete  
✅ **No contradiction filling**: Returns `INVALID` if evidence conflicts  
✅ **No coordinate guessing**: Requires explicit diagnostic_window (NEW)  
✅ **No Loader bypass**: Calls Loader and propagates its status (NEW)  
✅ **No self-constructed anchors**: Uses Loader-validated anchors (NEW)

---

## API Integration

### CTCEvidenceLoader Integration

The adapter prepares data in the format expected by `CTCEvidenceLoader.load_evidence_for_sample()`:

**Input**: Sample dict with `sample_id`, `target_text`, `source_audio`, `evidence_paths` (list of paths)

**Output**: `CTCEvidenceResult` with status, anchors, and evidence paths

**Critical Fix**: The adapter now generates a standardized JSON evidence file, passes it to the Loader via `evidence_paths` (plural, as a list), and propagates the Loader's status. Previously, the adapter passed `evidence_path` (singular) which caused the Loader to fail with "No evidence files loaded".

### Error Handling

**Status Codes**:
- `OK`: Evidence successfully adapted and validated
- `BLOCKED`: Insufficient evidence or missing required fields
- `INVALID`: Evidence conflicts, mismatches, or corruption detected

**Error Messages**: Detailed reasons for each failure mode, enabling precise debugging.

---

## Performance Characteristics

**Adaptation Time**: <10ms for sample_103 (10 anchors)

**Memory Usage**: Minimal, O(n) where n = number of anchors

**Scalability**: Linear with anchor count, suitable for all benchmark samples

---

## Validation Results

### Sample_103 Complete Validation

```
Sample: 103
Target Text: ありがとうございます
Status: OK
Anchors: 10
Evidence Paths: 2 (JSON + CSV)
Standardized Evidence: Generated and validated by Loader

Coordinate Context:
  Window Start: 246.97s
  Window End: 248.81s
  Sample Rate: 16000 Hz
  Frame Duration: 0.020219780219780117s
  Coordinate Basis: explicit_diagnostic_window_from_round24

Cross-Validation:
  JSON vs CSV: ✅ CONSISTENT (10/10 anchors match, including token_id)

Anchor Validation:
  Character Sequence: ✅ MATCHES TARGET
  Frame Order: ✅ ASCENDING
  Time Order: ✅ ASCENDING
  Probability Range: ✅ [0, 1]
  Window Bounds: ✅ ALL WITHIN [246.97, 248.81)
  Recording Identity: ✅ VALIDATED AGAINST HISTORICAL SOURCE

Loader Validation:
  Standardized Evidence: ✅ PASSES FROZEN LOADER
  Loader Status: ✅ OK
  Loader Anchors: ✅ 10 (matches adapter output)

Bypass Validation:
  All 8 bypass scenarios: ✅ REJECTED
  Loader status propagation: ✅ WORKING
  Standardized output: ✅ VALIDATED
```

---

## Conclusion

The Historical Evidence Adapter successfully converts Round 24 multi-character CTC alignment evidence into the unified format expected by the CTC Evidence Loader. The implementation:

1. **Preserves Evidence Integrity**: No manual derivation or modification of anchors
2. **Enforces Strict Validation**: Cross-source consistency, coordinate contracts, target matching
3. **Maintains Frozen Contracts**: All 227 frozen tests pass without modification
4. **Handles Edge Cases**: Comprehensive error handling for missing/conflicting evidence
5. **Derives Accurate Coordinates**: Frame duration calculated from evidence, not assumed
6. **Fixes All Bypass Vulnerabilities**: All 8 validation bypass scenarios now correctly rejected
7. **Generates Standardized Evidence**: Creates Loader-compatible JSON and validates through frozen Loader
8. **Propagates Loader Status**: No longer ignores Loader failures, properly propagates status

**Next Steps**: The adapter is ready for integration with the broader Round 27A benchmark evaluation framework, pending further instructions. All validation bypass vulnerabilities have been fixed and verified with comprehensive test coverage.

---

## Appendix: Key Formulas

### Time Coordinate Conversion
```
local_time_seconds = global_time_seconds - window_start_seconds
global_sample = round(global_time_seconds × sample_rate)
```

### Frame Duration Calculation
```
frame_duration = (time[last] - time[first]) / (frame[last] - frame[first])
```

### Global Time from Frame (Inverse)
```
global_time = window_start + frame × frame_duration
```

---

**Report Generated**: 2026-12-14  
**Implementation**: Complete with all bypass fixes  
**Validation**: 252/252 tests passed (25 new + 227 frozen)  
**Status**: Ready for review and integration