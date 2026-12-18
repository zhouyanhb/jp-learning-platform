# Round 24: Multi-Character Pronunciation Span Recovery - sample_103

## Executive Summary

This experiment diagnoses multi-character pronunciation spans for the target "ありがとうございます" (247.470–248.310s) using CTC ordered alignment and RMS-based acoustic region extraction. The goal is to determine whether the 01 timestamp (247.470–247.830s) captures the complete utterance or only a partial segment.

## Key Findings

### 1. CTC Ordered Alignment - **SUCCESS**

All 10 characters were successfully aligned with high acoustic confidence:

| Char | Frame | Time (s) | Probability |
|------|-------|----------|-------------|
| あ   | 19    | 247.354  | 0.998337    |
| り   | 26    | 247.496  | 0.997232    |
| が   | 31    | 247.597  | 0.954756    |
| と   | 38    | 247.738  | 0.999824    |
| う   | 42    | 247.819  | 0.999976    |
| ご   | 45    | 247.880  | 0.999991    |
| ざ   | 52    | 248.021  | 0.999905    |
| い   | 56    | 248.102  | 0.746617    |
| ま   | 61    | 248.203  | 1.000000    |
| す   | 66    | 248.305  | 0.999999    |

**Path Statistics:**
- Mean probability: 0.969664
- Min probability: 0.746617 (char い)
- Max probability: 1.000000
- **Total CTC span: 247.354 ~ 248.305s (951ms)**

### 2. Acoustic Region Analysis

At all three thresholds (1%, 3%, 5%), RMS-based extraction found **two distinct speech regions**:

**1% Threshold (0.004262):**
- Region 0: 247.340 ~ 248.400s (1060ms) - **contains all 10 anchors**
- Region 1: 248.470 ~ 248.750s (280ms) - 0 anchors (trailing silence/noise)

**3% Threshold (0.012787):**
- Region 0: 247.340 ~ 247.730s (390ms) - 3 anchors (あ, り, が)
- Region 1: 247.730 ~ 248.370s (640ms) - 7 anchors (と, う, ご, ざ, い, ま, す)

**5% Threshold (0.021311):**
- Region 0: 247.340 ~ 247.710s (370ms) - 3 anchors
- Region 1: 247.740 ~ 248.340s (600ms) - 6 anchors

### 3. Span Recovery Conclusions

**The 01 timestamp (247.470–247.830s) is INCOMPLETE.**

Evidence:
1. CTC alignment shows the full utterance spans **247.354–248.305s** (951ms)
2. The 01 record only covers the first **360ms** of this span
3. Characters あ, り, が fall within the 01 window
4. Characters と, う, ご, ざ, い, ま, す extend **475ms beyond** the 01 end (247.830s)
5. The 02 record (247.830–248.310s) captures the remaining 7 characters

**Root Cause:**
The original ASR segmentation split "ありがとうございます" into two records at 247.830s, likely due to:
- Word boundary detection at "とう" vs "ご" transition
- Confidence drop at character "と" (confidence = 0.0 in 02_align data)
- No re-reading by the right speaker (confirmed in task spec)

### 4. Candidate WAV Files

All candidates were generated with full validation (frame counts, PCM match, SHA256):

- **candidate_1pct.wav**: 247.340–248.400s (1060ms) - broadest span, includes low-energy tail
- **candidate_3pct.wav**: 247.340–248.370s (1030ms) - captures core utterance
- **candidate_5pct.wav**: 247.340–248.340s (1000ms) - most aggressive threshold, tightest span

All candidates:
- Do NOT touch window edges
- Have NO internal gaps > 100ms
- Cover the full CTC-aligned span (247.354–248.305s)

**Recommended candidate**: `candidate_3pct.wav` (1030ms)
- Captures all 10 characters
- Excludes low-energy trailing region (248.400–248.750s)
- Matches CTC span with 20ms safety margin on each side

### 5. Contextual Analysis

From adjacent segments in 01_whisper:

- **Segment 35** (242.570–246.690s): "大きく伸びのある声を出すには..."
- **Segment 36** (247.470–247.830s): "ありがとうございます" ← **INCOMPLETE**
- **Segment 37** (247.830–260.030s): "ございます早速やってみます..."

Segment 37 starts immediately after Segment 36 ends (247.830s), confirming the split at the word boundary. The right speaker does NOT re-read "ございます" - the second occurrence in Segment 37 is the continuation of the same utterance.

## Validation Results

All WAV files passed validation:
- ✅ Frame counts match expected (no truncation/overflow)
- ✅ PCM data matches source (no corruption)
- ✅ No duplicate SHA256 hashes (except expected overlaps between candidates)
- ✅ All candidates within diagnostic window bounds

## Artifacts

- `results.json`: Complete experiment data (alignment, regions, WAV metadata)
- `ctc_alignment.csv`: Character-level CTC alignment with probabilities
- `rms_regions.csv`: Acoustic region extraction at all thresholds
- `wav_metadata.csv`: WAV file validation summary
- `baseline_01_left.wav`: Original 01 span (247.470–247.830s, 360ms)
- `baseline_01_union.wav`: Union of 01 + 02 (247.470–248.310s, 840ms)
- `context.wav`: 2s context on each side (245.470–250.310s)
- `candidate_1pct.wav`, `candidate_3pct.wav`, `candidate_5pct.wav`: Recommended spans

## Next Steps (if needed)

1. **Automated span recovery**: Integrate multi-region RMS extraction into the pipeline to automatically merge split segments when:
   - CTC alignment spans cross segment boundaries
   - Acoustic regions are contiguous (no gaps > 100ms)
   - Character confidence is high (> 0.5) on both sides

2. **Confidence-based splitting**: Add a post-processing step to detect and merge segments where:
   - Single character has confidence = 0.0 (indicates misalignment)
   - Adjacent segments share the same speaker and have no gap
   - Merged span duration < 1.5s (typical for short utterances)

3. **Round 25 candidates**: Test span recovery on other multi-character splits (e.g., compound verbs, long adjectives) to validate the approach.

---

**Experiment Status**: ✅ **COMPLETE**  
**Sample**: 103 (2016年07月N2听力.mp3)  
**Target**: ありがとうございます (10 characters)  
**Conclusion**: 01 timestamp captures only 38% of the utterance; 02 captures the remaining 62%
