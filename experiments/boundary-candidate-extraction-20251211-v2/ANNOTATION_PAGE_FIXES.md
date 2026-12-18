# Annotation Page Generation - Fixed Version

## Summary

Successfully rewrote `generate_annotation_html.py` to fix all 5 critical bugs identified in the initial generation. The page now contains 44 correctly sampled and properly extracted audio samples.

## Bugs Fixed

### 1. ✅ Known Cases Audio Extraction
**Problem**: `known_cases_report_dec8.json` only has `gap_seconds`, not full time fields.
**Fix**: Load complete candidate data from `boundary_candidates_dec8.json` and enrich with `left_end_seconds`, `right_start_seconds`, and `artifact_path`.
**Result**: All 4 known boundaries now have correct sentence timestamps.

### 2. ✅ Sentence-Level Audio Extraction
**Problem**: Audio clips were fixed ±2s windows, not capturing full sentences.
**Fix**: Use transcript data to find full sentence boundaries via `get_sentence_range()` and `find_segment_by_end_time()`/`find_segment_by_start_time()`.
**Result**: Audio clips now include complete left and right sentences with ±1s context padding.

### 3. ✅ Segment Position Mismatch (dec8)
**Problem**: dec8 candidate positions (e.g., 266) don't match actual transcript positions (e.g., 204).
**Fix**: Use time-based lookup instead of position-based:
  - `find_segment_by_end_time()` for left segment (matches `left_end_seconds`)
  - `find_segment_by_start_time()` for right segment (matches `right_start_seconds`)
**Result**: Correct segments found despite position numbering differences.

### 4. ✅ Numeric Label Controls Incomplete
**Problem**: Only searched dec8's 381 candidates, found 1 sample instead of 5.
**Fix**: Search both hist JSON (12,838 candidates) and dec8 JSON (381 candidates) for candidates with `left_noun_ending=True`, gap 0-1.0s, and standalone numeric labels.
**Result**: Found all 5 numeric label controls (sample IDs #027-#031).

### 5. ✅ Duplicate Sampling Prevention
**Problem**: Categories sampled independently without deduplication.
**Fix**: Use `selected_keys` set to track all chosen samples across categories. Keys include `(recording, left_position, right_position)` to ensure uniqueness.
**Result**: All 44 samples are unique (verified: 44/44 unique keys).

## Sample Composition

| Category | Count | Criteria |
|----------|-------|----------|
| Normal blind listen | 25 | `left_noun_ending=True`, `merge_score=0`, no veto, status=unknown, exclude 2025年12月 |
| Numeric label controls | 5 | Standalone numeric labels (e.g., "1番", "問題2"), gap 0-1.0s |
| Other similar boundaries | 10 | Non-zero merge score OR veto conditions (all pending confirmation) |
| Known target boundaries | 4 | From dec8 JSON with known annotation status |
| **Total** | **44** | All mutually exclusive |

## Verification Results

```
✓ Sample counts: 25 + 5 + 10 + 4 = 44
✓ Audio files: 44 MP3 files extracted
✓ No duplicates: 44/44 unique (recording+positions)
✓ Known boundaries: All 4 have correct sentence timestamps
✓ Normal samples: 0 from 2025年12月 (correctly excluded)
✓ Numeric controls: 5 samples with numeric labels
✓ Control samples: 10 samples with non-zero scores (-2)
```

## Key Improvements

1. **Full sentence extraction**: Audio clips now include complete sentences, not arbitrary time windows
2. **Time-based segment lookup**: Handles position mismatches in dec8 data
3. **Comprehensive numeric label search**: Finds controls from both hist and dec8 datasets
4. **Strict deduplication**: Ensures each candidate appears in exactly one category
5. **Correct known boundary enrichment**: Uses full candidate data from dec8 JSON

## Output Files

- `annotation_output/annotation_page.html` - Interactive annotation page
- `annotation_output/audio/sample_001.mp3` to `sample_044.mp3` - Extracted audio clips

## Usage

Open `annotation_page.html` in a web browser to begin annotation. Each sample includes:
- Full left and right sentence text
- Audio player with complete sentence context
- Metadata (boundary gap, merge score, veto conditions)
- Annotation interface (should split/should not split/uncertain + notes)

Export button saves all annotations as JSON for analysis.
