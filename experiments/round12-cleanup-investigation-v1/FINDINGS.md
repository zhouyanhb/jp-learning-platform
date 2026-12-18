# Round 12: Repeated-Text Cleanup Investigation

**Date**: 2026-12-13  
**Objective**: Investigate why sample_026 and sample_030 were/were not cleaned by stages 04a/04b, and whether the current architecture can support a generic fix.

---

## Task 1: Production Implementation Analysis

### Stage Registration and Execution Flow

**Stage 04a (overlap-text-cleanup)**:
- **Stage class**: `OverlapTextCleanupStage` at `src/jp_learning_platform/workflow/overlap_text_cleanup_stage.py:67-102`
- **Cleaner implementation**: `AuditableOverlapTextCleaner` at `src/jp_learning_platform/infrastructure/overlap_text_cleaner.py:21-401`
- **Execution entry**: `run(context: PipelineContext) -> StageResult` (line 75)
- **Call chain**: 
  1. Constructs `OverlapTextCleanupRequest` from context (line 78-83)
  2. Calls `cleaner.clean(request)` (line 84)
  3. `AuditableOverlapTextCleaner.clean()` iterates adjacent segment pairs (line 33-42)
  4. For each pair, calls `_clean_pair(previous, current)` (line 37)
  5. `_clean_pair` extracts boundary sentences and calls `_proven_prefix()` (line 54-62)

**Stage 04b (repeated-text-cleanup)**:
- **Stage class**: `RepeatedTextCleanupStage` at `src/jp_learning_platform/workflow/repeated_text_cleanup_stage.py:48-74`
- **Cleaner implementation**: `AuditableRepeatedTextCleaner` at `src/jp_learning_platform/infrastructure/repeated_text_cleaner.py:21-212`
- **Execution entry**: `run(context: PipelineContext) -> StageResult` (line 52)
- **Call chain**:
  1. Constructs `RepeatedTextCleanupRequest` from context (line 53-57)
  2. Calls `cleaner.clean(request)` (line 53)
  3. `AuditableRepeatedTextCleaner.clean()` iterates segments and sentences (line 39-46)
  4. For each sentence, calls `_clean_sentence()` (line 42-44)
  5. `_clean_sentence` uses cursor-based walk and calls `_longest_repeated_sequence()` (line 72-79)

### Input/Output Data Structures

**04a Request/Decision**:
- **Input**: `OverlapTextCleanupRequest(source_path, working_directory, run_id, segments: tuple[Segment, ...])`
- **Output**: `OverlapTextCleanup(source_path, segments, decisions: tuple[OverlapTextCleanupDecision, ...])`
- **Decision fields**: `previous_segment_position`, `segment_position`, `original_text`, `deleted_text`, `deletion_start`, `deletion_end`, `deleted_time_range`, `time_overlap_seconds`, `boundary_gap_seconds`, `reason`, `evidence`, `transferred_punctuation_text`, `transferred_word_indexes`, `transferred_time_range`

**04b Request/Decision**:
- **Input**: `RepeatedTextCleanupRequest(source_path, segments: tuple[Segment, ...])`
- **Output**: `RepeatedTextCleanup(source_path, segments, decisions: tuple[RepeatedTextCleanupDecision, ...])`
- **Decision fields**: `segment_position`, `sentence_index`, `original_text`, `deleted_text`, `deletion_start`, `deletion_end`, `deleted_word_indexes`, `retained_time_range`, `deleted_time_range`, `repetition_gap_seconds`, `reason`

### Duplicate Candidate Generation Conditions

**04a (Cross-Segment Overlap Detection)**:
The `_proven_prefix()` function (lines 140-207) tries 5 strategies in priority order:

1. **`exact_boundary_text_with_aligned_time_overlap`** (line 159-163):
   - Left sentence text ends with the prefix text
   - Every word in the prefix overlaps in time with the left sentence's time range
   - **No gap requirement** — requires positive time overlap

2. **`exact_boundary_text_with_contiguous_anomalous_alignment`** (line 165-178):
   - Prefix text matches left boundary
   - Gap is 0–0.1s (`max_contiguous_gap_seconds`)
   - At least one word has anomalously long duration (>1.5s per character)

3. **`exact_boundary_words_with_contiguous_timing`** (line 180-184):
   - Prefix text matches
   - Gap is 0–0.1s
   - **No anomaly requirement**

4. **`single_character_boundary_echo_with_repaired_morphology`** (line 186-195):
   - Single character only
   - Gap 0–0.25s (`max_single_character_gap_seconds`)
   - Deletion exposes an independent morpheme
   - **Requires morphological analyzer**

5. **`single_character_boundary_echo_with_morphological_evidence`** (line 197-205):
   - Single character only
   - Gap 0–0.25s
   - Both sides are matching function morphemes (助詞/助動詞/接続詞)
   - Right character is an independent morpheme
   - **Requires morphological analyzer**

**Critical constraint**: All strategies require `len(prefix) >= minimum` (default `min_duplicate_characters=2`), checked at line 154.

**04b (Intra-Sentence Repetition Detection)**:
The `_longest_repeated_sequence()` function (lines 140-183) searches for repeated word sequences:

1. **Outlier guard** (line 149-150): If the word before the candidate has anomalously long duration (median-based), return 0 (no deletion)

2. **Search** (lines 151-182): For `size` from `limit` down to 1:
   - Split words into `left` and `right` halves
   - **Text identity check** (line 154-157): Must match exactly after NFKC normalization
   - **Minimum character threshold** (line 158-159): `len(_words_text(left)) < minimum_characters` → skip
   - **Morphological filter** (lines 161-164): If analyzer is present and combined text analyzes as a single morpheme, skip (prevents deleting "いっぱい")
   - **Reciprocal greeting allowlist** (lines 168-175): Skip common acknowledgements
   - **Acoustic identity check** (lines 180-181): **Critical** — `if not all(a.time_range == b.time_range for a, b in zip(left, right)): continue`
     - **Only deletes when duplicate words have exactly identical time ranges** (same audio samples)
     - Text identity and proximity alone are insufficient

### Cross-Segment vs Cross-Sentence Capability

**04a**: **Cross-segment only**
- Operates on adjacent segment pairs (line 33-42)
- Compares last sentence of previous segment with first sentence of current segment (line 49-50)
- Cannot merge or delete across non-adjacent segments

**04b**: **Intra-sentence only**
- Operates within a single sentence's word list (line 65-117)
- Uses cursor-based walk to find repeated sequences (line 71-117)
- Cannot detect repetitions across sentence boundaries
- Cannot detect repetitions across segment boundaries

### Text Similarity Criteria

**Both cleaners**: Exact text match after NFKC normalization and whitespace stripping
- 04a: `left_text.endswith(prefix)` at line 154
- 04b: `tuple(_word_text(word) for word in left) != tuple(...)` at line 154-157

**No fuzzy matching, no edit distance, no phonetic similarity** — all comparisons are exact string matches.

### Time Overlap, Gap, and Confidence Conditions

**04a**:
- Strategy 1: Requires positive time overlap (`_overlap_seconds() > 0`)
- Strategies 2-3: Gap must be 0–0.1s
- Strategies 4-5: Gap must be 0–0.25s (single-character only)
- **No confidence field used** — `Word.score` is not consulted

**04b**:
- **Requires exact identical time ranges** for all duplicate word pairs (line 180-181)
- Gap is computed but not used for gating (line 107-111)
- **No confidence field used**

### Time-Range Handling After Deletion/Merge

**04a**:
- Deleted words are removed from the right segment (line 66, 75)
- Punctuation words are transferred to the previous segment (line 72-74, 102-106)
- Right segment's time range is updated to start from the first remaining word (line 91-94)
- Decision records the `deleted_time_range` and `time_overlap_seconds`

**04b**:
- Deleted words are removed from the sentence's word list (line 115-116)
- Sentence's time range is **preserved unchanged** (line 131)
- Decision records `retained_time_range` and `deleted_time_range`
- `asr_boundary_word_indexes` are reconstructed by mapping surviving original indices (line 122-127)

### Existing Guard Conditions

**04a guards**:
1. Never deletes an entire segment (line 63: `prefix_count == len(right.words)` returns None)
2. Never transfers punctuation if it would empty the segment (line 70-71)
3. Requires exact text match (no fuzzy matching)
4. Single-character deletion requires morphological evidence (strategies 4-5)

**04b guards**:
1. Outlier guard prevents deletion after long pauses (line 149-150, 186-201)
2. Morphological filter prevents deleting lexicalized reduplication (line 161-164)
3. Reciprocal greeting allowlist (line 168-175)
4. **Acoustic identity check** requires exact identical time ranges (line 180-181) — this is the most conservative guard

### Existing Tests and Coverage

**04a tests** (`tests/test_overlap_text_cleaner.py`, 318 lines, 12 tests):
- ✅ Exact boundary text with time overlap
- ✅ Contiguous timing without anomaly
- ✅ Anomalous alignment detection
- ✅ Single-character echo with morphological evidence
- ✅ Morphology repair detection
- ✅ Punctuation transfer
- ✅ Safety guards (no empty segments, no full segment deletion)
- ❌ **No tests for single-character cross-segment duplicates without morphological analyzer**
- ❌ **No tests for digit repetitions (e.g., "1" or "2")**

**04b tests** (`tests/test_repeated_text_cleaner.py`, 154 lines, 8 tests):
- ✅ Adjacent aligned sequence with identical time ranges
- ✅ Misaligned long pause preservation
- ✅ Delayed repetition preservation
- ✅ Single-character threshold
- ✅ Lexicalized reduplication preservation
- ✅ Reciprocal greeting preservation
- ✅ Real repeated speech with Sudachi
- ❌ **No tests for cross-segment scenarios**
- ❌ **No tests for numbering sequences (e.g., "1 2 3 4")**

---

## Task 2: Historical Artifact Analysis

### Sample 030 (2015年12月N2听力)

**Location**: `output/jlpt-n2/.work/20261113_105032_585579/2015年12月N2听力/`

**Stage 01 (Whisper) Input**:
- Segment 331: `1` (time: 1909.229–1909.251)
- Segment 332: `1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良` (time: 1909.440–1918.190)
  - First word: `1` (time: 1909.440–1910.621)

**Stage 04a (overlap-text-cleanup)**:
- **Decisions**: 0
- **Status**: Succeeded but no cleanup occurred

**Stage 04b (repeated-text-cleanup)**:
- **Decisions**: 3
- **Status**: Succeeded
- **Relevant decision**: None involve the digit "1"

**Analysis**: 
The two "1" values are in **different segments** (331 and 332), with a **gap of 0.189 seconds**.

**Why 04a did not clean this**:
1. The duplicate is a **single character** ("1")
2. `min_duplicate_characters=2` (default) rejects single-character candidates at line 154
3. Strategies 4-5 (single-character echo) require morphological analyzer and specific morpheme conditions
4. Even if morphological analyzer were present, the gap is 0.189s which is within the 0.25s window, but the morphological conditions (function morphemes, independent morpheme) would not be met for a digit

**Why 04b did not clean this**:
1. The duplicates are in **different segments**, not within the same sentence
2. 04b only operates **intra-sentence** (within a single sentence's word list)
3. Even if they were in the same sentence, 04b requires **exact identical time ranges** (line 180-181), but segment 331's "1" (1909.229–1909.251) and segment 332's "1" (1909.440–1910.621) have different time ranges

**Conclusion**: Sample 030 was **not a candidate** for either 04a or 04b due to architectural limitations:
- 04a: Single-character threshold too high
- 04b: Cross-segment duplicates are out of scope

### Sample 026 (2012年07月N2听力)

**Location**: `output/jlpt-n2/.work/20261113_105032_585579/2012年07月N2听力/`

**Stage 01 (Whisper) Input**:
- Multiple segments containing "2" or "問題2" were found, including:
  - Segment 94: `問題2 問題2ではまず質問を聞いてください` (time: 540.070–546.720)
  - Segment 195: `2` (time: 1369.090–1369.530)
  - Segment 263: `2` (time: 1849.640–1850.000)
  - ... and 11 more standalone "2" segments

**Stage 04a (overlap-text-cleanup)**:
- **Decisions**: 0
- **Status**: Succeeded but no cleanup occurred

**Stage 04b (repeated-text-cleanup)**:
- **Decisions**: 2
- **Relevant decision**: 
  - Segment 94: Deleted "問題2" (deletion_start=3, deletion_end=6, time: 542.494–543.275)
  - Original text: `問題2問題2ではまず質問を聞いてください`
  - Reason: `adjacent_exact_aligned_word_sequence`

**Stage 05 (sentence-boundary-resolution)**:
- **Decisions**: 131
- **Decision reasons**: `terminal_mark` (63), `cross_asr_numbering_body` (31), `independent_predicate_roots` (13), `strong_pause` (7), etc.
- **No "cross_sentence_quantity_unit" decisions found**

**Final Output**:
- **No "22" found** in any subtitle or segment text

**Discrepancy with User's Claim**:
The user stated: "sample_026 (2012年07月N2听力): stage 01 has two duplicate digit '2'; stage 05 merged into '22' via `cross_sentence_quantity_unit`."

However, the artifacts show:
1. No "cross_sentence_quantity_unit" decisions in stage 05
2. No "22" in the final output
3. Stage 04b cleaned an intra-segment repetition ("問題2問題2" → "問題2では...")

**Possible explanations**:
1. The "22" merge occurred in a **different run** (not 20261113_105032_585579)
2. The user's memory is from a **different sample** or **different audio file**
3. The "22" was in a **different part of the pipeline** (not stage 05)
4. The artifacts were **modified after the run** (unlikely given timestamps)

**Recommendation**: Clarify with the user which run and which specific segments/time ranges they are referring to for the "22" merge claim.

---

## Task 3: Minimal Validation Experiment Proposal

### Objective
Determine whether the current architecture can be extended to handle cross-segment single-character duplicates (like sample_030's "1" case) without introducing sample-specific rules or breaking existing protections.

### Proposed Experiment: Replay Stage 04a with Modified Parameters

**Hypothesis**: If we lower `min_duplicate_characters` from 2 to 1 for sample_030's input segments, will the existing `_proven_prefix()` logic correctly identify and clean the cross-segment duplicate?

**Method**:
1. Extract sample_030's stage 04b input segments (from `04b_repeated_text_cleanup.json` context)
2. Create a minimal test harness that:
   - Instantiates `AuditableOverlapTextCleaner(min_duplicate_characters=1, ...)`
   - Calls `cleaner.clean(request)` with the extracted segments
   - Records all decisions and their evidence
3. Compare results with the original 04a run (which had `min_duplicate_characters=2`)

**Expected outcomes**:
- **If decisions are generated**: The architecture can support single-character cross-segment cleanup, but we need to:
  - Understand which strategy fired (1, 2, 3, 4, or 5)
  - Verify the evidence is sound (not just timing)
  - Check if morphological analyzer is required
  - Assess risk of false positives on legitimate numbering sequences
  
- **If no decisions are generated**: The current detection logic has additional guards that prevent single-character cleanup even with lowered threshold, and we need to:
  - Trace which specific guard rejected the candidate
  - Determine if the guard is necessary or can be relaxed
  - Consider whether a new strategy is needed

### Control Cases
To avoid sample-specific rules, the experiment must include:

1. **Normal repeated pronunciation**: Two adjacent segments with identical text and overlapping time ranges (should be cleaned)
2. **Legitimate consecutive numbers**: Two adjacent segments with "1" and "2" (should NOT be cleaned)
3. **Ordinary non-numeric repeated text**: Two adjacent segments with "はい" and "はい" (should be cleaned if timing matches)
4. **Single-character echo with morphological evidence**: Existing test case from `test_overlap_text_cleaner.py` (should continue to work)

### Implementation Notes
- **No new production code**: Use existing `AuditableOverlapTextCleaner` with modified constructor parameters
- **No pipeline re-run**: Only replay stage 04a on historical input data
- **No artifact modification**: Write results to a new experiment directory
- **Audit all decisions**: Record `reason`, `evidence`, `time_overlap_seconds`, `boundary_gap_seconds` for each decision
- **Log rejections**: If the cleaner rejects a candidate, log which guard rejected it (requires adding debug logging or stepping through the code)

### Next Steps After Experiment
1. If experiment shows single-character cleanup is feasible:
   - Design a strategy that requires both timing AND morphological evidence for single-character deletions
   - Add tests for digit sequences (e.g., "1 2 3 4" should not trigger false positives)
   - Propose code changes to production (but do not implement in this round)

2. If experiment shows single-character cleanup is infeasible:
   - Document which guards prevent it
   - Propose alternative approaches (e.g., a new stage, a different detection algorithm)
   - Consider whether sample_030's case should be handled by a different mechanism (e.g., stage 05 numbering resolution)

---

## Summary of Findings

### What Was Done
1. ✅ Traced the complete production implementation of stages 04a and 04b
2. ✅ Documented input/output data structures, detection logic, and guard conditions
3. ✅ Analyzed historical artifacts for sample_030 and sample_026
4. ✅ Identified architectural limitations preventing cross-segment single-character cleanup

### Key Discoveries
1. **04a limitation**: `min_duplicate_characters=2` prevents single-character cross-segment cleanup
2. **04b limitation**: Only operates intra-sentence, cannot detect cross-segment duplicates
3. **Sample 030**: Two "1" values in different segments (331 and 332) with 0.189s gap — not cleaned due to single-character threshold
4. **Sample 026**: Discrepancy between user's claim ("22" merge via `cross_sentence_quantity_unit`) and artifacts (no such decision found)

### Current Architecture Capabilities
- ✅ Cross-segment overlap detection (04a) with multiple strategies
- ✅ Intra-sentence repetition detection (04b) with acoustic identity check
- ✅ Morphological guards for single-character deletions
- ✅ Conservative time-range handling
- ❌ No support for cross-segment single-character duplicates without morphological evidence
- ❌ No support for cross-segment numbering sequence detection

### Recommended Next Action
Run the proposed minimal validation experiment to determine whether the current architecture can be extended to handle sample_030's case without introducing sample-specific rules or breaking existing protections.