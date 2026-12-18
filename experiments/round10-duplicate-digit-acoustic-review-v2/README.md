# Round 10 V2: Duplicate Digit Acoustic Review Materials

## Overview

This directory contains 10 WAV files for manual acoustic review of duplicate digit occurrences in two samples. These files are generated for human listening to determine which digit occurrences should be retained or removed.

**No automatic decision is made** - the user will perform manual listening and judgment.

## Directory Structure

```
round10-duplicate-digit-acoustic-review-v2/
├── sample_026/
│   ├── context.wav
│   ├── first_01.wav
│   ├── second_01.wav
│   ├── second_02.wav
│   └── combined_01.wav
├── sample_030/
│   ├── context.wav
│   ├── first_01.wav
│   ├── second_01.wav
│   ├── second_02.wav
│   └── combined_01.wav
├── manifest.json
└── README.md
```

## Generated Files

### Sample_026 (2016年07月N2听力)

**Stable ID**: `2016年07月N2听力_nov13_27b37ae6_200_201`  
**Target**: Duplicate digit "2" at position 201  
**Source**: `input/source/2016年07月N2听力.mp3`  
**Source SHA256**: `e56464f94c280d3aa095d41825794061fd54c1eed15d4c431352c49e489ab0ff`

| File | Time Range | Duration | Samples | Purpose |
|------|-----------|----------|---------|---------|
| `context.wav` | 1766.310s - 1773.500s | 7190ms | 115040 | Full context around the digit occurrence |
| `first_01.wav` | 1768.310s - 1768.710s | 400ms | 6400 | First occurrence of digit "2" |
| `second_01.wav` | 1768.710s - 1768.770s | 60ms | 960 | Second occurrence (production timestamp) |
| `second_02.wav` | 1768.710s - 1769.874s | 1164ms | 18624 | Second occurrence (CTC refined timestamp) |
| `combined_01.wav` | 1768.310s - 1768.770s | 460ms | 7360 | Combined first + second occurrences |

**Sentence**: "2 用事が終わったらまた来れば"

### Sample_030 (2015年12月N2听力)

**Stable ID**: `2015年12月N2听力_nov13_f1538b61_331_332`  
**Target**: Duplicate digit "1" at position 332  
**Source**: `input/source/2015年12月N2听力.mp3`  
**Source SHA256**: `628f95d3de17a5e271c47babd525d9d41f626427fc3bb10e60ced070e992fe3d`

| File | Time Range | Duration | Samples | Purpose |
|------|-----------|----------|---------|---------|
| `context.wav` | 1907.040s - 1913.621s | 6581ms | 105296 | Full context around the digit occurrence |
| `first_01.wav` | 1909.040s - 1909.440s | 400ms | 6400 | First occurrence of digit "1" |
| `second_01.wav` | 1909.440s - 1909.520s | 80ms | 1280 | Second occurrence (production timestamp) |
| `second_02.wav` | 1909.440s - 1910.621s | 1181ms | 18896 | Second occurrence (CTC refined timestamp) |
| `combined_01.wav` | 1909.040s - 1909.520s | 480ms | 7680 | Combined first + second occurrences |

**Sentence**: "1 ーグルトの味の評判 2 ーグルトの蓋の改良"

## Audio Specifications

- **Sample rate**: 16 kHz
- **Channels**: 1 (mono)
- **Format**: PCM WAV (16-bit signed integer)
- **Processing**: None (no concatenation, noise reduction, speed change, silence removal, or normalization)
- **Source**: Continuous decoded audio from original MP3 files

## Verification Results

All 8 mandatory verification checks passed:

1. ✅ **Recursive scan**: Found 10 WAV files
2. ✅ **Subdirectory structure**: Each sample has 5 WAV files
3. ✅ **Manifest records**: 10 records with 10 unique file paths
4. ✅ **File existence**: All 10 files exist
5. ✅ **Frame counts**: All WAV frame counts match expected values
6. ✅ **SHA256 hashes**: All hashes verified
7. ✅ **Path uniqueness**: No cross-sample path conflicts
8. ✅ **PCM content**: All WAV content matches original decoded audio (max_diff=0.0000)

## Listening Guide

### For Each Sample

1. **Listen to `context.wav` first** to understand the full context around the digit occurrences
2. **Listen to `first_01.wav`** to hear the first digit occurrence in isolation
3. **Listen to `second_01.wav`** to hear the second digit occurrence (production timestamp, 60-80ms)
4. **Listen to `second_02.wav`** to hear the second digit occurrence (CTC refined timestamp, 1164-1181ms)
5. **Listen to `combined_01.wav`** to hear both occurrences back-to-back

### Questions to Consider

- Are there two distinct digit pronunciations, or is this a single pronunciation with alignment artifacts?
- Does the first occurrence sound like a clear digit pronunciation?
- Does the second occurrence sound like a digit, or is it silence/noise?
- Which occurrence (if any) should be retained?
- Is there evidence of CTC collapse causing duration inflation?

## Manifest

See `manifest.json` for complete metadata including:
- Source file paths and SHA256 hashes
- Generated file paths and SHA256 hashes
- Exact time ranges, sample counts, and start/end sample positions
- Audio specifications (sample rate, channels, bit depth)

## Differences from Round 10 V1

### Fixed Issues

1. **Independent directories**: Each sample now has its own subdirectory (`sample_026/`, `sample_030/`)
2. **No file overwriting**: Files are written to independent paths, preventing overwrites
3. **Correct stable_id**: Read from `samples_manifest.json` instead of using recording names
4. **Actual frame counts**: Use `wave.open().getnframes()` instead of calculating from file size
5. **Start/end sample positions**: Recorded in manifest using `round(seconds * 16000)`
6. **Mandatory verification**: All 8 checks passed before reporting completion

### Verification Evidence

- All 10 WAV files have unique SHA256 hashes
- No duplicate content across samples
- PCM content verified to match original decoded audio exactly
- All frame counts match expected values

## Constraints Honored

✅ No automatic decision about which digit to delete  
✅ User will perform manual listening and judgment  
✅ No CTC re-running  
✅ No ASR re-running  
✅ No new samples studied  
✅ No full scans performed  
✅ No fix rules designed  
✅ No modifications to production code, third-party libraries, or historical artifacts  
✅ No dependency installations  
✅ No subagents launched  
✅ Continuous decoded audio (no concatenation, processing, or normalization)  
✅ Independent directories for each sample  
✅ All 8 mandatory verification checks passed  

## Next Steps

1. Listen to all 10 WAV files in their respective subdirectories
2. Compare the two digit occurrences for each sample
3. Determine which occurrences are genuine digit pronunciations
4. Decide which occurrences should be retained or removed
5. Document findings for potential pipeline improvements

---

**Generated**: 2026-12-13  
**Round**: 10 V2 - Duplicate Digit Acoustic Review  
**Status**: ✅ COMPLETE AND VERIFIED  
**Verification**: All 8 mandatory checks passed
