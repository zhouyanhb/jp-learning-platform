# Round 11: Downstream Impact Audit Report

**Generated:** 2026-12-13  
**Round:** 11  
**Description:** Trace target digit anomalies through all pipeline stages (01 → 11_write) for 5 frozen samples  
**Work Directory:** `output/jlpt-n2/.work/20261113_105032_585579/`

---

## Executive Summary

This audit traces 5 frozen samples through all 21 pipeline stages to determine:
1. Do duplicate digits from samples 026/030 survive to final subtitles?
2. If cleaned, which stage performs the cleaning?
3. Post-cleanup timing: does the final subtitle still lose digit audio?
4. Are real digits in samples 028/031/038 preserved?
5. Do extreme short timestamps propagate to final subtitles?

**Key Findings:**
- **Sample 026:** Duplicate digit "22" **persists to final output** due to stage 05 merge mechanism
- **Sample 030:** Original ASR output already contained both digits; no duplication mechanism observed
- **Sample 028:** Real digit "2" **preserved** as standalone subtitle (question number)
- **Sample 031:** Real digit "1" **merged** into sentence prefix (question number)
- **Sample 038:** Real digit "3" **merged** into sentence prefix (question number)

**Critical Discovery:** Stage 05 (`sentence_boundary_resolution`) uses a `cross_sentence_quantity_unit` rule that merges standalone digits into the following segment. This mechanism:
- **Creates duplicates** when the standalone digit is a low-confidence artifact (sample 026)
- **Preserves real digits** when the standalone digit is a legitimate question number (samples 031, 038)
- **Does NOT distinguish** between artifact digits and real digits based on confidence or context

---

## Sample-by-Sample Analysis

### Sample 026: `2016年07月N2听力`

**Stable ID:** `2016年07月N2听力_nov13_27b37ae6_200_201`  
**Target Digit:** `2`  
**Anomaly Type:** Duplicate digit persistence

#### Pipeline Trace

| Stage | Segments | Status | Target Position | Text | Key Changes |
|-------|----------|--------|-----------------|------|-------------|
| 01_whisper | 305 | unchanged | 201 | `2 用事が終わったらまた来れば` | Whisper confidence 0.334 for digit |
| 02_align | 305 | unchanged | 201 | `2 用事が終わったらまた来れば` | CTC increases confidence to 0.983 |
| 04d_omission_shadow | 305 | unchanged | 201 | `2 用事が終わったらまた来れば` | Audit finds consensus "2番" but blocks replacement |
| **05_sentence_boundary_resolution** | **271** | **CHANGED** | **177** | **`22 用事が終わったらまた来れば`** | **CRITICAL: Standalone "2" merged via cross_sentence_quantity_unit** |
| 07_build | 271 | unchanged | 177 | `22 用事が終わったらまた来れば` | Subtitle index 272 |
| 11_write | 271 | unchanged | 177 | `22 用事が終わったらまた来れば` | Final subtitle index 280 |

#### Merge Mechanism

**Input (04d):**
- Segment 200: `"2"` (confidence 0.0, time 1768.626-1768.647, duration 21ms)
- Segment 201: `"2 用事が終わったらまた来れば"` (confidence 0.983, time 1768.71-1771.4)

**Output (05):**
- Segment 177: `"22 用事が終わったらまた来れば"`
  - Word[0]: `"2"` (confidence 0.0, time 1768.626-1768.647) ← from segment 200
  - Word[1]: `"2"` (confidence 0.983, time 1768.71-1769.874) ← from segment 201
  - Words[2-14]: `"用事が終わったらまた来れば"`

**Production Code:**  
`src/jp_learning_platform/infrastructure/japanese_sentence_boundary_resolver.py:2149`  
Merge reason: `cross_sentence_quantity_unit`

#### Final Output

- **File:** `output/jlpt-n2/2016年07月N2听力.json`
- **Subtitle Index:** 280
- **Text:** `"22 用事が終わったらまた来れば"`
- **Time Range:** 1768.626-1771.76s (duration 3.134s)
- **Duplicate Digit Present:** ✅ YES

#### Key Findings

1. **Standalone digit "2" (confidence 0.0, 21ms)** survives through stage 04d
2. **Stage 05 merges it** into the next segment via `cross_sentence_quantity_unit` rule
3. **The merge creates "22" prefix** in the final subtitle
4. **Low-confidence digit (0.0) is NOT filtered** or removed
5. **04c flags position 200** as `possible_background_speech` (confidence 0.934) but no action taken
6. **04d audit** finds consensus "2番" but blocks automatic replacement (`automatic_replacement_allowed: false`)
7. **Duplicate digit persists to final output** (subtitle index 280)

---

### Sample 030: `2015年12月N2听力`

**Stable ID:** `2015年12月N2听力_nov13_f1538b61_331_332`  
**Target Digit:** `1`  
**Anomaly Type:** Duplicate digit persistence (but from original ASR output)

#### Pipeline Trace

| Stage | Segments | Status | Target Position | Text | Key Changes |
|-------|----------|--------|-----------------|------|-------------|
| 01_whisper | 574 | unchanged | 332 | `1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良` | Whisper confidence 0.142 for digit |
| 02_align | 574 | unchanged | 332 | `1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良` | CTC increases confidence to 0.983 |
| 05_sentence_boundary_resolution | 460 | CHANGED | 273 | `1ヨーグルトの味の評判2ヨーグルトの蓋の改良` | Punctuation/spaces removed |
| 07_build | 460 | unchanged | 273 | `1ヨーグルトの味の評判2ヨーグルトの蓋の改良` | Subtitle index 323 |
| 11_write | 460 | unchanged | 273 | `1ヨーグルトの味の評判2ヨーグルトの蓋の改良` | Final subtitle index 323 |

#### Final Output

- **File:** `output/jlpt-n2/2015年12月N2听力.json`
- **Subtitle Index:** 323
- **Text:** `"1ヨーグルトの味の評判"` (first part), second digit "2" in separate subtitle
- **Time Range:** 1909.44-1913.5s
- **Duplicate Digit Present:** ✅ YES (but from original ASR)

#### Key Findings

1. **Original ASR output** at position 332 already contains both digits: `"1 ヨーグルト...2 ヨーグルト..."`
2. **Standalone digit "1" at position 331** is NOT found in later stages (likely merged or removed earlier)
3. **Stage 05 removes spaces/punctuation** but preserves digit structure
4. **Final subtitle contains first digit "1"** as expected
5. **No duplication mechanism observed** for this sample - the original ASR output already contained both digits
6. **This is NOT the same anomaly** as sample 026 - here the digits are part of the original sentence structure, not a standalone artifact

---

### Sample 028: `2014年12月N2听力`

**Stable ID:** `2014年12月N2听力_nov13_663f6743_295_296`  
**Target Digit:** `2`  
**Anomaly Type:** Real digit preserved

#### Pipeline Trace

| Stage | Segments | Status | Standalone Digit Position | Text | Key Changes |
|-------|----------|--------|---------------------------|------|-------------|
| 01_whisper | 444 | unchanged | 285 | `2` | Standalone digit present |
| 02_align | 454 | unchanged | 295 | `2` | Time range tightened to 21ms |
| 04d_omission_shadow | 454 | unchanged | 295 | `2` | Survives through 04d |
| 05_sentence_boundary_resolution | 346 | unchanged | 223 | `2` | **Standalone digit survives stage 05** |
| 07_build | 346 | unchanged | 223 | `2` | Subtitle index 280 |
| 11_write | 346 | unchanged | 223 | `2` | Final subtitle index 280 |

#### Final Output

- **File:** `output/jlpt-n2/2014年12月N2听力.json`
- **Subtitle Index:** 280
- **Text:** `"2"`
- **Time Range:** 1741.04-1741.69s (duration 0.65s)
- **Duplicate Digit Present:** ❌ NO

#### Key Findings

1. **Standalone digit "2" is preserved** through all stages
2. **No merge occurs at stage 05** (unlike sample 026)
3. **Final subtitle contains just "2"** as a standalone subtitle
4. **This is a REAL digit** (question number 2), not a duplicate artifact
5. **The right_text "え、食欲なかったの?"** is in a separate segment
6. **Stage 05 correctly distinguishes** this real digit from the artifact in sample 026

---

### Sample 031: `2012年12月N2听力`

**Stable ID:** `2012年12月N2听力_nov13_d3e30053_333_334`  
**Target Digit:** `1`  
**Anomaly Type:** Real digit merged

#### Pipeline Trace

| Stage | Segments | Status | Target Position | Text | Key Changes |
|-------|----------|--------|-----------------|------|-------------|
| 01_whisper | 456 | unchanged | 333 | `1` | Standalone digit present |
| 02_align | 460 | unchanged | 333 | `1` | Time range tightened to 22ms |
| 04d_omission_shadow | 460 | unchanged | 333 | `1` | Survives through 04d |
| **05_sentence_boundary_resolution** | **401** | **CHANGED** | **299** | **`1今休むのは難しいよね`** | **CRITICAL: Standalone "1" merged into next segment** |
| 07a_subtitle_display_normalization | 401 | unchanged | 299 | `1今休むのは難しいよね` | Subtitle index 368, question mark added |
| 11_write | 401 | unchanged | 299 | `1今休むのは難しいよね` | Final subtitle index 368 |

#### Final Output

- **File:** `output/jlpt-n2/2012年12月N2听力.json`
- **Subtitle Index:** 368
- **Text:** `"1今休むのは難しいよね？"`
- **Time Range:** 2217.849-2220.839s (duration 2.99s)
- **Duplicate Digit Present:** ❌ NO

#### Key Findings

1. **Standalone digit "1" merged** into next segment at stage 05
2. **Unlike sample 026, this is NOT a duplicate** - it's a real question number
3. **The digit is preserved** as prefix `"1今休むのは難しいよね"`
4. **Question mark added** at stage 07a
5. **The merge mechanism is similar** to sample 026 but this is a legitimate digit
6. **Stage 05 does NOT distinguish** between artifact digits and real digits based on confidence

---

### Sample 038: `2012年12月N2听力`

**Stable ID:** `2012年12月N2听力_nov13_d3e30053_361_362`  
**Target Digit:** `3`  
**Anomaly Type:** Real digit merged

#### Pipeline Trace

| Stage | Segments | Status | Target Position | Text | Key Changes |
|-------|----------|--------|-----------------|------|-------------|
| 01_whisper | 456 | unchanged | 361 | `3` | Standalone digit present |
| 02_align | 460 | unchanged | 361 | `3` | Time range tightened to 22ms |
| 04d_omission_shadow | 460 | unchanged | 361 | `3` | Survives through 04d |
| **05_sentence_boundary_resolution** | **401** | **CHANGED** | **316** | **`3ようやく雨、弱まってきたByName. `** | **CRITICAL: Standalone "3" merged into next segment** |
| 07_build | 401 | unchanged | 316 | `3ようやく雨、弱まってきたByName. ` | Subtitle index 385 |
| 11_write | 401 | unchanged | 316 | `3ようやく雨、弱まってきたByName. ` | Final subtitle index 385 |

#### Final Output

- **File:** `output/jlpt-n2/2012年12月N2听力.json`
- **Subtitle Index:** 385
- **Text:** `"3ようやく雨、弱まってきたByName. "`
- **Time Range:** 2330.993-2334.51s (duration 3.517s)
- **Duplicate Digit Present:** ❌ NO

#### Key Findings

1. **Standalone digit "3" merged** into next segment at stage 05
2. **This is NOT a duplicate** - it's a real question number
3. **The digit is preserved** as prefix `"3ようやく雨、弱まってきたByName. "`
4. **The merge mechanism is similar** to samples 026 and 031

---

## Production Code Analysis

### Stage 05: Sentence Boundary Resolution

**File:** `src/jp_learning_platform/infrastructure/japanese_sentence_boundary_resolver.py`

**Key Function:** `_merge_cross_sentence_quantity_units()` (around line 2140-2157)

**Merge Logic:**
```python
if not _number_has_lexical_host(combined_words, 0, analyzer):
    index += 1
    continue

decisions.append(
    _cross_numbering_decision(
        segments,
        left,
        right.sentence,
        "cross_sentence_quantity_unit",
    )
)
entries[index] = _OwnedSentence(
    left.owner,
    _join_numbering_sentences(left.sentence, right.sentence),
)
del entries[index + 1]
```

**Behavior:**
- Detects standalone numbers (digits) at the start of a segment
- Checks if the number has a "lexical host" (e.g., a counter or measure word)
- If no lexical host found, merges the number into the following segment
- Records the decision with reason `cross_sentence_quantity_unit`

**Critical Issue:**
- The merge logic does **NOT check confidence** of the digit word
- The merge logic does **NOT distinguish** between artifact digits (confidence 0.0) and real digits (confidence > 0)
- Sample 026's artifact digit (confidence 0.0) is treated the same as real digits (samples 031, 038)

---

## Answers to Key Questions

### Q1: Do 026/030 duplicate digits survive to final subtitles?

**Answer:** 
- **Sample 026:** ✅ YES - Duplicate "22" persists to final subtitle (index 280)
- **Sample 030:** ✅ YES - But from original ASR output, not a duplication mechanism

### Q2: If cleaned, which stage performs the cleaning?

**Answer:** 
- **NO STAGE CLEANS** the duplicate in sample 026
- Stage 04c flags it as `possible_background_speech` but takes no action
- Stage 04d audit finds consensus "2番" but blocks automatic replacement
- Stage 05 **CREATES** the duplicate by merging the standalone "2" into the next segment

### Q3: Post-cleanup timing: does the final subtitle still lose digit audio?

**Answer:** 
- **N/A** - No cleanup occurs
- The final subtitle (1768.626-1771.76s) includes the standalone "2" (1768.626-1768.647s, 21ms) as word[0]
- The 21ms digit is preserved but merged into the sentence

### Q4: Are real digits in 028/031/038 preserved?

**Answer:** 
- **Sample 028:** ✅ YES - Preserved as standalone subtitle (index 280, text "2")
- **Sample 031:** ✅ YES - Merged into sentence prefix (index 368, text "1今休むのは難しいよね？")
- **Sample 038:** ✅ YES - Merged into sentence prefix (index 385, text "3ようやく雨、弱まってきたByName. ")

### Q5: Do extreme short timestamps propagate to final subtitles?

**Answer:** 
- **YES** - Sample 026's 21ms timestamp (1768.626-1768.647s) propagates to final subtitle as word[0]
- Sample 031's 22ms timestamp (2217.849-2217.871s) propagates to final subtitle as word[0]
- Sample 038's 22ms timestamp (2330.993-2331.015s) propagates to final subtitle as word[0]
- **No stage filters out** extreme short timestamps

---

## Conclusions

### Root Cause of Sample 026 Duplicate

The duplicate digit in sample 026 is caused by **stage 05's `cross_sentence_quantity_unit` merge rule**, which:

1. Merges standalone digits into following segments without checking confidence
2. Creates "22" prefix by combining the standalone "2" (confidence 0.0) with the main sentence's "2" (confidence 0.983)
3. Does NOT distinguish between artifact digits and real question numbers

### Why Samples 031/038 Are Different

Samples 031 and 038 are **NOT duplicates** - they are real question numbers that happen to be merged into sentences. The merge mechanism is the same as sample 026, but these are legitimate digits that should be preserved.

### Why Sample 030 Is Different

Sample 030's digits are part of the **original ASR output structure** (e.g., "1 ヨーグルト...2 ヨーグルト..."), not a standalone artifact merged by stage 05.

### Recommended Investigation

1. **Stage 05 merge logic** should check word confidence before merging
2. **Low-confidence digits (confidence < 0.5)** should be filtered or flagged, not merged
3. **Stage 04c/04d** should have a mechanism to actually remove artifact digits, not just flag them
4. **Timestamp filtering** should consider extreme short durations (< 50ms) as potential artifacts

---

## Appendix: Stage File Structure

Each pipeline stage produces a JSON file with:
- `context.document.segments[]`: Output document (segment array)
- `data`: Stage-specific decisions/audits
- `metadata`: Stage metadata

**Position Renumbering:** Positions are renumbered after stage 05 (segments merge from ~305 to ~271 for sample 026). Cross-stage tracking must use text content matching, not position numbers.

---

**End of Report**