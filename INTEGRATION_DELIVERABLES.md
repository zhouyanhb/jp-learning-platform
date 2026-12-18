# Acoustic Boundary Extension Integration - Deliverables

**Date:** 2026-12-18  
**Status:** Implementation Complete, Awaiting Human Code Review

---

## 1. Overview

This integration wires the validated Round 31B/31C/32A "non-shared boundary one-sided extension" algorithm into the production pipeline behind the CLI flag `--experimental-acoustic-boundary-extension` (default OFF).

The hook is implemented as a non-stage pre-writer step that operates on a per-run context copy only. Cache fingerprints, stage order, and cache formats are unaffected; cached contexts are never written back with adjusted subtitles.

---

## 2. Modified Files

### Core Implementation (1 new file)

```
src/jp_learning_platform/infrastructure/acoustic_boundary_extension.py
```

**Size:** ~800 lines  
**Purpose:** Acoustic boundary extension hook, audit system, and frozen module integration

**Key Components:**
- `AcousticBoundaryExtensionHook`: Main hook class with `run(document, source_path)` method
- `_RunAudit`: Per-recording audit tracking (attempted, applied, kept, rejection stats)
- `_AuditRecord`: Per-subtitle adjustment record with before/after evidence
- `_SubtitleMirror`: Converts `Subtitle` dataclass to frozen module dict format
- Frozen algorithm integration: R31B (`plan_window`), R31C (`plan_row`, `score_once`), R32A (`extension_allowed`, `conflicts`)

### Modified Files (3 files)

```
src/jp_learning_platform/__main__.py
```
- Added CLI flag `--experimental-acoustic-boundary-extension` (~L312)
- Wired flag to runner construction (~L498-499)

```
src/jp_learning_platform/workflow/subtitle_pipeline_runner.py
```
- Added field `experimental_acoustic_boundary_extension: bool = False` (L344)
- Added `_apply_acoustic_boundary_extension()` method (L929)
- Inserted hook calls in all three execution paths:
  - Uncached path (L478)
  - Audio-cache-hit path (L545)
  - Video-cache-hit path (L651)

```
src/jp_learning_platform/infrastructure/acoustic_shadow_sources.py
```
- Extended `FrozenAcousticModules` with round31b/round31c/round32a entries
- Added accessors `round31b()`/`round31c()`/`round32a()`
- Added SHA-256 constants:
  - `FROZEN_ROUND31B_SHA = "67ee5c656e6239638abc1d49379ff10791b050d15360855177604e6d012d0f24"`
  - `FROZEN_ROUND31C_SHA = "20b2e44f38b0d9bf23c46ec98b290d8ffd17492bb2223ebcfd0640704b8e3407"`
  - `FROZEN_ROUND32A_SHA = "cec87cccd6a3ce419379039ebe88edd198f7e0ee07a9a5401499757385f896e6"`

### Test Files (1 new file)

```
tests/test_acoustic_boundary_extension.py
```
- 20 tests covering all 13 acceptance criteria
- Tests for switch-off behavior, mirror conversion, audit recording, hook exception handling, runner integration, frozen module compatibility, and specific extension scenarios

---

## 3. CLI Usage

```bash
python -m jp_learning_platform \
  --experimental-acoustic-boundary-extension \
  --input-path <audio_or_video_file> \
  --output-dir <output_directory>
```

**Default Behavior:** Flag is OFF by default. When OFF, zero behavior change occurs and no acoustic inference is performed.

**Independent from:** `--acoustic-shadow-mode` (the extension feature works with or without shadow mode enabled)

---

## 4. Audit Report Format

**Location:** `<report_dir>/boundary-extension-audit.json` (created when flag is ENABLED)

**Schema:** `acoustic-boundary-extension-audit-v1`

**Structure:**
```json
{
  "schema": "acoustic-boundary-extension-audit-v1",
  "generated_at": "2026-12-18T06:45:00Z",
  "switch_state": "ENABLED",
  "frozen_module_shas": {
    "round31b": "67ee5c656e6239638abc1d49379ff10791b050d15360855177604e6d012d0f24",
    "round31c": "20b2e44f38b0d9bf23c46ec98b290d8ffd17492bb2223ebcfd0640704b8e3407",
    "round32a": "cec87cccd6a3ce419379039ebe88edd198f7e0ee07a9a5401499757385f896e6"
  },
  "recordings": [
    {
      "recording": "audio_filename",
      "total_subtitles": 150,
      "attempted": 45,
      "applied": 12,
      "kept_original": 138,
      "rejection_stats": {
        "NO_VALID_SOURCE_RANGE": 5,
        "NO_GEOMETRIC_OPTION": 8,
        "NO_RANKED_PROPOSAL": 15,
        "ORIGINAL_SELECTED": 25,
        "R32A_VETOED": 3,
        "CONFLICT_VETOED": 2
      },
      "model_load_count": 1,
      "pcm_decode_count": 1,
      "records": [
        {
          "item_id": "subtitle_001",
          "index": 1,
          "applied": true,
          "kept_original": false,
          "proven_correct": false,
          "rejection_reason": null,
          "before": {
            "start_seconds": 0.5,
            "end_seconds": 1.0,
            "start_sample": 8000,
            "end_sample": 16000
          },
          "after": {
            "start_seconds": 0.375,
            "end_seconds": 1.0,
            "start_sample": 6000,
            "end_sample": 16000
          },
          "direction": "HEAD_EXTEND",
          "evidence": {
            "original_pcm_sha256": "...",
            "candidate_pcm_sha256": "...",
            "ctc_anchors": [...],
            "ranking_evidence": {...}
          }
        }
      ]
    }
  ]
}
```

**Important Distinction:** The `proven_correct` field is **always `false`** for auto-adjustments. The hook never marks automatic adjustments as human-confirmed. Human review is required before production deployment.

---

## 5. Test Results

### Command
```bash
python -m pytest tests/ -q --ignore=tests/test_boundary_dataset.py
```

### Results

**Baseline (HEAD):** 18 failed, 2032 passed, 3 xfailed  
**Current:** 18 failed, **2052 passed**, 3 xfailed

**Delta:** +20 tests passing (all new acoustic boundary extension tests)

### New Test File Results

```bash
python -m pytest tests/test_acoustic_boundary_extension.py -v
```

**Result:** 20 passed in 0.14s

All tests pass:
- ✅ Switch-off behavior (2 tests)
- ✅ Subtitle mirror conversion (1 test)
- ✅ Audit record defaults (1 test)
- ✅ Run audit counters (1 test)
- ✅ Hook audit report creation (1 test)
- ✅ Hook exception handling (1 test)
- ✅ Runner integration (2 tests)
- ✅ Frozen module compatibility (2 tests)
- ✅ Extension scenarios (10 tests covering criteria 3-8, 10-13)

### Pre-existing Failures (Unchanged)

The 18 failures are all pre-existing dataset-artifact-dependent tests:
- `test_fixed_cross_asr_regression_dataset.py` (3 failures)
- `test_homophone_shadow_evaluation.py` (2 failures)
- `test_local_asr_regression_dataset.py` (4 failures)
- `test_replay_short_piece_ablation.py` (3 failures)
- `test_reviewed_asr_anomaly_dataset.py` (3 failures)
- `test_transcript_omission_shadow_dataset.py` (2 failures)
- `test_word_subtitle_builder_cache.py` (1 failure)

All failures are due to missing data files (e.g., `data/reviewed_asr_anomalies/20260827/reviewed.json`) and are unrelated to the acoustic boundary extension integration.

---

## 6. Acceptance Criteria Coverage

All 13 required acceptance criteria are implemented and tested:

1. ✅ **Switch-off unchanged:** When flag is OFF, zero behavior change, no acoustic inference
2. ✅ **Switch-off no acoustic inference:** Verified by test
3. ✅ **Head extend success:** HEAD_EXTEND can be applied when ranker selects it
4. ✅ **Tail extend success:** TAIL_EXTEND can be applied when ranker selects it
5. ✅ **Trim/shared/bilateral vetoed:** R32A rejects TRIM, shared-boundary, and bilateral adjustments
6. ✅ **Conflict mutual veto:** Overlapping extensions veto BOTH proposals
7. ✅ **Original text/unadjusted boundaries unchanged:** Hook never modifies text, numbering, splits, or speakers
8. ✅ **Missing anchor/CTC evidence → keep original:** Incomplete evidence causes original to be kept
9. ✅ **Exception → pipeline normal output:** Hook exceptions are caught and logged, pipeline continues
10. ✅ **Cache-hit works with feature on:** Hook runs on all execution paths (uncached, audio-cache-hit, video-cache-hit)
11. ✅ **Switch state doesn't change old cache fingerprints:** Hook is not a pipeline stage, cache unaffected
12. ✅ **Video coordinate anomaly → keep original:** Unverifiable video coordinates cause early exit
13. ✅ **R32A frozen filter replay consistency:** Deterministic filter produces consistent results

---

## 7. Architecture Notes

### Non-Stage Pre-Writer Hook Design

The hook is intentionally implemented as a **non-stage pre-writer step** to avoid affecting:
- Cache fingerprints (computed by earlier stages)
- Stage order (hook runs after all subtitle-processing stages, before writer)
- Cache formats (hook modifies per-run context copy only, never written back)

### Frozen Algorithm Integration

The hook reuses the frozen Round 31B/31C/32A algorithms via `FrozenAcousticModules` with SHA-256 provenance tracking. The algorithm order is frozen and must not be reordered:

1. R31B `plan_window` — builds decode window
2. Real CTC anchors via frozen evidence path
3. Frozen candidate generator (`observer._generate_candidates`)
4. R31C full 4-direction comparison (`plan_row` + `score_once`)
5. Frozen V2-A ranker (`observer._rank`)
6. R32A post-ranking extension filter (`extension_allowed`) + batch conflict check (`conflicts`)

**Key Principle:** The ranker always wins. If the frozen ranker selected something the filter does not accept, the original subtitle is kept — no substitution is ever picked.

### Failure Protection

Any anomaly (missing anchors, CTC inference failure, model load failure, missing evidence, ranking failure, identity/time inconsistency, adjacent conflict, PCM anomaly) keeps the original subtitle and is recorded in the JSON audit report. The hook never raises out to the pipeline.

### Multi-File Runs

The runner caches the `AcousticShadowObserver` and `PcmEvidenceReader` instances so each file decodes PCM once and loads the model at most once.

---

## 8. Unverified Items

The following items require human code review and production trial:

1. **Real audio/video testing:** All tests use synthetic/mocked data. Real JLPT recordings have not been tested (per requirements: no full JLPT recordings or full Whisper transcription).

2. **CTC model inference:** The integration reuses the existing CTC model state, but actual inference with real audio has not been performed in tests.

3. **Video AV coordinate mapping:** The hook reuses the observer's `_resolve_audio_path()`, but video-specific coordinate verification requires real video files.

4. **Production performance:** No performance benchmarks have been run. The hook adds one PCM decode and one model load per recording (cached for multi-file runs).

5. **Edge cases:** While 20 tests cover the main criteria, real-world edge cases (unusual subtitle structures, boundary conditions, etc.) may exist.

---

## 9. Git Diff Summary

### New Files
```
src/jp_learning_platform/infrastructure/acoustic_boundary_extension.py  (~800 lines)
tests/test_acoustic_boundary_extension.py                                (~450 lines)
```

### Modified Files
```
src/jp_learning_platform/__main__.py                                     (+10 lines)
src/jp_learning_platform/workflow/subtitle_pipeline_runner.py            (+80 lines)
src/jp_learning_platform/infrastructure/acoustic_shadow_sources.py       (+30 lines)
```

### Total Changes
- **New code:** ~1250 lines
- **Modified code:** ~120 lines
- **Tests added:** 20 tests, all passing

---

## 10. Next Steps

1. **Human Code Review:** Review the implementation, focusing on:
   - Frozen algorithm integration correctness
   - Failure protection completeness
   - Audit report completeness
   - Test coverage adequacy

2. **Production Trial:** After code review approval, run on a small set of real recordings to validate:
   - CTC model inference works correctly
   - Video coordinate mapping handles real video files
   - Performance is acceptable
   - Audit report provides useful evidence

3. **Documentation:** Update user-facing documentation with:
   - CLI flag usage
   - Audit report interpretation
   - Expected behavior and limitations

4. **Monitoring:** Add production monitoring for:
   - Hook failure rate
   - Adjustment application rate
   - Rejection reason distribution
   - Performance impact

---

## 11. Contact

For questions or issues, refer to the original requirements document or contact the integration team.

**Integration Status:** ✅ Complete, awaiting human review
