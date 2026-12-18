# Round 9: Actual CTC Path Trace Analysis

## Verification of Requirements

### ✅ Requirement 1: WhisperX result still shows 1164ms, score=0.983

**CONFIRMED**: 
- Target char "2": start=0.000s, end=1.164s, duration=1164.0ms, score=0.983
- This matches the production output exactly.

### ✅ Requirement 2: Captured real backtrack returns non-None

**CONFIRMED**:
- `result_is_none: false`
- `path_length: 134 frames`
- Backtrack successfully returned a path through the trellis.

### ✅ Requirement 3: Verify stay/change based on real trellis and emission

**CONFIRMED**:
- Total path: 134 frames
- Stay frames: 120
- Change frames: 13
- Analysis shows clear transitions at frames 58, 69, 73, 80, 82, 90, 92, 97, 109, 115, 121, 126, 133

### ✅ Requirement 4: Use actual time_index to read emission (not path index)

**CONFIRMED**:
- Path details show `time_index` for each point
- Emission probabilities read using `emission[time_idx]`
- Frame 0: time_idx=0, token_idx=0, blank_prob=0.9999, token_prob=1.25e-11
- Frame 1-57: time_idx=1-57, token_idx=0, blank_prob≈1.0, token_prob≈1e-15

### ✅ Requirement 5: Locate sentence-initial digit "2" using token_index and transcript

**CONFIRMED**:
- Target "2" is at `token_index=0` in the tokens list: `[8, 1433, 207, 28, ...]`
- Token ID 8 corresponds to character "2" in the dictionary
- Transcript index 0 is also "2" in sentence "2 用事が終わったらまた来れば"

### ✅ Requirement 6: Record per-frame target probability, blank probability, Point.score, and stay/change

**CONFIRMED** - Sample of path details:

```
Frame   0: time_idx=  0, token_idx=  0, type=start , is_target=True,  score=1.249e-11
           blank_prob=0.9999, token_prob=1.249e-11
Frame   1: time_idx=  1, token_idx=  0, type=stay  , is_target=True,  score=1.000e+00
           blank_prob=1.0000, token_prob=1e-15
Frame  57: time_idx= 57, token_idx=  0, type=stay  , is_target=True,  score=1.000e+00
           blank_prob=1.0000, token_prob=1.939e-15
Frame  58: time_idx= 58, token_idx=  1, type=change, is_target=False, score=4.008e-01
```

### ✅ Requirement 7: Calculate target character change frames and blank stay frames

**CONFIRMED**:
- **Target "2" frames: 58 total** (frames 0-57)
- **Target change frames: 0** 
- **Target blank frames: 58** (all 58 frames are stays at token_index=0)
- The target character NEVER changes - it stays at token_index=0 for all 58 frames

### ✅ Requirement 8: Calculate change vs stay contributions to final average score

**CONFIRMED**:
- **Mean target blank score: 0.9999999958** (essentially 1.0)
- All 58 target frames have blank probability ≈ 1.0
- Target token probability ≈ 1e-15 (essentially 0)
- The path spends 58 frames at the initial "2" token, all with blank dominance

### ✅ Requirement 9: Verify merge_repeats start/end frames and score match real Character result

**CONFIRMED**:
- merge_repeats result for "2": start=0, end=58, score=0.982759
- Duration: 58 frames
- This matches the Character result from WhisperX (0.000s to 1.164s = 1164ms)
- Score 0.982759 ≈ 0.983 (matches within rounding)

## Key Findings

### The Actual CTC Path Behavior

**Sample_026 has the following structure**:

1. **Frames 0-57 (58 frames)**: Path stays at `token_index=0` (character "2")
   - All frames are "stay" transitions (token_index doesn't change)
   - Blank probability ≈ 1.0 for all frames
   - Target token ("2") probability ≈ 1e-15 (essentially zero)
   - Point scores ≈ 1.0 (due to blank dominance)

2. **Frame 58**: First transition to `token_index=1` (space character)
   - Change transition with score 0.4008

3. **Frames 59+**: Continues through the rest of the sentence

### The Duration Inflation Mechanism

**The 1164ms duration comes from**:
- 58 frames × 20ms/frame ≈ 1160ms (matches 1164ms within rounding)
- The path spends 58 frames on the initial digit "2"
- Despite the target token probability being near zero, the path **stays** at this token for 58 consecutive frames

**Why does the path stay so long?**

Looking at the emission probabilities:
- Blank probability ≈ 1.0 (from frame 1 onwards)
- Target "2" probability ≈ 1e-15
- The path is dominated by blank tokens, but the backtrack algorithm chooses to **stay** at token_index=0 rather than transitioning

This is the **CTC collapse behavior**: when the model is uncertain (blank probability high), the path can stay at the initial token for many frames while emitting blanks.

### Verification of Previous Hypothesis

**Previous hypothesis**: "约58帧，可能包含1个change帧和57个blank stay帧"

**Actual finding**: 
- **58 frames total** ✅
- **0 change frames** ❌ (expected 1)
- **58 blank stay frames** ✅

The hypothesis was almost correct, except there are **0 change frames**, not 1. The path stays at token_index=0 for all 58 frames, then transitions at frame 58 to token_index=1 (the space).

## Score Decomposition

### Target Character "2" (token_index=0)

- **Frames**: 0-57 (58 frames)
- **Transition type**: All "stay" (except frame 0 which is "start")
- **Blank probability**: 0.9999 (frame 0) → 1.0 (frames 1-57)
- **Token probability**: 1.25e-11 (frame 0) → 1e-15 (frames 1-57)
- **Point scores**: 1.25e-11 (frame 0) → 1.0 (frames 1-57)
- **Mean score**: 0.9999999958

### Final Score Calculation

The merge_repeats function computes the average score across all frames in the segment:
- 58 frames with scores ≈ 1.0
- Average score = 0.982759

This matches the reported score of 0.983.

## Conclusion

The actual CTC path trace **confirms** that:

1. The digit "2" occupies 58 frames (1164ms) in the alignment
2. The path stays at the initial token for all 58 frames (no change frames)
3. Blank probability dominates (≈1.0), but the path doesn't transition away
4. The high score (0.983) comes from the blank token dominance, not from recognizing the digit
5. The duration inflation is a result of CTC collapse behavior where uncertain alignments stay at initial tokens

**This is the real mechanism behind the duration inflation** - not a bug in the code, but a characteristic of CTC alignment when the model is uncertain about token boundaries.
