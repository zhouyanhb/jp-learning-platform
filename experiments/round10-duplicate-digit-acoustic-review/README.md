# Round 10: Duplicate Digit Acoustic Review Materials

## Overview

This directory contains 10 WAV files for manual acoustic review of duplicate digit occurrences in two samples. These files are generated for human listening to determine which digit occurrences should be retained or removed.

**No automatic decision is made** - the user will perform manual listening and judgment.

## Generated Files

### Sample_026 (2016年07月N2听力)

Target: Duplicate digit "2" at position 201

| File | Time Range | Duration | Purpose |
|------|-----------|----------|---------|
| `context.wav` | 1766.310s - 1773.500s | 7190ms | Full context around the digit occurrence |
| `first_01.wav` | 1768.310s - 1768.710s | 400ms | First occurrence of digit "2" |
| `second_01.wav` | 1768.710s - 1768.770s | 60ms | Second occurrence (production timestamp) |
| `second_02.wav` | 1768.710s - 1769.874s | 1164ms | Second occurrence (CTC refined timestamp) |
| `combined_01.wav` | 1768.310s - 1768.770s | 460ms | Combined first + second occurrences |

**Sentence**: "2 用事が終わったらまた来れば"

### Sample_030 (2015年12月N2听力)

Target: Duplicate digit "1" at position 332

| File | Time Range | Duration | Purpose |
|------|-----------|----------|---------|
| `context.wav` | 1907.040s - 1913.621s | 6581ms | Full context around the digit occurrence |
| `first_01.wav` | 1909.040s - 1909.440s | 400ms | First occurrence of digit "1" |
| `second_01.wav` | 1909.440s - 1909.520s | 80ms | Second occurrence (production timestamp) |
| `second_02.wav` | 1909.440s - 1910.621s | 1181ms | Second occurrence (CTC refined timestamp) |
| `combined_01.wav` | 1909.040s - 1909.520s | 480ms | Combined first + second occurrences |

**Sentence**: "1 ーグルトの味の評判 2 ーグルトの蓋の改良"

## Audio Specifications

- **Sample rate**: 16 kHz
- **Channels**: 1 (mono)
- **Format**: PCM WAV (16-bit signed integer)
- **Processing**: None (no concatenation, noise reduction, speed change, silence removal, or normalization)
- **Source**: Continuous decoded audio from original MP3 files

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

## Source Information

### Sample_026
- **Source file**: `input/source/2016年07月N2听力.mp3`
- **SHA256**: `e56464f94c280d3aa095d41825794061fd54c1eed15d4c431352c49e489ab0ff`
- **Total duration**: 2542.034s

### Sample_030
- **Source file**: `input/source/2015年12月N2听力.mp3`
- **SHA256**: `628f95d3de17a5e271c47babd525d9d41f626427fc3bb10e60ced070e992fe3d`
- **Total duration**: 3118.056s

## Manifest

See `manifest.json` for complete metadata including:
- Source file paths and SHA256 hashes
- Generated file paths and SHA256 hashes
- Exact time ranges and sample counts
- Audio specifications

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

## Next Steps

1. Listen to all 10 WAV files
2. Compare the two digit occurrences for each sample
3. Determine which occurrences are genuine digit pronunciations
4. Decide which occurrences should be retained or removed
5. Document findings for potential pipeline improvements

---

**Generated**: 2026-12-13  
**Round**: 10 - Duplicate Digit Acoustic Review  
**Status**: Awaiting manual listening and judgment
