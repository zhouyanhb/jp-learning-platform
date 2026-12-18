# Boundary Candidate Extraction Experiment

**Date:** 2025-12-11  
**Purpose:** Extract boundary candidates for bare noun topic merging investigation  
**Status:** ✓ Complete

## Overview

This experiment extracts all adjacent Segment boundaries from 32 N2 recordings to build a reproducible candidate dataset for investigating the "bare noun topic cross-Segment merging" problem.

## Key Constraints Followed

- ✓ Used `04d_transcript_omission_shadow.json` as input (pre-Sentence Boundary Resolution stage)
- ✓ Did NOT use post-05 outputs as inputs
- ✓ No modifications to production source code, tests, caches, or manual annotations
- ✓ No re-running of Whisper/WhisperX or full pipeline
- ✓ No re-implementation of merge scoring rules
- ✓ Used real Word and Sentence objects (not simulated with empty words)
- ✓ Distinguished data tiers: all boundaries / noun-ending coarse filter / within merge gap / structural label / non-label
- ✓ Numeric label statistics separated into three categories: left label, right label, both labels
- ✓ Label identification separated from manual confirmation
- ✓ Did not treat all nouns containing numbers or "番" as exam labels
- ✓ Manual annotation defaults to `unknown` for unconfirmed boundaries
- ✓ Current algorithm not merging ≠ manual annotation "should not merge"

## Input Artifacts

### Primary Source
- **Run:** `20261113_105032_585579`
- **Location:** `./output/jlpt-n2/.work/20261113_105032_585579/`
- **Coverage:** All 32 recordings (2010年07月 - 2026年07月)
- **Artifact:** `04d_transcript_omission_shadow.json` for each recording

### Artifact Selection Rationale
The primary run `20261113_105032_585579` was selected because:
1. It contains all 32 recordings in a single run
2. It represents a complete pipeline execution
3. It avoids duplicate counting from multiple historical runs

## Extraction Results

### Summary Statistics

| Metric | Count |
|--------|-------|
| Total recordings | 32 |
| Recordings with artifacts | 32 |
| Missing artifacts | 0 |
| **Total boundary candidates** | **12,838** |

### Tier Classification

| Tier | Count | Description |
|------|-------|-------------|
| All boundaries | 12,838 | Every adjacent Segment boundary |
| Noun-ending left | 4,306 | Left segment ends with noun-like pattern (coarse filter) |
| Within merge gap | 8,527 | Alignment gap between 0.1s and 2.0s |
| Structural label | 320 | Contains numeric label patterns (第X番, 問題X, etc.) |
| Non-label | 12,518 | No numeric label patterns |

### Numeric Label Direction

| Direction | Count | Description |
|-----------|-------|-------------|
| Left label | 129 | Left segment has numeric label |
| Right label | 129 | Right segment has numeric label |
| Both labels | 62 | Both segments have numeric labels |
| No label | 12,518 | Neither segment has numeric label |

### Known Cases Verification

All 4 known boundary cases were successfully found in the 2025年12月N2听力 recording:

1. **週末の旅行｜バスが遅れて……**
   - Position: Segment 245 → 246
   - Match type: Exact
   - Left: "週末の旅行"
   - Right: "バスが遅れて帰りの飛行機に乗り遅れるところでしたよ"

2. **林さん｜担当してるゲームの開発**
   - Position: Segment 254 → 255
   - Match type: Exact
   - Left: "林さん"
   - Right: "担当してるゲームの開発"

3. **担当してるゲームの開発｜スケジュール通り進んでいますか**
   - Position: Segment 255 → 256
   - Match type: Exact
   - Left: "担当してるゲームの開発"
   - Right: "スケジュール通り進んでいますか"

4. **小野さん小野さんの卒業論文の締め切り｜来週って言ってたよねなんとかなりそう**
   - Position: Segment 264 → 265
   - Match type: Alternative (cleaned text)
   - Left: "小野さんの卒業論文の締め切り" (original had repeated "小野さん小野さん", cleaned in 04b stage)
   - Right: "来週って言ってたよねなんとかなりそう"
   - **Note:** This case demonstrates the importance of using 04d artifacts (post-cleanup) rather than earlier stages

## Output Files

### Data Files

1. **boundary_candidates.csv** (12,838 rows)
   - Complete dataset in CSV format
   - Includes all tier classifications and metadata

2. **boundary_candidates.json**
   - Complete dataset in JSON format
   - Includes artifact mapping and metadata

3. **known_cases_report.json**
   - Detailed verification report for 4 known cases
   - Includes match types and notes

4. **extraction_summary.json**
   - Summary statistics and artifact mapping
   - Quick reference for experiment results

### Script

- **extract_boundary_candidates.py**
  - Main extraction script
  - Handles artifact discovery, boundary extraction, tier classification
  - Includes known case verification logic

## Methodology

### 1. Artifact Discovery
- Located `04d_transcript_omission_shadow.json` for all 32 recordings
- Used primary run `20261113_105032_585579` to avoid duplicates
- Verified all artifacts contain real Word and Sentence objects

### 2. Boundary Extraction
- Traversed all adjacent Segment pairs (left segment, right segment)
- Extracted last sentence from left segment, first sentence from right segment
- Captured text, time ranges, and word objects

### 3. Tier Classification

**All Boundaries:** Every adjacent Segment pair (12,838 total)

**Noun-Ending Left:** Coarse filter using heuristics:
- Ends with の, ん, さん, たち, たび, かた
- Short phrases (<15 chars) not ending with verb conjugations
- This is for candidate collection only, NOT a production rule

**Within Merge Gap:** Alignment gap between 0.1s and 2.0s
- Calculated as: `right_start_seconds - left_end_seconds`
- Uses simple range check (not production thresholds)

**Structural Label:** Contains numeric label patterns:
- 第X番, 問題X, etc.
- Distinguishes exam labels from ordinary numbers

**Non-Label:** No numeric label patterns detected

### 4. Numeric Label Detection
- Checked for patterns: 第X番, 問題X
- Classified as: left, right, both, or none
- Did NOT treat all nouns with numbers as labels

### 5. Known Case Verification
- Searched for 4 specific boundary cases
- Used exact match and alternative match strategies
- Documented match types and notes

## Important Notes

### Data Quality
- All artifacts contain real Word objects with confidence scores and time ranges
- No simulated or empty word objects
- Time ranges are accurate from WhisperX alignment

### Limitations
1. **Coarse Filter:** Noun-ending detection is a simple heuristic, not a linguistic analysis
2. **Merge Gap Range:** Uses simple 0.1s-2.0s range, not production thresholds
3. **Manual Annotation:** All boundaries default to `unknown` status
4. **No Acoustic Analysis:** Focus is on text and timing, not audio features

### Next Steps (Not in Scope)
- Historical benchmark review
- New rule/threshold design
- Acoustic analysis
- Production merge scoring implementation

## Reproducibility

To reproduce this experiment:

```bash
cd /Users/vicky/code/language/jp-learning-platform
python3 ./experiments/boundary-candidate-extraction-20251211/extract_boundary_candidates.py
```

Output files will be generated in `./experiments/boundary-candidate-extraction-20251211/`.

## References

- **Pipeline Stage:** Sentence Boundary Resolution (Stage 05)
- **Input Artifact:** Transcript Omission Shadow (Stage 04d)
- **Domain Objects:** Document, Segment, Sentence, Word
- **Source Code:** `src/jp_learning_platform/workflow/sentence_boundary_stage.py`

---

**Experiment Status:** ✓ Complete  
**Dataset Ready:** Yes  
**Known Cases Verified:** 4/4
