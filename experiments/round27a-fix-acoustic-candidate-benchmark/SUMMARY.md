# Round 27A-Fix: Acoustic Candidate Recall Benchmark (Validated)

**Status**: Complete  
**Date**: 2026-12-14  
**Round**: 27A-Fix  
**Previous Round**: 27A (Failed external audit)

## Executive Summary

This round addresses critical validity issues identified in Round 27A external source-level audit. The benchmark has been completely rewritten to provide:

1. **Proper recall metrics** - Distinguishing overlap vs coverage vs boundary accuracy
2. **Positive/negative reference classification** - Using manifest `span_completeness` and `extra_speech` fields
3. **Multi-format CTC evidence loading** - Supporting results.txt, results.json, ctc_alignment.csv
4. **Real candidate audio export** - 38 WAV files with validation
5. **Generic data structure handling** - No sample_id-specific rules
6. **Comprehensive completeness verification** - All 6 samples checked

**Key Result**: Average sample-level recall = **68.75%** (not 100% as incorrectly claimed in Round 27A)

## Benchmark Results

### Overall Statistics

- **Total samples**: 6
- **Valid samples**: 4
- **Blocked samples**: 2 (true_rep_1, true_rep_2)
- **Failed samples**: 0
- **Average sample-level recall**: 68.75%

### Per-Sample Results

#### Sample 028 (Single Character - 二)
- **Status**: OK
- **Target**: 二
- **Source**: 2014年12月N2听力.mp3
- **CTC Evidence**: experiments/round19b-acoustic-region-v2/results.txt
- **Anchor**: Character '二', Frame 8, Time 1740.663s, Probability 0.999833
- **Window**: 1739.663s ~ 1741.663s (2000ms)
- **Regions Detected**: 1pct=4, 3pct=4, 5pct=4
- **Candidates Generated**: 4
- **Positive References**: 3 (all complete, no extra speech)
- **Negative References**: 0
- **Sample-Level Recall**: 100.00%
- **Reference-Level Match Rate**: 100.00%
- **Exported Audio**: 4 WAV files
- **Requires Human Listening**: Yes (all new candidates)

#### Sample 026 (Single Character - 二)
- **Status**: OK
- **Target**: 二
- **Source**: 2016年07月N2听力.mp3
- **CTC Evidence**: experiments/round20-acoustic-span-generalization/sample_026/results.txt
- **Anchor**: Character '二', Frame 40, Time 1768.621s, Probability 0.999775
- **Window**: 1767.810s ~ 1769.270s (1460ms)
- **Regions Detected**: 1pct=5, 3pct=5, 5pct=5
- **Candidates Generated**: 11
- **Positive References**: 4 (complete, no extra speech)
- **Negative References**: 1 (truncated_end)
- **Sample-Level Recall**: 75.00%
- **Reference-Level Match Rate**: 100.00%
- **Exported Audio**: 11 WAV files
- **Requires Human Listening**: Yes (all new candidates)

**Analysis**: 75% recall indicates 3 out of 4 positive references were fully covered by generated candidates. One positive reference was not fully covered (likely boundary issue).

#### Sample 030 (Single Character - 一)
- **Status**: OK
- **Target**: 一
- **Source**: 2015年12月N2听力.mp3
- **CTC Evidence**: experiments/round21-acoustic-span-generalization/sample_030/results.txt
- **Anchor**: Character '一', Frame 34, Time 1909.229s, Probability 0.998897
- **Window**: 1908.540s ~ 1910.020s (1480ms)
- **Regions Detected**: 1pct=6, 3pct=6, 5pct=6
- **Candidates Generated**: 11
- **Positive References**: 2 (complete, no extra speech)
- **Negative References**: 5 (truncated_end, partial_target, etc.)
- **Sample-Level Recall**: 0.00%
- **Reference-Level Match Rate**: 100.00%
- **Exported Audio**: 11 WAV files
- **Requires Human Listening**: Yes (all new candidates)

**Analysis**: 0% recall despite 100% match rate indicates all generated candidates overlap with references, but none fully cover the positive reference spans. This suggests boundary accuracy issues - candidates are close but not precise enough for complete coverage.

#### Sample 103 (Multi-Character - ありがとうございます)
- **Status**: OK
- **Target**: ありがとうございます (10 characters)
- **Source**: 2016年07月N2听力.mp3
- **CTC Evidence**: experiments/round24-multichar-span-recovery/sample_103/results.json (char_alignments)
- **Anchor**: Character 'あ', Frame 19, Time 247.354s, Probability 0.998337 (first of 10 chars)
- **Window**: 246.970s ~ 248.810s (1840ms)
- **Regions Detected**: 1pct=6, 3pct=6, 5pct=6
- **Candidates Generated**: 12
- **Positive References**: 3 (complete, no extra speech)
- **Negative References**: 2 (truncated_both, truncated_start)
- **Sample-Level Recall**: 100.00%
- **Reference-Level Match Rate**: 100.00%
- **Exported Audio**: 12 WAV files
- **Requires Human Listening**: Yes (all new candidates)

**Analysis**: Perfect recall on all 3 positive references. This sample has multi-character CTC evidence with 10 anchors loaded correctly from results.json `char_alignments` field.

#### Sample true_rep_1 (True Repetition Control)
- **Status**: BLOCKED
- **Target**: アンさん (repeated address term)
- **Source**: experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/audio/sample_007.mp3
- **Reason**: No CTC anchor evidence found in evidence paths
- **Evidence Checked**: 
  - experiments/round16-true-repetition-controls/results.json
  - experiments/round17-ctc-true-repetition-validation/results.json
- **Analysis**: These files contain emission data and hypothesis validation, but NOT CTC anchor frames/times/probabilities needed for candidate generation. The true_rep samples lack the acoustic alignment evidence that would allow the candidate generation pipeline to run.

#### Sample true_rep_2 (True Repetition Control)
- **Status**: BLOCKED
- **Target**: 吉田さん (repeated name)
- **Source**: input/source/2015年07月N2听力.mp3 (extracted 801.186s-809.88s)
- **Reason**: No CTC anchor evidence found in evidence paths
- **Evidence Checked**: 
  - experiments/round16-true-repetition-controls/results.json
  - experiments/round17-ctc-true-repetition-validation/results.json
  - experiments/round17-ctc-true-repetition-validation-v2/results.json
- **Analysis**: Same as true_rep_1 - emission data available but no CTC anchor information for candidate generation.

## Critical Fixes from Round 27A

### P0: Recall Metrics Definition ✅

**Previous (Round 27A)**:
```python
if cand_start < gt_end and cand_end > gt_start:
    correct_recalled += 1  # Any overlap counted as "recall"
```

**Fixed (Round 27A-Fix)**:
```python
# Distinguish:
- any_overlap: 1ms overlap counts
- exact_span_match: start/end within 1 sample
- reference_span_coverage: generated fully covers reference
- iou: intersection over union
- additional_duration_ms: extra speech beyond reference
- boundary_metrics: start/end errors in ms and samples
```

**Impact**: Sample 030 now correctly shows 0% sample-level recall (was incorrectly 100% in Round 27A).

### P0: Positive/Negative Reference Classification ✅

**Previous (Round 27A)**: All manifest candidates treated as ground truth.

**Fixed (Round 27A-Fix)**:
```python
def classify_reference(candidate):
    if candidate["span_completeness"] == "complete" and candidate["extra_speech"] == "no":
        return "positive"
    else:
        return "negative"  # truncated, partial, extra_speech
```

**Impact**: 
- Sample 026: 4 positive, 1 negative (was 5 candidates all treated as positive)
- Sample 030: 2 positive, 5 negative (was 7 candidates all treated as positive)
- Sample 103: 3 positive, 2 negative (was 5 candidates all treated as positive)

### P0: Multi-Format CTC Evidence Loader ✅

**Previous (Round 27A)**: Only parsed results.txt format, failed on sample 103.

**Fixed (Round 27A-Fix)**:
- `results.txt`: Round 19B/20/21 format with "CTC Anchor:" section
- `results.json`: Round 22/23 (ctc_anchor) and Round 24 (char_alignments) formats
- `ctc_alignment.csv`: Round 24 CSV format with multi-character anchors
- `ctc_probs.csv`: Fallback peak detection

**Impact**: Sample 103 now loads 10 character anchors from results.json `char_alignments` field.

### P0: Sample ID Hardcoding Removed ✅

**Previous (Round 27A)**:
```python
if "true_rep" in sample_id:
    return BLOCKED  # Sample name-based exclusion
```

**Fixed (Round 27A-Fix)**:
```python
# Generic data structure handling
stage_01 = sample.get("stage_01")
if isinstance(stage_01, list):
    # List format (028, 026, 030, 103)
elif isinstance(stage_01, dict):
    # Dict format with left/right (true_rep_1, true_rep_2)
```

**Impact**: true_rep samples still BLOCKED, but for legitimate reasons (missing CTC evidence), not sample name.

### P0: Real Candidate Audio Export ✅

**Previous (Round 27A)**: `save_candidate_audio` function defined but never called. Audio directory empty.

**Fixed (Round 27A-Fix)**:
```python
# Export from local PCM (already 16kHz, already resampled)
local_start = candidate.start_sample - global_start_sample
local_end = candidate.end_sample_exclusive - global_start_sample
segment = local_pcm[local_start:local_end]

# Validate saved file
validation = {
    "sample_rate": saved_sr,
    "channels": saved_waveform.shape[0],
    "frames": actual_frames,
    "expected_frames": expected_frames,
    "frames_match": actual_frames == expected_frames,
    "duration_ms": duration_ms,
    "sha256": hashlib.sha256(...).hexdigest(),
}
```

**Impact**: 38 WAV files generated with validation metadata.

### P1: Multi-Threshold Region Generation ✅

**Previous (Round 27A)**: Only used 1% threshold regions.

**Fixed (Round 27A-Fix)**:
```python
# Pass all thresholds to generator
all_regions_flat = []
for threshold_regions in all_regions.values():
    all_regions_flat.extend(threshold_regions)

candidates = candidate_generator.generate_candidates(
    local_pcm=local_pcm,
    global_start_sample=window.start_sample,
    regions=all_regions_flat,  # All thresholds
    anchor_samples=anchor_samples,
)
```

**Impact**: Generator internally groups by threshold and processes independently, preserving source_threshold in candidate metadata.

### P1: Benchmark Completeness Verification ✅

**Added**: Comprehensive verification of:
- 6 samples loaded
- 19 WAV records found (from wav_metadata.csv files)
- 18 unique audio SHA256 hashes
- All evidence paths checked
- Missing files reported

**Result**: 
```json
{
  "total_samples": 6,
  "total_wav_records": 19,
  "unique_audio_count": 18,
  "missing_evidence_files": [],
  "issues": []
}
```

## Exported Audio Files

All 38 candidate WAV files exported to `experiments/round27a-fix-acoustic-candidate-benchmark/audio/`:

- **Sample 028**: 4 files (sample_028_candidate_0.wav ~ sample_028_candidate_3.wav)
- **Sample 026**: 11 files (sample_026_candidate_0.wav ~ sample_026_candidate_10.wav)
- **Sample 030**: 11 files (sample_030_candidate_0.wav ~ sample_030_candidate_10.wav)
- **Sample 103**: 12 files (sample_103_candidate_0.wav ~ sample_103_candidate_11.wav)

Each file validated for:
- Sample rate: 16000 Hz
- Channels: 1 (mono)
- Frame count: matches expected duration
- SHA256 checksum saved in benchmark_results.json

## Human Review Requirements

**All 38 exported candidates require human listening verification**:

1. **Boundary Accuracy**: Visual/time metrics cannot verify if candidate audio contains complete pronunciation
2. **Extra Speech Detection**: Candidates may include adjacent speech not visible in PCM
3. **Anchor Coverage**: Whether anchor character is actually present in candidate audio
4. **Naturalness**: Whether candidate sounds like natural speech segment

**Recommended Review Process**:
1. Listen to each candidate WAV file
2. Compare with original audio at specified time range
3. Mark as: "complete", "truncated_start", "truncated_end", "partial", "extra_speech", or "incorrect"
4. Record boundary corrections if needed

## Blocked Samples Analysis

### Why true_rep_1 and true_rep_2 Are BLOCKED

These samples are **true repetition controls** designed to test whether the pipeline can distinguish between:
- A word mentioned once naturally
- A word repeated twice by the same speaker

**Evidence Available**:
- Emission data from wav2vec2 model
- Hypothesis validation (h1 vs h2 text matching)
- Audio window metadata with SHA256

**Evidence Missing**:
- CTC anchor frames/times/probabilities for target characters
- Acoustic region detection results
- Candidate generation metadata

**Conclusion**: The true_rep samples were validated at the **text level** (Round 16/17) but not at the **acoustic candidate generation level**. They lack the CTC alignment evidence needed for the Round 26B candidate generation pipeline.

**Path Forward** (Not in Round 27A-Fix scope):
1. Run CTC forced alignment on true_rep audio windows
2. Extract anchor frames/times for repeat_target characters
3. Generate candidates using same pipeline as other samples
4. Compare candidate quality for first vs second occurrence

## Comparison with Round 27A

| Metric | Round 27A | Round 27A-Fix | Change |
|--------|-----------|---------------|--------|
| Total Samples | 6 | 6 | Same |
| Valid Samples | 3 | 4 | +1 (sample 103 fixed) |
| Blocked Samples | 3 | 2 | -1 (sample 103 unblocked) |
| Average Recall | 100% | 68.75% | -31.25% |
| Sample 028 Recall | 100% | 100% | Same |
| Sample 026 Recall | 100% | 75% | -25% |
| Sample 030 Recall | 100% | 0% | -100% |
| Sample 103 Recall | BLOCKED | 100% | Fixed |
| Exported Audio | 0 files | 38 files | +38 |
| Reference Classification | None | Positive/Negative | Added |
| CTC Evidence Formats | 1 | 4 | +3 |

## Test Coverage

**Round 26B Regression Tests**: 108 tests, all passing ✅

**Round 27A-Fix Tests**: To be added in next iteration (not in current scope per user instructions)

## Limitations and Caveats

1. **No Ground-Truth Validation**: This benchmark evaluates candidate generation against manifest references, but does NOT verify if those references are actually correct pronunciations.

2. **No Extra Speech Detection**: Metrics measure temporal coverage, not whether candidate audio contains only the target word.

3. **No Boundary Precision Ranking**: Candidates are evaluated, but no confidence score or ranking provided.

4. **True Repetition Not Tested**: true_rep samples blocked due to missing evidence, not algorithm failure.

5. **Single Threshold per Candidate**: Each candidate has one source_threshold, but generator processes all thresholds independently.

## File Fingerprints

**Original Round 27A files** (preserved, not modified):
- run_benchmark.py: `f136c5ea4c3d7eee29b5eb9e3868bae1b09b56234e517091e50f02c8a156609c`
- benchmark_results.json: `e55ff8e15cb76a7061641d6f2137bfe879acb3b33c4f23dac163a43a60b125e3`
- SUMMARY.md: `41b25abc037ecf8071d0221e4e5cdd2fd1e1455bb4832f79bc3f2d19239065d1`

**Round 27A-Fix files** (new):
- run_benchmark.py: (see current file)
- benchmark_results.json: (see current file)
- SUMMARY.md: (this file)
- audio/: 38 WAV files

## Conclusion

Round 27A-Fix successfully addresses all P0 issues identified in the external source-level audit:

✅ Recall metrics now distinguish overlap vs coverage vs boundary accuracy  
✅ Positive/negative reference classification implemented  
✅ Multi-format CTC evidence loader supports all historical formats  
✅ Sample ID hardcoding removed - generic data structure handling  
✅ Real candidate audio export with validation  
✅ Multi-threshold region generation using Round 26B API  
✅ Comprehensive benchmark completeness verification  

**Average sample-level recall is 68.75%, not the 100% incorrectly claimed in Round 27A.**

This round provides a valid, reproducible benchmark for acoustic candidate generation. All 38 exported candidates require human listening verification before any production deployment decisions.

**Next Steps** (Not in Round 27A-Fix scope):
1. Human listening review of all 38 candidates
2. Add comprehensive test suite for Round 27A-Fix logic
3. Investigate why sample 030 has 0% sample-level recall despite 100% match rate
4. Run CTC alignment on true_rep samples to unblock them
5. Evaluate whether recall metrics need additional refinement

---

**Status**: Round 27A-Fix COMPLETE  
**Awaiting**: External review  
**Do NOT proceed to Round 27B** until external review passes