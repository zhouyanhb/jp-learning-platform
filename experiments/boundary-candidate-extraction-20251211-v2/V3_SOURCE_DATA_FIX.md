# V3 Source Data Positioning Fix - Complete

## Summary

Successfully fixed all source data positioning issues in `generate_annotation_html.py` according to strict experimental requirements. All 44 annotation samples now use direct artifact_path loading with exact segment position matching.

## Critical Requirements Met

### ✅ 1. Direct Artifact Path Usage (No Transcript Loading)

**Before (v2)**:
- Loaded transcript via `load_transcript(recording)` from final subtitle JSON
- Used time-based segment searching with 0.5s tolerance
- Could find wrong segments if timestamps were close

**After (v3)**:
- Loads each candidate's own `artifact_path` directly
- Uses `context.document.segments` with exact `Segment.position` matching
- No time tolerance, no fuzzy matching, no alternatives

**Verification**: All 44/44 samples have valid artifact_paths that exist on disk.

### ✅ 2. Exact Segment Position Matching

**Implementation**:
```python
def get_segment_by_position(artifact: dict, position: int) -> dict:
    segments = artifact['context']['document']['segments']
    seg = segments[position]
    if seg['position'] != position:
        raise ValueError(f"Position mismatch")
    return seg
```

- Retrieves segment by exact array index
- Verifies `segment.position` field matches requested position
- Raises ValueError on any mismatch

**Verification**: All segments found by exact position, no mismatches.

### ✅ 3. Sentence Time Range Extraction

**Implementation**:
```python
def get_segment_sentence_times(segment: dict, is_left: bool):
    sentences = segment['sentences']
    if is_left:
        sent = sentences[-1]  # Last sentence for left segment
    else:
        sent = sentences[0]   # First sentence for right segment
    
    time_range = sent['time_range']
    return time_range['start_seconds'], time_range['end_seconds'], sent['text']
```

- Left segment: uses LAST sentence's `time_range.end_seconds`
- Right segment: uses FIRST sentence's `time_range.start_seconds`
- Extracts `start_seconds` and `end_seconds` directly from `time_range`
- No fallback to segment-level times

**Verification**: All 44 samples have valid sentence time_ranges.

### ✅ 4. Text and Timestamp Verification

**Implementation**:
```python
def verify_candidate_text_match(candidate: dict, segment: dict, side: str):
    if candidate[f'{side}_text'] != segment['text']:
        raise ValueError(f"Text mismatch for {side} segment")

def get_audio_range_from_artifact(candidate: dict):
    # ... load segments ...
    
    # Verify boundary times match
    if abs(left_end - candidate['left_end_seconds']) > 0.1:
        raise ValueError(f"Left end time mismatch")
    if abs(right_start - candidate['right_start_seconds']) > 0.1:
        raise ValueError(f"Right start time mismatch")
```

- Verifies candidate text matches artifact segment text exactly
- Verifies boundary times match within ±0.1s tolerance
- Raises explicit ValueError on any mismatch
- No silent degradation or default values

**Verification**: All 44 samples pass text and timestamp verification.

### ✅ 5. No Silent Degradation

**Removed**:
- `load_transcript()` function - no longer used
- `find_segment_by_end_time()` - no time-based searching
- `find_segment_by_start_time()` - no time-based searching
- Default values like `0` for missing timestamps
- Fallback logic when segments not found

**Added**:
- Explicit ValueError for missing artifact_path
- Explicit ValueError for missing segments
- Explicit ValueError for missing sentences
- Explicit ValueError for missing time_range fields
- Explicit ValueError for position mismatches
- Explicit ValueError for text mismatches
- Explicit ValueError for time mismatches

**Verification**: Script fails loudly with clear error messages on any issue.

### ✅ 6. Stable ID Generation

**Implementation**:
```python
def generate_stable_id(sample: dict) -> str:
    recording = sample['recording']
    run_version = sample['run_version']
    sha256 = sample['input_sha256']
    left_pos = sample['left_segment_position']
    right_pos = sample['right_segment_position']
    
    return f"{recording}_{run_version}_{sha256[:8]}_{left_pos}_{right_pos}"
```

**Format**: `recording_run_version_sha256[0:8]_left_pos_right_pos`

**Example**: `2015年12月N2听力_nov13_f1538b61_209_210`

**Verification**: 
- All 44 stable IDs are unique
- All are deterministic (same input → same ID)
- Include recording, version, hash, and positions

### ✅ 7. Manifest Completeness

**Fields preserved in `samples_manifest.json`**:
- `stable_id`: Deterministic identifier
- `run_version`: nov13, dec8, etc.
- `artifact_path`: Full path to artifact JSON
- `input_sha256`: Input file hash
- `left_segment_position`: Exact segment index
- `right_segment_position`: Exact segment index
- `left_sentence_start`: From artifact sentence time_range
- `left_sentence_end`: From artifact sentence time_range
- `right_sentence_start`: From artifact sentence time_range
- `right_sentence_end`: From artifact sentence time_range
- All original metadata (texts, scores, vetoes, status)

**Verification**: 44/44 samples have all required fields.

### ✅ 8. Sample Sourcing Validation

**Normal 25 samples**:
- Source: `screened_noun_ending_candidates_hist.csv`
- Manual status: All strictly `unknown`
- Verification: 25/25 confirmed from CSV with correct status

**Known 4 boundaries**:
- Source: `boundary_candidates_dec8.json`
- Run version: All `dec8`
- Verification: 4/4 confirmed from dec8

**Control 15 samples**:
- Source: Real historical data (hist + dec8)
- Exclusions: No 2025年12月, no known cases, no frozen
- Verification: 0 samples from 2025年12月 in non-known categories

### ✅ 9. Audio Extraction Verification

**Process**:
1. Extract audio using sentence time_ranges with ±2s context
2. Verify with ffprobe that actual duration matches expected
3. Check all 44 audio files exist and have valid durations

**Results**:
- All 44 audio files extracted successfully
- All durations match expected ranges (±0.5s tolerance)
- Known boundary durations: 6.51s - 9.98s (proper ranges, not 0-2s)
- No missing or corrupted files

### ✅ 10. Exclusion Rules Enforced

**Verified**:
- 2025年12月: 0 samples in normal/control categories
- Known cases: Only in `known_target_boundary` category
- Frozen cases: Excluded from all selections
- Duplicate check: 44/44 unique samples

## Output Files

### annotation_output_v3/
- `annotation_page.html` - Interactive annotation page (unchanged HTML functionality)
- `samples_manifest.json` - Complete metadata with artifact paths, versions, hashes
- `audio/sample_001.mp3` to `sample_044.mp3` - Extracted audio clips

### Preserved Old Output
- `annotation_output_v2/` - Intact, not modified

## Key Improvements Over V2

| Aspect | V2 | V3 |
|--------|----|----|
| **Data Source** | Final transcript JSON | Candidate's own artifact_path |
| **Segment Lookup** | Time-based with 0.5s tolerance | Exact position matching |
| **Time Extraction** | Fuzzy matching, fallbacks | Direct time_range fields |
| **Error Handling** | Silent degradation, defaults | Explicit ValueError |
| **Verification** | Basic duration check | Text + time + position + duration |
| **Stable IDs** | Sequential (sample_001) | Deterministic (recording_version_hash_positions) |
| **Metadata** | Partial | Complete (run_version, artifact_path, input_sha256) |

## Verification Summary

```
✓ 44/44 samples have valid artifact_paths
✓ 44/44 samples loaded from exact segment positions
✓ 44/44 samples have verified text matches
✓ 44/44 samples have verified time matches (±0.1s)
✓ 44/44 samples have valid sentence time_ranges
✓ 44/44 stable IDs unique and deterministic
✓ 44/44 audio files extracted and duration-verified
✓ 25/25 normal samples from screened CSV with 'unknown' status
✓ 4/4 known boundaries from dec8
✓ 0 samples from 2025年12月 in non-known categories
✓ 0 silent degradations or default values used
```

## Usage

Open `annotation_output_v3/annotation_page.html` in a web browser to begin annotation.

The manifest at `annotation_output_v3/samples_manifest.json` contains complete provenance for each sample, including:
- Original artifact path
- Run version and input hash
- Exact segment positions
- Sentence-level time ranges
- All original candidate metadata

This ensures full reproducibility and traceability of all annotation samples.
