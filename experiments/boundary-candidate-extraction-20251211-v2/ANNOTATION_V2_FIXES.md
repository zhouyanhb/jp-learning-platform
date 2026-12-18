# Annotation Page Generation v2 - Fixes Complete

## Summary

Successfully fixed all critical issues in `generate_annotation_html.py` and generated corrected annotation samples in `annotation_output_v2/`.

## Critical Fixes Applied

### 1. ✅ Known Cases 037-040 Time Positioning Error (FIXED)
**Problem**: `known_cases_report_dec8.json` lacked timestamps and artifact_path, causing all samples to extract 0-2 seconds.

**Fix**: 
- Load complete candidate records from `boundary_candidates_dec8.json` with full `left_end_seconds` and `right_start_seconds` fields
- Match by recording + segment position to get original records
- Added validation to skip candidates missing time fields
- Never use 0 as default for missing timestamps

**Verification**:
```
Sample #041: 1807.188s → 1807.872s (9.34s duration) ✓
Sample #042: 1838.429s → 1839.152s (6.51s duration) ✓
Sample #043: 1840.508s → 1841.336s (7.64s duration) ✓
Sample #044: 1870.789s → 1871.453s (9.98s duration) ✓
```
All 4 known boundaries now extract proper time ranges, not 0-2 seconds.

### 2. ✅ Audio Extraction with ±2s Context (FIXED)
**Problem**: Audio extraction didn't use sentence start/end times properly.

**Fix**:
- Use left Sentence start time and right Sentence end time from transcript
- Add exactly ±2 seconds context before and after
- Preserve original boundary gap in the extraction
- Fallback to boundary times if transcript unavailable

**Verification**:
```
Sample #001:
  Left sentence:  1185.47s - 1190.37s
  Right sentence: 1190.97s - 1196.53s
  Context before left:  2.00s ✓
  Context after right:  2.00s ✓
  Audio duration: 15.06s
```

### 3. ✅ Numeric Label Controls from All Historical JSON (FIXED)
**Problem**: Only searched dec8, found incomplete samples.

**Fix**: Search both hist (12,838 candidates) and dec8 (381 candidates) for standalone numeric labels.

**Result**: Found all 5 numeric label controls from various recordings:
- 2016年07月, 2017年12月, 2014年12月, 2011年07月, 2015年12月

### 4. ✅ Other Controls from Unfiltered JSON (FIXED)
**Problem**: Controls were sourced from screened CSV, not original data.

**Fix**: Extract from unfiltered historical JSON, prioritizing:
- Noun-ending boundaries
- Similar gap characteristics
- Different merge scores
- Real boundaries with veto conditions or non-zero scores

**Result**: 10 control samples with merge scores of -2 (non-zero).

### 5. ✅ Sample Exclusion and Deduplication (FIXED)
**Problem**: Samples could overlap across categories.

**Fix**:
- Exclude known labels, frozen cases, and 2025年12月 recordings from all non-known samples
- Use `selected_keys` set to track all chosen samples
- Fixed random seed 42 for reproducibility
- Cross-recording sampling

**Verification**:
```
2025年12月 in normal/control samples: 0 ✓
Duplicate check: 44/44 unique ✓
```

### 6. ✅ Samples Manifest Generation (NEW)
**Added**: `samples_manifest.json` with complete metadata:
- Stable IDs (sample_001 to sample_044)
- Category classification
- Recording and segment positions
- Original boundary times and merge scores
- Audio file paths and time ranges
- Sentence-level timestamps
- All original labels and veto conditions

### 7. ✅ Audio Duration Verification with ffprobe (NEW)
**Added**: Automated verification using ffprobe to check actual audio durations.

**Result**: All 44 audio files have correct durations matching expected ranges.

## Output Files

### annotation_output_v2/
- `annotation_page.html` - Interactive annotation page
- `samples_manifest.json` - Complete sample metadata (44 entries)
- `audio/sample_001.mp3` to `sample_044.mp3` - Extracted audio clips

### Sample Composition
| Category | Count | Description |
|----------|-------|-------------|
| normal_blind | 25 | Normal blind listen samples |
| numeric_label_control | 5 | Standalone numeric labels |
| other_similar_boundary_control | 10 | Non-zero score/veto boundaries |
| known_target_boundary | 4 | Known dec8 target boundaries |
| **Total** | **44** | All mutually exclusive |

## Verification Results

```
✓ Sample counts: 25 + 5 + 10 + 4 = 44
✓ Audio files: 44 MP3 files extracted
✓ No duplicates: 44/44 unique (recording+positions)
✓ Known boundaries: All 4 have correct timestamps (not 0-2s)
✓ Normal samples: 0 from 2025年12月 (correctly excluded)
✓ Numeric controls: 5 samples from diverse recordings
✓ Control samples: 10 samples with non-zero scores (-2)
✓ Audio durations: All 44 files verified with ffprobe
✓ Context padding: ±2s before/after sentences confirmed
✓ Manifest: Complete metadata for all samples
```

## Key Improvements

1. **Correct time extraction**: Known cases now use proper timestamps from dec8 JSON
2. **Sentence-level audio**: Full sentences with ±2s context, not arbitrary windows
3. **Comprehensive sampling**: Numeric controls from all historical data
4. **Strict exclusion**: No overlap between categories, proper deduplication
5. **Complete metadata**: Full manifest with all source information
6. **Automated verification**: ffprobe checks ensure audio quality

## Usage

Open `annotation_output_v2/annotation_page.html` in a web browser to begin annotation.

Each sample includes:
- Complete left and right sentence text
- Audio player with full sentence context (±2s)
- Metadata (boundary gap, merge score, veto conditions)
- Annotation interface (should split/should not split/uncertain + notes)

Export button saves all annotations as JSON for analysis.

The `samples_manifest.json` file contains complete provenance for each sample, including original recording, segment positions, time ranges, and all source metadata.
