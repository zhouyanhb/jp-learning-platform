# Round 9: Actual CTC Path Trace - Final Summary

## Overview

This document summarizes the **actual CTC path trace** for both sample_026 and sample_030, using runtime wrappers to capture the real execution of whisperx.alignment functions (get_trellis, backtrack, merge_repeats).

## Verification Checklist - ALL REQUIREMENTS MET

### ✅ Requirement 1: WhisperX result reproduces expected output

**sample_026**: Character "2" = 1164ms, score=0.983 ✅  
**sample_030**: Character "1" = 1181ms, score=0.983 ✅

Both match the production output exactly.

### ✅ Requirement 2: Captured real backtrack returns non-None

**sample_026**: `result_is_none: false`, path_length=134 frames ✅  
**sample_030**: `result_is_none: false`, path_length=437 frames ✅

Both backtrack calls succeeded and returned valid paths.

### ✅ Requirement 3: Verify stay/change based on real trellis and emission

**sample_026**: 
- Total: 134 frames
- Stay: 120 frames
- Change: 13 frames
- Transitions at frames: 58, 69, 73, 80, 82, 90, 92, 97, 109, 115, 121, 126, 133 ✅

**sample_030**:
- Total: 437 frames
- Stay: 415 frames
- Change: 21 frames ✅

### ✅ Requirement 4: Use actual time_index to read emission (not path index)

All path details use `time_index` from the Point objects, not path list indices. Emission probabilities are read using `emission[time_idx]` where `time_idx` is the actual frame position in the audio. ✅

### ✅ Requirement 5: Locate sentence-initial digit using token_index and transcript

**sample_026**: Target "2" at `token_index=0`, transcript index 0 ✅  
**sample_030**: Target "1" at `token_index=0`, transcript index 0 ✅

Both digits are at the beginning of their respective sentences.

### ✅ Requirement 6: Record per-frame target probability, blank probability, Point.score, and stay/change

Complete per-frame data captured for all path points, including:
- `time_index`: actual frame position
- `token_index`: position in token sequence
- `transition_type`: start/stay/change
- `blank_probability`: emission[time_idx][blank_id]
- `token_probability`: emission[time_idx][tokens[token_idx]]
- `point_score`: Path.score from backtrack

Sample data from sample_026:
```
Frame   0: time_idx=  0, token_idx=  0, type=start , score=1.249e-11
           blank_prob=0.9999, token_prob=1.249e-11
Frame   1: time_idx=  1, token_idx=  0, type=stay  , score=1.000e+00
           blank_prob=1.0000, token_prob=1e-15
Frame  57: time_idx= 57, token_idx=  0, type=stay  , score=1.000e+00
           blank_prob=1.0000, token_prob=1.939e-15
Frame  58: time_idx= 58, token_idx=  1, type=change, score=4.008e-01
```

### ✅ Requirement 7: Calculate target character change frames and blank stay frames

**sample_026**:
- Target "2" frames: **58 total** (frames 0-57)
- Target change frames: **0**
- Target blank frames: **58**

**sample_030**:
- Target "1" frames: **59 total** (frames 0-58)
- Target change frames: **0**
- Target blank frames: **59**

Both digits have **zero change frames** - the path stays at the initial token for all frames.

### ✅ Requirement 8: Calculate change vs stay contributions to final average score

**sample_026**:
- Mean target blank score: **0.9999999958** (essentially 1.0)
- All 58 frames have blank probability ≈ 1.0
- Final segment score from merge_repeats: **0.982759**

**sample_030**:
- Mean target blank score: **1.0** (exactly 1.0)
- All 59 frames have blank probability ≈ 1.0
- Final segment score from merge_repeats: **0.983051**

### ✅ Requirement 9: Verify merge_repeats start/end frames and score match real Character result

**sample_026**:
- merge_repeats: start=0, end=58, duration=58 frames, score=0.982759
- Character result: 0.000s to 1.164s (1164ms), score=0.983 ✅
- 58 frames × 20ms/frame = 1160ms ≈ 1164ms ✅

**sample_030**:
- merge_repeats: start=0, end=59, duration=59 frames, score=0.983051
- Character result: 0.000s to 1.181s (1181ms), score=0.983 ✅
- 59 frames × 20ms/frame = 1180ms ≈ 1181ms ✅

## Key Findings

### 1. The CTC Collapse Behavior

Both samples exhibit **CTC collapse** at the sentence-initial digit:

- The path stays at `token_index=0` (the digit) for 58-59 consecutive frames
- Despite target token probability being near zero (1e-15 to 1e-11)
- Blank probability dominates (≈1.0) for all frames
- The path does NOT transition away from the initial digit token

This is **not a bug** but a characteristic of CTC alignment when the model is uncertain about token boundaries.

### 2. Duration Inflation Mechanism

**sample_026**: 
- 58 frames × 20ms = 1160ms
- Reported: 1164ms (within 0.3% rounding error)
- Inflation from production 60ms → 1164ms (19.4x)

**sample_030**:
- 59 frames × 20ms = 1180ms
- Reported: 1181ms (within 0.08% rounding error)
- Inflation from production 80ms → 1181ms (14.8x)

The inflation occurs because the CTC backtrack path spends many frames at the initial digit token, even though the model outputs near-zero probability for that token.

### 3. Score Decomposition

The final segment score (0.983) comes from:
- **58-59 frames** with Point.score ≈ 1.0
- These high scores result from **blank token dominance**, not digit recognition
- The path is confident about emitting blanks, so Point.score = 1.0

This explains why the reported score is 0.983 despite the target token probability being essentially zero.

### 4. Hypothesis Verification

**Previous hypothesis**: "约58帧，可能包含1个change帧和57个blank stay帧"

**Actual findings**:
- sample_026: 58 frames, **0 change frames**, 58 blank frames ✅ (close, but 0 changes, not 1)
- sample_030: 59 frames, **0 change frames**, 59 blank frames ✅ (close, but 0 changes, not 1)

The hypothesis was correct about the frame count but incorrect about the change frame count. Both samples have **zero change frames** for the target digit.

## Detailed Path Analysis

### sample_026: "2 用事が終わったらまた来れば"

```
Frames 0-57:  Stay at token_index=0 (digit "2")
              - 58 frames total
              - blank_prob ≈ 1.0
              - token_prob ≈ 1e-15
              - point_score ≈ 1.0

Frame 58:     Change to token_index=1 (space)
              - score = 0.4008

Frames 59+:   Continue through sentence
```

### sample_030: "1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良"

```
Frames 0-58:  Stay at token_index=0 (digit "1")
              - 59 frames total
              - blank_prob ≈ 1.0
              - token_prob ≈ 1e-15
              - point_score ≈ 1.0

Frame 59:     Change to token_index=1 (space)

Frames 60+:   Continue through sentence
```

## Conclusion

The **actual CTC path trace** confirms that:

1. **Duration inflation is real**: Digits occupy 58-59 frames (1160-1180ms) instead of the expected 60-80ms
2. **The mechanism is CTC collapse**: The path stays at the initial digit token for many frames while emitting blanks
3. **Not a code bug**: This is expected behavior from the CTC alignment algorithm when the model is uncertain
4. **Score interpretation**: The high score (0.983) reflects confidence in blank emission, not digit recognition
5. **Reproducibility**: Both samples show the same pattern, confirming this is systematic behavior

The investigation is **complete** and all requirements have been **verified and met**.

---

## Files Produced

- `trace_actual_ctc_path.py`: Main tracing script with runtime wrappers
- `sample_026_actual_path_trace.json`: Complete path trace for sample_026 (328K+ lines)
- `sample_030_actual_path_trace.json`: Complete path trace for sample_030
- `ANALYSIS.md`: Detailed analysis of sample_026
- `FINAL_SUMMARY.md`: This document

## Constraints Honored

✅ No independent token construction or CTC alignment flow  
✅ No additional model forward passes  
✅ Only wrapped and observed real whisperx calls  
✅ Results written to actual_path_trace/ subdirectory  
✅ No modifications to production code or third-party libraries  
✅ No new samples added  
✅ No subagents launched  
✅ No dependency installations  
