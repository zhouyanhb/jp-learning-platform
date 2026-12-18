# Round 25A: LocalAcousticRealigner Core Evaluation Benchmark

## Overview

This benchmark dataset provides 4 independent samples with manually annotated candidates for evaluating the LocalAcousticRealigner component.

## Statistics

- **Total Samples**: 4
- **Total Candidates**: 20
- **Source Experiments**: 5 (round19b, round20, round21, round22, round24)

## Samples

### Sample 028 (3 candidates)
- **Source**: 2014年12月N2听力.mp3
- **Target**: 二
- **Candidates**: candidate_1pct, candidate_3pct, candidate_5pct
- **Annotations**: All candidates complete, no extra speech
- **Source**: round19b-acoustic-region-v2

### Sample 026 (5 candidates)
- **Source**: 2016年07月N2听力.mp3
- **Target**: 2
- **Candidates**: 
  - baseline_02 (truncated_end)
  - baseline_01_union (complete)
  - candidate_1pct, candidate_3pct, candidate_5pct (all complete)
- **Source**: round20-acoustic-span-generalization

### Sample 030 (7 candidates)
- **Source**: 2015年12月N2听力.mp3
- **Target**: 1
- **Candidates**:
  - baseline_02 (truncated_end)
  - baseline_01_union (complete)
  - candidate_1pct, candidate_3pct, candidate_5pct (all truncated_end from Round 21)
  - region_next (partial_target)
  - candidate_anchor_next (complete)
- **Sources**: round21, round22, round23

### Sample 103 (5 candidates)
- **Source**: 2016年07月N2听力.mp3
- **Target**: ありがとうございます
- **Candidates**:
  - baseline_01_left (truncated_start_end)
  - baseline_01_union (truncated_start)
  - candidate_1pct, candidate_3pct, candidate_5pct (all complete)
- **Source**: round24-multichar-span-recovery

## Files

- `benchmark_manifest.json`: Main benchmark manifest with all samples and candidates
- `build_benchmark.py`: Script to generate and verify the benchmark
- Each candidate includes: audio_path, start_time, end_time, duration_ms, sha256, span_completeness, extra_speech, source_experiment

## Verification

All verifications passed:
- ✓ 4 independent samples
- ✓ All 20 candidate audio files exist
- ✓ Time ranges extracted from actual experiment artifacts
- ✓ Manual annotations match specifications
- ✓ All evidence paths exist
- ✓ All required fields present in manifest

## Usage

The benchmark manifest can be used directly for LocalAcousticRealigner evaluation:

```python
import json

with open('benchmark_manifest.json') as f:
    benchmark = json.load(f)

for sample in benchmark['samples']:
    for candidate in sample['candidates']:
        # Evaluate candidate using audio_path, start_time, end_time
        # Compare against span_completeness and extra_speech annotations
        pass
```
