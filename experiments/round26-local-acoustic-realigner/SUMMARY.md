# Round 26A: Local Acoustic Realigner - Core Algorithm Prototype

## Overview
Implemented two pure algorithm modules for CTC-based forced alignment without dependencies on sample_id, exam year, specific Japanese words, known time ranges, or human annotations.

## Implemented Modules

### 1. `ctc_log_probability(log_probs, target_ids, blank_id)`
- Standard CTC sequence scoring using `torch.nn.functional.ctc_loss`
- Supports empty target sequences (returns sum of blank log probabilities)
- Strict validation: dimension checks, token ID ranges, blank ID validation, NaN/inf checks, integer type checks
- Returns `-inf` for impossible alignments
- Handles zero-frame input correctly (empty target returns 0.0, non-empty returns -inf)
- Uses `reduction="none"` and `zero_infinity=False`

### 2. `ctc_viterbi_align(log_probs, target_ids, blank_id)`
- True CTC Viterbi constrained alignment using dynamic programming
- Extended state sequence: `blank, token1, blank, token2, blank, ...`
- Allowed transitions:
  - Stay at current state
  - Advance one state
  - Advance two states (only when current token differs from token two states back)
- **Minimum frames formula**: `len(target_ids) + count_of_adjacent_same_pairs`
  - Only adjacent identical tokens require blank separation
  - Example: [A, B, C] needs 3 frames, [A, A, B] needs 4 frames (AA requires blank)
- Returns `AlignmentResult` with:
  - `valid`: alignment success flag
  - `path_log_probability`: best path score
  - `frame_token_ids`: token at each frame
  - `frame_state_indices`: extended state at each frame (all 0 for empty target)
  - `target_alignments`: per-character alignment with start/end/peak frames
  - `failure_reason`: diagnostic when alignment fails
- Handles edge cases:
  - Empty target: returns valid with all frame_state_indices=0, or invalid if blank probability is -inf
  - Zero frames: returns valid for empty target (prob=0.0), invalid for non-empty target
  - NaN/inf inputs: raises ValueError with clear message

### 3. `CompetitiveCTCScorer`
- Scores multiple text hypotheses against the same emission
- No human labels used to determine winner
- Methods:
  - `score_hypotheses()`: score all hypotheses
  - `select_best_hypothesis()`: return best hypothesis index and score
    - Returns `(None, -inf)` if all hypotheses are unreachable
    - Returns `(None, best_score)` if multiple hypotheses tie for best score (ambiguous)
    - Returns `(best_idx, best_score)` for unique winner

## Test Coverage (36 tests, all passing)

### CTC Log Probability Tests (8)
1. ✅ Single character alignment (finite probability)
2. ✅ Multiple character ordered alignment
3. ✅ Consecutive repeated characters need blank separator
4. ✅ Repeated chars in 2 frames is impossible (returns -inf)
5. ✅ Empty target sequence
6. ✅ Invalid token ID raises ValueError
7. ✅ Target containing blank ID raises ValueError
8. ✅ Greedy decode mismatch but valid CTC path exists

### CTC Viterbi Alignment Tests (10)
1. ✅ Single character alignment
2. ✅ Multiple character ordered alignment
3. ✅ Consecutive repeated chars with blank separator
4. ✅ Repeated chars in 2 frames impossible (returns invalid)
5. ✅ Empty target sequence
6. ✅ Invalid token ID raises ValueError
7. ✅ Target containing blank ID raises ValueError
8. ✅ Multiple competitive alignment paths
9. ✅ Correct CTC collapse (merge adjacent, remove blanks)
10. ✅ Viterbi path score ≤ total CTC probability
11. ✅ Exhaustive path enumeration matches Viterbi score

### Competitive Scorer Tests (5)
1. ✅ Score multiple hypotheses
2. ✅ Select best hypothesis
3. ✅ Empty hypotheses list raises error
4. ✅ All unreachable hypotheses return no winner (None, -inf)
5. ✅ Tied hypotheses return ambiguous result (None, best_score)

### New Validation and Edge Cases Tests (10)
1. ✅ AB in 2 frames succeeds
2. ✅ ABC in 3 frames succeeds
3. ✅ AAB in 4 frames succeeds (AA needs blank)
4. ✅ AA in 2 frames fails (too short)
5. ✅ Empty target frame_state_indices all 0
6. ✅ Empty target with all blank -inf is invalid
7. ✅ NaN input raises ValueError
8. ✅ Non-integer token ID raises ValueError
9. ✅ Zero frame input with empty target returns empty path
10. ✅ Zero frame input with non-empty target returns invalid

### Enhanced Exhaustive Enumeration Tests (2)
1. ✅ 2-token vocabulary: exhaustive enumeration for T=1..5, various targets
2. ✅ 3-token vocabulary with different blank ID: exhaustive enumeration for T=2..4

## Key Implementation Details

### Viterbi Algorithm
- **Minimum frames**: `len(target) + count_of_adjacent_same_pairs`
  - [A, B, C] → 3 + 0 = 3 frames minimum
  - [A, A, B] → 3 + 1 = 4 frames minimum (AA pair requires blank)
  - [A, A, A] → 3 + 2 = 5 frames minimum (two AA pairs require blanks)
- **State transitions**: Skip-two transition only allowed when tokens differ
- **Backtracking**: Recovers optimal path via backpointer matrix
- **Final states**: Accepts last token state or final blank state

### CTC Collapse
Correct implementation: merge adjacent identical tokens first, then remove blanks.

### Validation
- Input dimension checks ([T, V] for log_probs)
- Token ID range validation [0, V)
- Blank ID validation
- **New**: NaN detection in log_probs
- **New**: Integer type checking for token IDs and blank ID
- **New**: Zero-frame input handling
- Empty target handling
- Impossible alignment detection

### Competitive Scorer Logic
- All scores -inf → return (None, -inf)
- Multiple hypotheses with max score → return (None, max_score)
- Single hypothesis with max score → return (idx, max_score)

## Usage Notes
- Pure algorithm code, no speech model dependencies
- No sample-specific logic or hardcoded values
- Suitable for production pipeline integration after validation
- Located in experiments/ directory (not production code)

## Test Execution
```bash
cd experiments/round26-local-acoustic-realigner
python -m pytest test_ctc_core.py -v
```

**Result**: 36/36 tests passing ✅
