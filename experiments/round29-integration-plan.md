# Round 29 Integration Plan: Acoustic Local Realignment Shadow Mode

**Date**: 2026-12-14
**Status**: Round 29C — corrected after Round 29B audit rejection
**Supersedes**: Round 29A plan content in this file (rejected); Round 28 architecture
investigation report is retained unchanged as history.

---

## 0. What Round 29B Rejected, and What Changed

Round 29A was rejected. This revision records the four concrete defects and the
correction for each, so the rejected content is not silently reintroduced.

| # | Round 29A defect | Source evidence | Round 29C correction |
|---|---|---|---|
| 1 | Fabricated `PipelineContext` fields (`context.audio`, `context.alignment`, `context.transcript`, `context.subtitles`) | `src/jp_learning_platform/domain/models.py:411-421` — `PipelineContext` has exactly `run_id`, `document`, `working_directory` | Observer reads only `context.document.subtitles` / `context.document.segments`. No fabricated fields. |
| 2 | Shadow Stage inserted into `_stages()` before `SubtitleValidatorStage` | `subtitle_pipeline_runner.py:829-927` — `_stages()` output feeds `_cumulative_stage_fingerprints()` (`:992-1034`), which hashes *every* stage in order | Observer lives entirely outside `_stages()`. It is called by the runner **after** the writer stage completes. |
| 3 | Independent shadow cache namespace + `review_index` bypass | Cache namespace is the production contract at `__main__.py:465`; `review_index` is the bypass set at `subtitle_pipeline_runner.py:~718` | No new cache. No `review_index` change. Observer writes one standalone JSON report; it never reads or writes `LocalPipelineContextCache`. |
| 4 | Phase 2 review DB, Phase 3 repair stage, Phase 4 metrics dashboard in scope | Round 29B scope ruling | Moved to "Explicitly Out Of Scope" (§7). This round ships Shadow Mode only. |

Additionally, Round 29A proposed a tolerance band ("<5% incorrect repairs in
Phase 3"). Round 29B set zero incorrect repairs and zero new issues as hard
criteria with **no** percentage tolerance. Low coverage is acceptable; a
tolerance band is not.

---

## 1. Verified Production Contracts (read from source, not assumed)

These are the facts the implementation must build on. Each was read directly.

### 1.1 `PipelineContext` — `domain/models.py:411-421`

```python
run_id: str
document: Document
working_directory: Path
```

There is **no** `audio`, `alignment`, `transcript`, or `subtitles` attribute on
the context. Subtitles are reached at `context.document.subtitles`.

### 1.2 `Subtitle` — `domain/models.py:335+`

```python
index: int
text: str
time_range: TimeRange
source_sentence_index: int | None
start_char: int | None
end_char: int | None
```

`start_char`/`end_char` are a half-open Unicode code-point interval **inside the
source sentence text** named by `source_sentence_index`, and are either both
set or both `None` (legacy cues built without source tracking). This identity
triple is the only way to trace a final subtitle back to a source sentence.

### 1.3 `Sentence` — `domain/models.py:~253`

```python
text: str
time_range: TimeRange
words: tuple[Word, ...]
learning_words: tuple[LearningWord, ...]
...
```

`__post_init__` enforces that every word falls inside the sentence time range.

### 1.4 `StageResult` — `workflow/runtime.py`

Fields are `stage_name`, `context`, `data`. There is no other shape.

### 1.5 Runner execution paths — `subtitle_pipeline_runner.py`

Four distinct paths each write official output, and the Observer must cover
each **exactly once** per input file:

| Path | Location | Observer trigger |
|---|---|---|
| Uncached | `_execute_uncached` `:407` | after `self._execute_stages((writer_stage,), ...)` `:462` |
| Cached, no video | `_execute_cached` `:464` | after writer stage inside `work_lock` `:517` |
| Cached video | `_execute_cached_video` `:519` | after writer stage |
| Cache hit (full/partial) | `_resume_cached_processing` | covered by the cached paths above; the writer stage always runs even on a full hit, which is why full-cache-hit Shadow Reports are still produced |

The writer stage is the **last** element of `_stages()`, and it is executed
separately from the processing stages on every path. That is the natural,
non-invasive observer seam: run the observer after the writer stage returns,
outside `work_lock`.

### 1.6 Audio that production alignment actually uses

- `FFmpegAudioNormalizer` — `infrastructure/pipeline_cache.py:154` — fixes
  `DEFAULT_NORMALIZED_SAMPLE_RATE = 16_000` (`:27`),
  `DEFAULT_NORMALIZED_CHANNELS = 1` (`:28`),
  `DEFAULT_NORMALIZATION_VERSION = "pcm-s16le-mono-16000-v1"` (`:29`), writing
  `<cache>/audio/<digest>/<version>.wav`.
- **Correction to an earlier assumption**: normalized audio is *not* driven by
  the aligner. `_stage_requires_normalized_audio()`
  (`subtitle_pipeline_runner.py:1037-1041`) inspects `stage.aligner` then
  `stage.transcriber` for `requires_normalized_audio`, and both
  `WhisperXAlignerAdapter` (`whisperx_aligner.py:72`) and
  `PassthroughWhisperXAligner` (`:48`) explicitly return `False` — asserted by
  `tests/test_whisperx_alignment_stage.py:230` and
  `tests/test_subtitle_quality_adapters.py:81`. Neither aligner triggers
  normalization, and `FasterWhisperTranscriber` does not define the attribute at
  all (so `getattr(..., False)` applies).
- Consequence: for the audio-only path the production aligner generally sees the
  **original input file**, not normalized PCM. Normalization is entered through
  the **video** path, where `_extract_video_audio()`
  (`subtitle_pipeline_runner.py:416`, `:472`) always produces an intermediate
  audio file first.
- The aligner calls `whisperx.load_audio(str(request.source_path))`
  (`whisperx_aligner.py:86`) on whatever path the runner bound at that point.

Therefore the Observer must resolve the audio file that was **actually bound
during the run** rather than assuming the normalized path, and must record
which file it used and its SHA-256. Mixing raw video time, normalized audio
time, and local window time is forbidden; the Observer reports the coordinate
frame it used explicitly instead of inferring it.

### 1.7 Model lifecycle

- `WhisperXAligner._load_model` (`whisperx_aligner.py:187-195`) caches
  `_align_model`/`_metadata` on the instance, so a live aligner already holds
  its model after the alignment stage ran.
- On a cache hit the alignment stage may not run, so **no** model instance
  exists. In that case the Observer may initialize **once**, record why, and
  record the load count. Per-candidate reloads and per-candidate full re-decodes
  are forbidden.
- `FFmpegAudioNormalizer.normalize()` is idempotent and file-cached: it returns
  early when the output already exists (`pipeline_cache.py:178-180`). Reusing it
  costs one stat, not a re-decode.

---

## 2. Confirmed Blocker: Real CTC Anchor Is Not Available in Production

This is reported as a blocker with source evidence, per the Round 29B
instruction not to work around it by simplifying the algorithm.

**Finding**: production has no access to CTC token-level evidence.

**Evidence**:

1. `grep -rn "char_start\|char_end\|char_alignments" src/jp_learning_platform/`
   → **0 matches**.
2. `grep -rn "trellis\|backtrack\|emission\|blank_id" src/jp_learning_platform/`
   → **0 matches**.
3. `infrastructure/whisperx_aligner.py:90` calls
   `whisperx.align(spans, align_model, metadata, audio, self.device)` and does
   **not** pass `return_char_alignments=True`.
4. WhisperX does support it: `whisperx.alignment.align` accepts
   `return_char_alignments: bool = False`. Prior rounds used it —
   `experiments/round8-ctc-contrast-031-038/run_ctc_contrast.py:101`,
   `experiments/round9-digit-duration-inflation/trace_full_sentence_alignment.py:163`.
5. `_to_domain_segments()` then keeps only word-level `start`/`end`; the
   per-character frames and probabilities are discarded.
6. `WhisperXAlignment` (`workflow/whisperx_alignment_stage.py:72-77`) carries
   only `source_path`, `segments`, `phase_timings`. There is no field in which
   CTC evidence could already be travelling.

**Consequence for this round**: the adapter chain
`final Subtitle → source Sentence/Word → PCM local window → CTC anchor →
acoustic candidates → features + CTC competition → V2-A ranking → V2-B risk
hints` **cannot be completed end-to-end** with real evidence.

**Decision**: do **not** fabricate anchors, probabilities, or confidence, and do
not remove the CTC stage from the algorithm to make the chain "pass". The
Observer therefore emits `BLOCKED` with `anchor_source: "UNAVAILABLE"` for every
candidate whose ranking requires CTC evidence, and records the blocker reason
verbatim in the report. Acoustic-only stages (window building, region
detection, candidate generation, head/tail features) may still run and be
reported, but any ranking that the frozen V2-A `rank()` gates on
`ctc_status == 'OK'` will yield `MISSING_BOUNDARY_EVIDENCE` / `ABSTAIN`, which
is the honest outcome and must not be relabeled.

**Options for unblocking (require a decision; not implemented here)**:
- Pass `return_char_alignments=True` in the aligner and extend
  `WhisperXAlignment` with a CTC evidence field. This changes the aligner's
  return contract and therefore `_stable_configuration()`-driven fingerprints —
  it must be a separately reviewed change, not part of a shadow-mode rollout.
- Reconstruct evidence in the Observer by re-running `whisperx.align()` with
  char alignments enabled. This is a **new model inference** per file and a
  second decode; it is out of scope for a read-only shadow observer and must be
  explicitly authorized.

---

## 3. Frozen Experiment Assets: Provenance

Files confirmed to exist locally. SHA-256 prefixes recorded so a future round
can prove the source has not drifted.

| File | SHA-256 (first 16) | Role |
|---|---|---|
| `experiments/round26-local-acoustic-realigner/acoustic_core.py` | `f230bd89e1ac3611` | `LocalWindowBuilder`, `AcousticRegionDetector`, `AcousticSpanCandidateGenerator` |
| `experiments/round26-local-acoustic-realigner/ctc_core.py` | `3c07d279f31c085b` | CTC core (not reachable from production, see §2) |
| `experiments/round27a-fix-acoustic-candidate-benchmark/candidate_generation.py` | `ca68699336c44e09` | Integer sample coordinates, candidate generation |
| `experiments/round27a-fix-acoustic-candidate-benchmark/pcm_preflight.py` | `c352e56f93ecbf37` | PCM validation, `RATE = 16000` |
| `experiments/round27a-fix-acoustic-candidate-benchmark/candidate_feature_diagnostics.py` | `2f24704b7bdd3827` | Multi-scale probes `PROBE_MS = (10, 20, 40, 80)` |
| `experiments/round28-candidate-competition/round28g_shadow_ranker.py` | `4b83491bacbcec69` | V2-A `rank()`, always `ABSTAIN` |
| `experiments/round28-candidate-competition/round28e_candidate_selector_v1.py` | `2a3889e2618daf97` | V1 `choose()` — pure helpers only |

**Reuse rules**:

- `experiments/` is frozen. No edits to any file above.
- Pure algorithms may be migrated into production only with source provenance
  (path + SHA-256) recorded in the migrated module, and only after proving
  behavioral equivalence before/after migration.
- `round26 acoustic_core.py` has no fixture or `sample_id` coupling (numpy +
  torch only) and is directly migratable.
- `round27a candidate_generation.py` imports `pcm_preflight`'s `MANIFEST`,
  `RATE`, `RECOVERY_SCOPE`, `PCMCache`. Only its coordinate/algorithm logic is
  transferable, not its module-level state.
- V1 `choose()` must **never** be called to authorize anything. V1 `run()`
  requires four input JSON files (joint, alias, pilot, review) plus a pool SHA
  and consumes human labels; the `run()`/replay entry points must not be invoked
  from production. Only pure validation helpers may be extracted.
- V2-A `rank()` compares `head_rms_80 + tail_rms_80` and returns
  `action='ABSTAIN'` unconditionally. It is a measurement, never a decision.

---

## 4. Round 29C Implementation Scope

### 4.1 In scope

1. `--acoustic-shadow-mode` CLI flag, **default off**.
2. A read-only Shadow Observer service, invoked by `SubtitlePipelineRunner`
   after the official subtitle is written, on all four execution paths, each
   file observed exactly once.
3. A production evidence adapter that maps a final `Subtitle` to its source
   `Sentence`/`Word` and to an integer-sample PCM window in the normalized
   audio file.
4. Migration of the frozen pure algorithms listed in §3, with provenance and an
   equivalence test.
5. One independent JSON report per run plus original and candidate audio
   preview files.
6. Regression tests for the acceptance criteria in §6.

### 4.2 Explicitly out of scope

- Any automatic repair stage.
- Any change to subtitle timestamps.
- Review database, review workflow, metrics dashboard.
- Feature-flag service.
- New model research, new scoring formulas, new thresholds.
- New MFA or phoneme research.
- Any modification to `_stages()`, `_cumulative_stage_fingerprints()`,
  `_stable_configuration()`, `review_index`, or the cache read/write logic.
- Any modification to `LocalPipelineContextCache`, `artifact_store.py`, or
  `workflow/progress.py`.

### 4.3 Observer placement

```
_execute_uncached / _execute_cached / _execute_cached_video
        └─ ... processing stages ...
             └─ writer stage  ── official output written ──┐
                                                           │
                        AcousticShadowObserver.observe() ◄─┘
                          (read-only; exceptions contained)
```

The observer is not a `Stage`. It has no `name`, is absent from `_stages()`,
and contributes nothing to any fingerprint. Disabling the flag removes every
reference to it from the hot path.

### 4.4 Failure containment

`observe()` is wrapped so that **no** exception escapes to the runner. Every
failure is recorded in the report as `ERROR` with the exception type and
message. Missing evidence is recorded as `BLOCKED` with a reason. Neither path
may alter the already-written official output.

---

## 5. Report Contract

Every final subtitle receives exactly one of:

| Status | Meaning |
|---|---|
| `SKIPPED` | Not analyzed (e.g. flag off mid-run, no source mapping) |
| `ANALYZED` | Evidence gathered and algorithm applied |
| `BLOCKED` | Required evidence unavailable (see §2) |
| `ERROR` | Observer raised; production unaffected |

Each record contains: subtitle identity (`index`, `source_sentence_index`,
`start_char`, `end_char`), text, integer sample range, source sentence and char
ranges, trigger reason, anchor source, candidate ranges, generation basis,
PCM/WAV SHA-256, head/tail features, CTC evidence (present or `UNAVAILABLE`),
ranking result, and risk status.

Interpretation rules that must be stated in the report itself:

- **RISK ≠ confirmed truncation.**
- **UNKNOWN ≠ safe.**
- **rank 1 ≠ complete.**

The best pending-review candidate may be recorded, but `automatic_action` is
always `ABSTAIN`.

---

## 6. Acceptance Criteria (each must be actually run, not asserted)

1. Shadow off → behavior byte-identical to baseline.
2. Shadow on → official JSON/SRT byte-identical to baseline.
3. Production stage list and all cumulative fingerprints unchanged.
4. Caches written before this change remain readable.
5. A full cache hit still produces a Shadow Report.
6. An injected Observer failure does not affect production output.
7. No repeated model loads and no full audio re-decodes per candidate.
8. All existing regression and frozen experiment tests still pass.
9. No special-casing of sample, text, or recording identifiers.

Historical tests may not be edited to make the new implementation pass.

---

## 7. Status

- §1 verified from source.
- §2 is a **blocking** finding requiring a decision before the adapter chain
  can complete; it is not worked around in code.
- §3 provenance recorded.
- §4-§6 define the work for Round 29C.
