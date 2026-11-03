# Session Log

> Append only.
> Never rewrite history.

---

# Session 001

Date

2026-07-16

Roadmap

Commit0001 Repository Initialize

Summary

Initialized repository foundation.

Changes

- Python project configuration
- pyproject.toml
- Package entrypoint
- README
- CHANGELOG
- GitHub Actions CI
- Initial tests

Validation

- compileall ✔
- package entry ✔
- pytest (2 passed)

Commit

d96937b

```
chore(repository): initialize project foundation
```

---

# Session 002

Date

2026-07-16

Roadmap

Commit0002 Architecture

Summary

Established project architecture and package boundaries.

Changes

- Architecture documentation
- Layer namespaces
- Architecture metadata
- Architecture tests

Validation

- compileall ✔
- package entry ✔
- pytest (11 passed)

Commit

6101aba

```
docs(architecture): define project boundaries
```

---

# Session 003

Date

2026-07-16

Roadmap

Commit0003 Domain Models

Summary

Implemented immutable domain models for the subtitle pipeline.

Changes

Added

- TimeRange
- Word
- Sentence
- Subtitle
- Segment
- Document
- PipelineContext

Documentation

- docs/domain-models.md

Tests

- test_domain_models.py

Validation

- compileall ✔
- package entry ✔
- pytest (21 passed)

Commit

fd0176a

```
feat(domain): add core subtitle models
```

---

# Session 004

Date

2026-07-16

Roadmap

Commit0004 Domain Services

Summary

Implemented domain services for model construction, document validation, and
the document repository boundary.

Changes

Added

- DomainModelFactory
- DocumentValidator
- ValidationResult
- ValidationIssue
- ValidationCode
- DomainValidationError
- DocumentRepository

Documentation

- docs/domain-services.md

Tests

- test_domain_services.py

Validation

- compileall ✔
- package entry ✔
- pytest (28 passed)

Commit

created by this commit

```
feat(domain): implement domain services
```

---

# Session 005

Date

2026-07-16

Roadmap

Commit0005 Workflow Runtime

Summary

Implemented the workflow runtime for ordered pipeline stage execution.

Changes

Added

- Stage
- StageResult
- Pipeline
- Workflow
- ExecutionEngine
- create_pipeline

Documentation

- docs/workflow-runtime.md

Tests

- test_workflow_runtime.py

Validation

- compileall ✔
- package entry ✔
- pytest (36 passed)

Commit

created by this commit

```
feat(workflow): add workflow runtime
```

---

# Session 006

Date

2026-07-17

Roadmap

Commit0006 Tool Registry

Summary

Implemented the infrastructure tool registry for resolving external tool
adapters by name.

Changes

Added

- RegisteredTool
- ToolRegistry
- ToolRegistryError
- DuplicateToolError
- ToolNotFoundError

Documentation

- docs/tool-registry.md

Tests

- test_tool_registry.py

Validation

- compileall ✔
- package entry ✔
- pytest (43 passed)

Commit

created by this commit

```
feat(infrastructure): add tool registry
```

---

# Session 007

Date

2026-07-17

Roadmap

Commit0007 Plugin System

Summary

Implemented the plugin system for optional capability registration and
activation.

Changes

Added

- PluginMetadata
- PluginRegistration
- PluginContext
- Plugin
- PluginRegistry
- PluginRegistryError
- DuplicatePluginError
- PluginNotFoundError

Documentation

- docs/plugin-system.md

Tests

- test_plugin_system.py

Validation

- compileall ✔
- package entry ✔
- pytest (52 passed)

Commit

created by this commit

```
feat(plugins): add plugin system
```

---

# Session 008

Date

2026-07-17

Roadmap

Commit0008 Audio Loader

Summary

Implemented the infrastructure audio loader for supported local audio files.

Changes

Added

- AudioFormat
- LoadedAudio
- AudioLoader
- AudioLoaderError
- AudioFileNotFoundError
- UnsupportedAudioFormatError
- EmptyAudioFileError

Documentation

- docs/audio-loader.md

Tests

- test_audio_loader.py

Validation

- compileall ✔
- package entry ✔
- pytest (60 passed)

Commit

created by this commit

```
feat(infrastructure): add audio loader
```

---

# Session 009

Date

2026-07-17

Roadmap

Commit0009 Whisper Stage

Summary

Implemented the workflow Whisper stage for coordinating transcription through
an injected transcriber contract.

Changes

Added

- WhisperTranscriptionRequest
- WhisperTranscript
- WhisperTranscriber
- WhisperStage
- WhisperStageError
- InvalidWhisperTranscriberError
- InvalidWhisperTranscriptError

Documentation

- docs/whisper-stage.md

Tests

- test_whisper_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (68 passed)

Commit

created by this commit

```
feat(workflow): add whisper stage
```

---

# Session 010

Date

2026-07-17

Roadmap

Commit0010 WhisperX Alignment

Summary

Implemented the workflow WhisperX alignment stage for coordinating segment
alignment through an injected aligner contract.

Changes

Added

- WhisperXAlignmentRequest
- WhisperXAlignment
- WhisperXAligner
- WhisperXAlignmentStage
- WhisperXAlignmentStageError
- InvalidWhisperXAlignerError
- MissingWhisperSegmentsError
- InvalidWhisperXAlignmentError

Documentation

- docs/whisperx-alignment-stage.md

Tests

- test_whisperx_alignment_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (77 passed)

Commit

created by this commit

```
feat(workflow): add whisperx alignment stage
```

---

# Session 011

Date

2026-07-17

Roadmap

Commit0011 Qwen Repair

Summary

Implemented the workflow Qwen repair stage for coordinating aligned transcript
repair through an injected repairer contract.

Changes

Added

- QwenRepairRequest
- QwenRepair
- QwenRepairer
- QwenRepairStage
- QwenRepairStageError
- InvalidQwenRepairerError
- MissingAlignedSegmentsError
- InvalidQwenRepairError

Documentation

- docs/qwen-repair-stage.md

Tests

- test_qwen_repair_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (86 passed)

Commit

created by this commit

```
feat(workflow): add qwen repair stage
```

---

# Session 012

Date

2026-07-17

Roadmap

Commit0012 Subtitle Builder

Summary

Implemented the workflow subtitle builder stage for coordinating subtitle
construction from repaired transcript segments through an injected builder
contract.

Changes

Added

- SubtitleBuildRequest
- SubtitleBuild
- SubtitleBuilder
- SubtitleBuilderStage
- SubtitleBuilderStageError
- InvalidSubtitleBuilderError
- MissingSubtitleBuildSegmentsError
- InvalidSubtitleBuildError

Documentation

- docs/subtitle-builder-stage.md

Tests

- test_subtitle_builder_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (95 passed)

Commit

created by this commit

```
feat(workflow): add subtitle builder stage
```

---

# Session 013

Date

2026-07-17

Roadmap

Commit0013 Subtitle Merger

Summary

Implemented the workflow subtitle merger stage for coordinating built subtitle
merging through an injected merger contract.

Changes

Added

- SubtitleMergeRequest
- SubtitleMerge
- SubtitleMerger
- SubtitleMergerStage
- SubtitleMergerStageError
- InvalidSubtitleMergerError
- MissingSubtitlesToMergeError
- InvalidSubtitleMergeError

Documentation

- docs/subtitle-merger-stage.md

Tests

- test_subtitle_merger_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (104 passed)

Commit

created by this commit

```
feat(workflow): add subtitle merger stage
```

---

# Session 014

Date

2026-07-17

Roadmap

Commit0014 Readability Optimizer

Summary

Implemented the workflow readability optimizer stage for coordinating subtitle
readability optimization through an injected optimizer contract.

Changes

Added

- ReadabilityOptimizationRequest
- ReadabilityOptimization
- ReadabilityOptimizer
- ReadabilityOptimizerStage
- ReadabilityOptimizerStageError
- InvalidReadabilityOptimizerError
- MissingSubtitlesToOptimizeError
- InvalidReadabilityOptimizationError

Documentation

- docs/readability-optimizer-stage.md

Tests

- test_readability_optimizer_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (113 passed)

Commit

created by this commit

```
feat(workflow): add readability optimizer stage
```

---

# Session 015

Date

2026-07-17

Roadmap

Commit0015 Subtitle Validator

Summary

Implemented the workflow subtitle validator stage for coordinating optimized
subtitle validation through an injected validator contract.

Changes

Added

- SubtitleValidationRequest
- SubtitleValidation
- SubtitleValidator
- SubtitleValidatorStage
- SubtitleValidatorStageError
- InvalidSubtitleValidatorError
- MissingSubtitlesToValidateError
- InvalidSubtitleValidationError
- SubtitleValidationFailedError

Documentation

- docs/subtitle-validator-stage.md

Tests

- test_subtitle_validator_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (122 passed)

Commit

created by this commit

```
feat(workflow): add subtitle validator stage
```

---

# Session 016

Date

2026-07-17

Roadmap

Commit0016 Subtitle Writer

Summary

Implemented the workflow subtitle writer stage for coordinating validated
subtitle output through an injected writer contract.

Changes

Added

- SubtitleWriteRequest
- SubtitleWrite
- SubtitleWriter
- SubtitleWriterStage
- SubtitleWriterStageError
- InvalidSubtitleWriterError
- MissingSubtitlesToWriteError
- InvalidSubtitleWriteError

Documentation

- docs/subtitle-writer-stage.md

Tests

- test_subtitle_writer_stage.py

Validation

- compileall ✔
- package entry ✔
- pytest (130 passed)

Commit

created by this commit

```
feat(workflow): add subtitle writer stage
```

---

# Session 017

Date

2026-07-17

Roadmap

Commit0017 Release Version 1.0

Summary

Prepared the repository for the Version 1.0.0 subtitle pipeline release.

Changes

Updated

- Package metadata version
- Runtime package version fallback
- Changelog release section
- README release documentation
- Project state and roadmap completion state

Documentation

- docs/release-1.0.md

Tests

- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (130 passed)

Commit

created by this commit

```
chore(release): prepare version 1.0.0
```

---

# Session 018

Date

2026-07-17

Roadmap

Maintenance CLI Runnable Entrypoint

Summary

Made the package entrypoint visibly runnable by reporting release status and
version output from the command line.

Changes

Updated

- Package command line entrypoint
- README run instructions
- Changelog unreleased fixes
- Project state

Tests

- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (131 passed)

Commit

created by this commit

```
fix(cli): make package entrypoint runnable
```

---

# Session 019

Date

2026-07-17

Roadmap

Maintenance Local Audio SRT CLI

Summary

Implemented the first-stage local command line flow for generating SRT files
from a single audio file or a folder of audio files.

Changes

Added

- Local audio input discovery
- Subtitle pipeline request and result contracts
- Local audio-to-SRT workflow runner
- faster-whisper transcription adapter
- Word-aware subtitle builder adapter
- UTF-8 SRT subtitle writer adapter
- `transcribe` CLI command with `output/` as the default output directory

Documentation

- docs/local-audio-srt-cli.md
- README.md
- docs/architecture.md

Tests

- test_srt_subtitle_writer.py
- test_word_subtitle_builder.py
- test_subtitle_pipeline_runner.py
- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (141 passed)

Commit

created by this commit

```
feat(cli): add local audio srt generation
```

---

# Session 020

Date

2026-07-17

Roadmap

Maintenance ASR CLI Model Options

Summary

Added command line options for configuring faster-whisper model size, device,
and compute type during local audio SRT generation.

Changes

Added

- `--model-size`
- `--device`
- `--compute-type`

Documentation

- docs/local-audio-srt-cli.md
- README.md

Tests

- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (142 passed)

Commit

created by this commit

```
feat(cli): add asr model options
```

---

# Session 021

Date

2026-07-17

Roadmap

Maintenance Subtitle Quality CLI Stages

Summary

Connected the local audio SRT CLI to the full subtitle quality workflow while
keeping external WhisperX and Qwen model integrations optional.

Changes

Added

- WhisperX alignment adapter and pass-through alignment adapter
- Qwen repair adapter and pass-through repair adapter
- Local subtitle merger adapter
- Local readability optimizer adapter
- Domain subtitle validator adapter
- CLI options for WhisperX alignment and Qwen repair model selection
- Full quality stage wiring in the local subtitle pipeline runner

Documentation

- docs/local-audio-srt-cli.md
- docs/architecture.md
- README.md

Tests

- test_subtitle_pipeline_runner.py
- test_subtitle_quality_adapters.py
- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (149 passed)

Commit

created by this commit

```
feat(cli): wire subtitle quality stages
```

---

# Session 022

Date

2026-07-17

Roadmap

Maintenance CLI Progress Artifacts

Summary

Added per-file progress logging and per-stage JSON artifact persistence for
local audio SRT generation.

Changes

Added

- Workflow stage execution observer events
- Workflow progress and stage artifact recording contracts
- Console progress reporter for local CLI transcription
- JSON stage artifact store with ordered stage filenames
- Audio-loader and workflow stage progress recording in the subtitle runner
- CLI wiring for progress logs and `output/.work/` artifacts

Documentation

- docs/local-audio-srt-cli.md
- docs/workflow-runtime.md
- docs/architecture.md
- README.md
- CHANGELOG.md

Tests

- test_workflow_runtime.py
- test_pipeline_progress_artifacts.py
- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (156 passed)

Commit

created by this commit

```
feat(cli): add progress artifacts
```

---

# Session 023

Date

2026-07-18

Roadmap

Maintenance Qwen Repair Safety

Summary

Added a conservative safety layer for Qwen transcript repair so model output
cannot silently add or remove spoken content before subtitle construction.

Changes

Added

- Qwen repair safety decision model
- Qwen repair safety policy
- Candidate repair fallback to original aligned text when safety limits fail
- Prompt constraints against adding, deleting, rewriting, summarizing, or
  explaining content

Documentation

- docs/qwen-repair-stage.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_qwen_repair_safety.py

Validation

- compileall ✔
- package entry ✔
- pytest (161 passed)

Commit

created by this commit

```
feat(qwen): add repair safety policy
```

---

# Session 024

Date

2026-07-18

Roadmap

Maintenance Speaker Boundary Subtitles

Summary

Preserved internal speaker metadata through subtitle construction and quality
stages so short dialogue turns from different speakers remain separate while
SRT output stays label-free.

Changes

Added

- Optional speaker identifiers on word, sentence, segment, and subtitle domain
  models
- Speaker metadata propagation through Whisper, WhisperX, Qwen repair, subtitle
  building, merging, and readability optimization adapters
- Cross-speaker merge prevention in the conservative subtitle merger
- SRT writer coverage confirming speaker labels are not emitted

Documentation

- docs/domain-models.md
- docs/subtitle-builder-stage.md
- docs/subtitle-merger-stage.md
- docs/subtitle-writer-stage.md
- docs/local-audio-srt-cli.md
- docs/architecture.md
- CHANGELOG.md

Tests

- test_domain_models.py
- test_word_subtitle_builder.py
- test_subtitle_quality_adapters.py
- test_srt_subtitle_writer.py
- test_whisperx_alignment_stage.py
- test_qwen_repair_safety.py

Validation

- compileall ✔
- package entry ✔
- pytest (166 passed)

Commit

created by this commit

```
feat(subtitles): preserve speaker boundaries
```

---

# Session 025

Date

2026-07-18

Roadmap

Maintenance Listening JSON Default Output

Summary

Changed the local transcribe CLI so structured intensive-listening JSON is the
default output while SRT is generated only when explicitly requested.

Changes

Added

- Listening JSON writer adapter for segment, sentence, word, and subtitle
  timing output
- Composite subtitle writer adapter for optional export artifacts
- `--export-srt` CLI flag for writing SRT beside the primary JSON output
- Configurable primary output extension on the local subtitle pipeline runner

Documentation

- docs/local-audio-srt-cli.md
- docs/subtitle-writer-stage.md
- docs/architecture.md
- README.md
- CHANGELOG.md

Tests

- test_listening_json_writer.py
- test_subtitle_pipeline_runner.py
- test_package.py

Validation

- compileall ✔
- package entry ✔
- pytest (170 passed)

Commit

created by this commit

```
feat(cli): default to listening json
```

---

# Session 026

Date

2026-07-18

Roadmap

Maintenance Pipeline Configuration Defaults

Summary

Consolidated local pipeline runtime defaults after reviewing the earlier
`jp_project_backend` configuration and wired the current adapters to use the
new typed configuration objects.

Changes

Added

- Typed pipeline configuration defaults for Whisper, WhisperX, Qwen repair,
  Qwen repair safety, subtitle merging, and readability
- faster-whisper default options for best-of decoding, temperature, word
  timestamps, VAD, previous-text conditioning, and hallucination silence
  filtering
- Documentation for maintaining local pipeline defaults
- `output/` ignore rule for generated CLI artifacts

Updated

- Whisper, WhisperX, Qwen, subtitle quality, and readability adapters now
  derive their backwards-compatible constants from centralized config objects

Documentation

- docs/pipeline-configuration.md
- docs/local-audio-srt-cli.md
- docs/architecture.md
- README.md
- CHANGELOG.md
- .ai/ARCHITECTURE.md

Tests

- test_pipeline_config.py
- test_faster_whisper_transcriber.py

Validation

- compileall ✔
- pytest (173 passed)

Commit

created by this commit

```
feat(config): centralize pipeline defaults
```

---

# Session 027

Date

2026-07-18

Roadmap

Maintenance Pyannote Speaker Diarization

Summary

Added optional pyannote.audio speaker diarization so local transcription can
assign speaker identifiers from audio and split mixed-speaker word runs before
subtitle building.

Changes

Added

- pyannote.audio optional dependency group
- Pyannote speaker diarizer infrastructure adapter
- Diarizing WhisperX aligner wrapper
- Speaker turn model for diarization intervals
- CLI options for `--enable-diarization` and `--hf-token`
- Pyannote diarization defaults in centralized pipeline configuration

Documentation

- docs/local-audio-srt-cli.md
- docs/whisperx-alignment-stage.md
- docs/pipeline-configuration.md
- docs/architecture.md
- README.md
- CHANGELOG.md
- .ai/ARCHITECTURE.md

Tests

- test_pyannote_diarizer.py
- test_pipeline_config.py
- test_package.py

Validation

- compileall ✔
- package help ✔
- pytest (180 passed)

Commit

created by this commit

```
feat(diarization): add pyannote speaker labels
```

---

# Session 028

Date

2026-07-18

Roadmap

Maintenance Pyannote Auth Token Parameter

Summary

Updated pyannote pipeline loading to pass Hugging Face tokens with
`use_auth_token` first while retaining a `token` fallback for pyannote versions
that require the newer parameter name.

Changes

Updated

- Pyannote pipeline loading authentication parameter order
- Changelog and project state maintenance records

Tests

- test_pyannote_diarizer.py

Validation

- compileall ✔
- package entry ✔
- pytest (182 passed)

Commit

created by this commit

```
fix(diarization): pass pyannote token as use_auth_token
```

---

# Session 029

Date

2026-07-23

Roadmap

Maintenance Homophone Candidate Prefiltering and Benchmark

Summary

Reduced contextual homophone scoring work by risk-ranking same-reading targets
and limiting full candidate evaluation to three suspicious words per sentence.

Changes

- Kept Sudachi analysis enabled for every sentence.
- Filtered targets without same-reading lexical candidates.
- Added batched original-token contextual probability scoring.
- Ranked targets using contextual probability, ASR confidence, tokenizer
  vocabulary-rank frequency proxy, and lexical candidate count.
- Limited full contextual candidate scoring to three targets per sentence.
- Added end-to-end pipeline timing output and a reproducible benchmark report.

Benchmark

- homophone-resolution: 16.8859 s to 9.2291 s (45.35% reduction)
- pipeline total: 131.33 s to 118.60 s (9.69% reduction)
- contextual decisions: 189 to 81
- accepted corrections: 6 before and 6 after

Documentation

- docs/homophone-prefilter-benchmark.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_homophone_resolver.py
- test_pipeline_config.py

Validation

- compileall ✔
- package entry ✔
- pytest (212 passed)
- before/after local audio benchmark ✔

Commit

created by this commit

```
perf(homophones): prefilter contextual candidates
```

---

# Session 030

Date

2026-07-23

Roadmap

Maintenance Sentence-initial Discourse Marker Punctuation

Summary

Restored Japanese commas after sentence-initial discourse markers without
changing subtitle boundaries or timing.

Changes

- Added configurable sentence-initial discourse markers to readability
  defaults.
- Added configured non-discourse prefixes for negative-predicate protection.
- Restored commas after discourse markers during local readability
  normalization.
- Preserved existing commas, subtitle indexes, and time ranges.

Documentation

- docs/readability-optimizer-stage.md
- CHANGELOG.md

Tests

- test_subtitle_quality_adapters.py
- test_pipeline_config.py

Validation

- compileall ✔
- package entry ✔
- pytest (214 passed)

Commit

created by this commit

```
fix(readability): punctuate discourse markers
```

---

# Session 031

Date

2026-07-23

Roadmap

Maintenance Cross-segment Dependent Continuation Merge

Summary

Merged contiguous same-speaker sentence fragments when the next segment begins
with a configured Japanese dependent continuation.

Changes

- Added dependent-continuation prefixes and maximum gap configuration.
- Merged qualifying sentence text, aligned words, and time ranges before
  subtitle construction.
- Prioritized dependent continuations over ordinary sentence-final suffixes.
- Preserved terminal-punctuation, speaker, and long-gap boundaries.
- Reindexed segments after merging.

Documentation

- docs/japanese-sentence-boundary-resolution.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_japanese_sentence_boundary_resolver.py
- test_pipeline_config.py

Validation

- compileall ✔
- package entry ✔
- pytest (216 passed)

Commit

created by this commit

```
fix(sentences): merge dependent continuations
```

---

# Session 032

Date

2026-07-23

Roadmap

Maintenance Japanese Learning Word Normalization

Summary

Added morphology-based learning-word normalization after homophone correction.

Changes

- Joined connective verb forms such as `聞いて` and `話して`.
- Grouped auxiliary expressions such as `います`.
- Separated `でも` from nouns and pronouns while retaining compound nouns.
- Preserved or interpolated timing, confidence, and speaker metadata.
- Added an opt-in CLI flag and automatic activation with homophone resolution.

Documentation

- docs/japanese-learning-word-normalization.md
- CHANGELOG.md

Tests

- test_japanese_word_normalizer.py
- test_pipeline_progress_artifacts.py
- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (222 passed)

Commit

created by this commit

```
feat(words): normalize Japanese learning units
```

---

# Session 033

Date

2026-07-23

Roadmap

Maintenance Japanese Inflectional Learning Units

Summary

Extended learning-word grouping with Sudachi inflection and sahen metadata.

Changes

- Joined negative, polite, past, passive, causative, and adjective inflections.
- Joined sahen-capable nouns with inflections whose dictionary form is `する`.
- Kept te-form auxiliary verbs as separate learning units.
- Avoided merging standalone predicates and noun copulas.
- Preserved timing, confidence, and speaker metadata through existing mapping.

Documentation

- .ai/ARCHITECTURE.md
- docs/japanese-learning-word-normalization.md
- CHANGELOG.md

Tests

- test_japanese_word_normalizer.py

Validation

- compileall ✔
- package entry ✔
- pytest (227 passed)

Commit

created by this commit

```
fix(words): merge Japanese inflectional units
```

---

# Session 034

Date

2026-07-23

Roadmap

Maintenance Conservative Homophone Acceptance

Summary

Made contextual homophone replacement fail closed without independent ASR
evidence.

Changes

- Required aligned ASR confidence at or below 0.9.
- Enforced minimum candidate probability in every acceptance path.
- Required a 20x contextual score ratio over the original token.
- Prevented replacements that change the Japanese script profile.
- Added explicit rejection reasons to stage decision artifacts.
- Audited the reported run, reducing 76 automatic changes to 2.

Documentation

- docs/homophone-prefilter-benchmark.md
- CHANGELOG.md

Tests

- test_homophone_resolver.py

Validation

- compileall ✔
- package entry ✔
- pytest (231 passed)

Commit

created by this commit

```
fix(homophones): require conservative evidence
```

---

# Session 035

Date

2026-07-23

Roadmap

Maintenance Document-consistent Homophone Propagation

Summary

Propagated unambiguous strict homophone confirmations within one document.

Changes

- Recorded exact source spans in homophone decisions.
- Derived document mappings only from strict accepted decisions.
- Disabled propagation when strict decisions disagree on a replacement.
- Required each high-confidence occurrence to retain local candidate support.
- Reapplied all accepted changes from original sentence offsets.
- Added regression coverage for three `懲戒 → 聴解` occurrences.

Documentation

- docs/homophone-prefilter-benchmark.md
- CHANGELOG.md

Tests

- test_homophone_resolver.py

Validation

- compileall ✔
- package entry ✔
- pytest (233 passed)

Commit

created by this commit

```
fix(homophones): propagate confirmed corrections
```

---

# Session 036

Date

2026-07-24

Roadmap

Maintenance Weak-ratio Homophone Propagation

Summary

Extended document-confirmed propagation to score-ratio-only rejections.

Changes

- Admitted `candidate_score_ratio_too_low` to consistency propagation.
- Kept the absolute candidate-score and local-advantage safeguards.
- Preserved every other conservative rejection category.
- Covered the final `これで聴解試験を終わります` announcement.
- Added a negative regression where the candidate is locally worse.

Documentation

- docs/homophone-prefilter-benchmark.md
- CHANGELOG.md

Tests

- test_homophone_resolver.py

Validation

- compileall ✔
- package entry ✔
- pytest (235 passed)

Commit

created by this commit

```
fix(homophones): propagate locally better corrections
```

---

# Session 037

Date

2026-07-24

Roadmap

Maintenance Content-addressed Pipeline Cache and Audio Normalization

Summary

Added layered content-addressed reuse before automatic audio normalization.

Changes

- Reused complete results for identical audio content and processing fingerprints.
- Serialized immutable contexts after each successful stage for compatible-prefix reuse.
- Coordinated concurrent identical work through process-safe file locks.
- Normalized incompatible media atomically to cached mono 16 kHz PCM WAV.
- Preserved the current source filename when materializing cached final output.
- Included effective configuration and implementation source in cache invalidation.
- Reported cache lookup, normalization, every processing stage, and total duration.
- Added a cold-run `--no-cache` option and documented service authorization boundaries.

Documentation

- README.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_pipeline_cache.py
- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (240 passed)

Commit

created by this commit

```
feat(cache): reuse pipeline work by audio content
```

---

# Session 038

Date

2026-07-24

Roadmap

Maintenance Demand-driven Audio Normalization

Summary

Deferred PCM conversion until an exact-sample audio consumer requires it.

Changes

- Declared audio normalization requirements on alignment adapters.
- Kept original MP3 input for Whisper, pass-through alignment, and standard WhisperX.
- Normalized immediately before pyannote diarization instead of before Whisper.
- Cached successful Whisper output before normalization or diarization can fail.
- Scoped normalizer configuration invalidation to stages that consume normalized audio.
- Preserved normalization and cache timing visibility.

Documentation

- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_subtitle_pipeline_runner.py
- test_subtitle_quality_adapters.py
- test_whisperx_alignment_stage.py
- test_pyannote_diarizer.py

Validation

- compileall ✔
- package entry ✔
- pytest (241 passed)

Commit

created by this commit

```
fix(audio): defer normalization until required
```

---

# Session 039

Date

2026-07-24

Roadmap

Maintenance Cold-run Audio Compatibility

Summary

Kept required pyannote audio conversion active when cache reuse is disabled.

Changes

- Separated compatibility normalization from cross-run cache enablement.
- Ran cold normalization after Whisper and before exact-sample consumers.
- Stored cold normalized audio under the run working directory.
- Preserved source identity before final writing.
- Reported cold conversion duration through the existing progress stage.
- Diagnosed the reported failure as the `--no-cache` path disabling normalization.

Documentation

- README.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (242 passed)

Commit

created by this commit

```
fix(audio): normalize diarization cold runs
```

---

# Session 040

Date

2026-07-24

Roadmap

Maintenance Local Nominal Reanalysis

Summary

Restored complete noun units through bounded local Sudachi reanalysis.

Changes

- Detected contiguous noun and nominal-suffix morphology.
- Reanalyzed windows of up to three morphemes with longest-match priority.
- Merged only windows independently recognized as one complete noun.
- Preserved joined timing, minimum confidence, and common speaker metadata.
- Added implementation digests for non-dataclass adapter cache invalidation.
- Verified `回答 / 用紙` against the cached full-length listening run.

Documentation

- docs/japanese-learning-word-normalization.md
- CHANGELOG.md

Tests

- test_japanese_word_normalizer.py

Validation

- compileall ✔
- package entry ✔
- pytest (244 passed)
- cached full-audio regression (1.23 seconds) ✔

Commit

created by this commit

```
fix(words): merge locally recognized nouns
```

---

# Session 041

Date

2026-07-24

Roadmap

Maintenance Alignment Phase Timing

Summary

Split aggregate diarizing alignment time into three measured component phases.

Changes

- Measured WhisperX forced alignment independently.
- Measured pyannote model inference and turn extraction independently.
- Measured deterministic speaker overlap assignment independently.
- Emitted each phase through console progress and a dedicated JSON artifact.
- Retained aggregate `whisperx-alignment` timing and existing cache semantics.
- Avoided repeated model calls by carrying immutable phase timing results.

Documentation

- docs/whisperx-alignment-stage.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_pyannote_diarizer.py
- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (245 passed)

Commit

created by this commit

```
feat(timing): report alignment phase durations
```

---

# Session 042

Date

2026-07-24

Roadmap

Maintenance Robust Sentence Boundaries

Summary

Recovered Japanese sentence boundaries that were obscured by forced-alignment
held silence and protected those boundaries through subtitle merging.

Changes

- Split standalone sentence-final question particles and restored a question mark.
- Detected abnormally extended aligned words as trailing-silence boundaries.
- Trimmed only the boundary word's sentence time while preserving source segments.
- Joined connective te-form clauses with their following main clauses.
- Prevented subtitle merging across terminal punctuation and excessive duration.
- Kept all thresholds and grammatical categories in centralized configuration.

Documentation

- docs/japanese-sentence-boundary-resolution.md
- docs/subtitle-merger-stage.md
- CHANGELOG.md

Tests

- test_japanese_sentence_boundary_resolver.py
- test_subtitle_quality_adapters.py
- test_pipeline_config.py

Validation

- compileall ✔
- package entry ✔
- pytest (249 passed)
- cached full-audio regression (0.80 seconds) ✔

Commit

created by this commit

```
fix(sentences): recover robust Japanese boundaries
```

---

# Session 043

Date

2026-07-25

Roadmap

Maintenance Evidence-based Question Boundaries

Summary

Required independent structural and timing evidence before splitting at an
aligned Japanese question particle.

Changes

- Reused the generic abnormal-alignment detector for strongly held particles.
- Accepted shorter held pauses only after configured complete sentence-final forms.
- Removed unconditional splitting at every standalone aligned `か` token.
- Preserved indefinite, listing, modal, and embedded-question constructions.
- Avoided lexical exclusion lists and sentence-specific replacements.
- Reduced full-audio question-particle decisions from 63 to 24 while retaining
  genuine question-to-dialogue boundaries.

Documentation

- docs/japanese-sentence-boundary-resolution.md
- CHANGELOG.md

Tests

- test_japanese_sentence_boundary_resolver.py

Validation

- compileall ✔
- package entry ✔
- pytest (251 passed)
- cached full-audio regression (0.79 seconds) ✔

Commit

created by this commit

```
fix(sentences): require question boundary evidence
```

---

# Session 044

Date

2026-07-25

Roadmap

Maintenance Structural Learning Word Units

Summary

Normalized structurally complete learning words and rejected incompatible
auxiliary chains without vocabulary-specific rules.

Changes

- Joined contiguous ASCII letter-number identifiers by character class.
- Joined numbers with Sudachi counter-capable nouns consistently.
- Joined adjacent katakana nominal morphology as loanword compounds.
- Restricted copular auxiliaries to compatible adjectival predicates.
- Preserved timing, minimum confidence, and speaker metadata through existing mapping.
- Verified `N2`, numbered choices, `ポイントカード`, and
  `休みましょう / で / は` against the latest full-audio cache.

Documentation

- docs/japanese-learning-word-normalization.md
- CHANGELOG.md

Tests

- test_japanese_word_normalizer.py

Validation

- compileall ✔
- package entry ✔
- pytest (255 passed)
- cached full-audio regression (1.14 seconds) ✔

Commit

created by this commit

```
fix(words): normalize structural learning units
```

---

# Session 045

Date

2026-07-25

Roadmap

Maintenance Video Input Audio Extraction

Summary

Added cached FFmpeg audio extraction for video inputs before the existing
audio subtitle pipeline.

Changes

- Discovered AVI, M4V, MKV, MOV, MP4, and WebM beside existing audio formats.
- Extracted the first decodable audio stream to mono 16 kHz PCM WAV.
- Loaded and processed extracted audio through the unchanged subtitle stages.
- Reused extraction output and complete results by source-content digest.
- Included extractor configuration in video pipeline cache fingerprints only.
- Reported extraction timing and a dedicated stage JSON artifact.
- Preserved original video paths for output names and pipeline item results.

Documentation

- README.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_subtitle_pipeline_runner.py
- test_pipeline_cache.py

Validation

- compileall ✔
- package entry ✔
- pytest (258 passed)

Commit

created by this commit

```
feat(video): extract cached audio for transcription
```

---

# Session 046

Date

2026-07-25

Roadmap

Maintenance Layered Video and Audio Reuse

Summary

Added video-first and extracted-audio-second content reuse before model work.

Changes

- Returned complete results by original video content before extraction.
- Reused or created deterministic extracted PCM only after a video miss.
- Hashed extracted PCM independently of its source video container.
- Reused complete and partial audio-stage contexts across different videos.
- Coordinated concurrent video and audio work with separate content locks.
- Saved a completed video alias after successful audio-stage processing.
- Reported extracted-audio cache decisions through a dedicated stage artifact.
- Preserved the direct cache fingerprint and behavior for ordinary audio input.

Documentation

- README.md
- docs/local-audio-srt-cli.md
- CHANGELOG.md

Tests

- test_subtitle_pipeline_runner.py

Validation

- compileall ✔
- package entry ✔
- pytest (259 passed)

Commit

created by this commit

```
fix(cache): reuse extracted video audio stages
```

# Session 047

Integrated learning-word lemma candidate fixes and source-based cache invalidation.
The morphology source digest is included only in the learning-word stage;
upstream stage caches remain reusable. Added an actual cache reuse regression
and recorded the subtitle source ranges, mapping, and syntactic turn-boundary
work in the roadmap. No commit was created; the working tree already contains
other ongoing changes.

Validation: 820 passed, 2 failed because local dataset evidence files are absent;
compileall, package entry and git diff --check passed. Whole-audio inference was
not repeated. Candidate meanings and speaker identity remain context-dependent.

# Session 048

Added Sudachi package identities to the transcriber and morphology consumers,
and GiNZA/spaCy/model package identities to subtitle syntax processing. Actual
cache reuse tests check that a Sudachi version change reruns transcription and
alignment, while a GiNZA-only change reuses them and rebuilds subtitles.
Version identities do not detect user dictionaries or modified files with
unchanged package versions; no full audio transcription was run.

Validation: 815 passed, 16 failed because dataset files are missing from the
current workspace; targeted cache, morphology and parser tests passed. Compileall,
the package entry point and git diff --check passed. No commit was created.

# Session 049

Included the GiNZA environment identity in the sentence-boundary resolver's
cache fingerprint. Simulated model-version changes now preserve transcription
and alignment cache entries while rerunning boundary resolution and later stages.
The parsing and sentence-boundary algorithms are unchanged.

Validation: 189 targeted boundary and cache tests passed; the full test suite
and a complete audio transcription were not rerun. No commit was created.

# Session 050

Integrated opt-in homophone dependency modes and a labelled evaluator. The CLI
evaluator compares the homophone stage input with its output, reconstructing
sentences from accepted decisions. Added a separate opt-in, bounded shadow audit
that runs after formal document decisions using a separate model and restores RNG
state. It records generator filtering limits, scoring-call budget and dependency
evidence without editing official decisions. Candidate selection is capped in
generator order; alternate readings are not yet handled.

Validation: 107 focused tests passed. Full-suite run before the final additional
argument test: 841 passed, 15 failed due to absent dataset files. A real offline
Sudachi/BERT/GiNZA probe on segment 218 returned eight generated candidates,
scored two within the configured budget, and did not modify transcript output.
No full audio run or commit was made.

# Session 051

Added exact segment, sentence, Unicode offset and surface selectors for the
independent homophone shadow audit; selectors that are missing or exceed the
target limit fail rather than silently picking the first match. Added offline
saved-stage replay that verifies all input/output sentence texts against accepted
decisions and records input hashes and installed environment identities.

Replayed segment 218 sentence 0 offset 56 (開け) using the saved 2026-11-01
alignment and homophone artifacts: 8 candidates, 73 scoring calls. 空け scored
0.242254 against 開け 0.007534 and received dependency_context_supported; this
is shadow evidence, not an automatic transcript change or accuracy estimate.
Validation: 109 focused tests passed; full suite 844 passed, 15 failed due to
existing missing dataset files. No audio retranscription or commit was made.

# Session 052

Replayed eight reference-context homophone targets from saved 2026-11-01 stages,
using real Sudachi, BERT and GiNZA without modifying the official output. Added
three reference-preservation cases to the evaluation dataset. The shadow verifier
supported 空け for 席を開け and rejected it for 問題用紙を開け, but also supported
other alternatives in several contexts; 空く was absent for 席が開く. Reference
spelling differences such as 作る/造る are not necessarily semantic mistakes.
Complete exploratory results are recorded in output/jlpt-n2-shadow-exact/
homophone-shadow-reference-evaluation.md and .json.

Validation: 29 targeted tests passed; no full suite or new transcription ran.

# Session 053

Isolated optional shadow-audit failures from formal subtitle output and logged
selection/execution errors. Added per-target and global scoring budgets, explicit
candidate truncation and dependency states, selected-target counts, and shadow
coverage in the evaluator. Kept formal reference agreement separate from shadow
coverage and did not count unscored, unavailable, or structure-stopped cases as
fully evaluated. `enforce` remains off by default.

Measured batched candidate scores on eight saved-stage cases; one generated
positive moved from seventh to first while a known reading gap remained absent.
The small non-random sample and incomplete accounting of model forward batches
are insufficient to deploy a pre-ranking policy. See
output/jlpt-n2-shadow-exact/shadow-prerank-benchmark.md and .json.

Validation: 122 targeted tests passed; full suite 857 passed and 15 failed due
to existing missing dataset files. One real offline shadow replay used 73 calls;
formal output artifacts were not changed. No full audio rerun or commit was made.

# Session 054

Selected 24 non-random targets from the saved 2026-11-01 alignment and homophone
stages, verified stage inputs and outputs, and replayed shadow audit offline with
real Sudachi, BERT and GiNZA. Added a 148-row candidate review worksheet,
including 146 generated candidates and two reference spellings not generated.
Reference comparisons are provisional; all human labels remain pending. Two
targets were candidate-truncated. Summary and full evidence are in
output/jlpt-n2-shadow-exact/shadow-sample-24-summary.md and shadow-sample-24.json.

Validation: 24 target offsets and reference snippets checked, saved input hashes
verified, 41 related tests passed. No audio retranscription, threshold changes,
formal transcript changes or commit.

# Session 055

Checked all 148 candidate worksheet rows against the provided reference text,
respecting the user's rule that 作る/造る are distinct while kanji and kana
spellings of the same word can be accepted. Added separate assistant reference
labels: 123 keep the original reference spelling, 3 reference replacements,
14 reject the candidate while the original also differs from the reference, and
8 unknown because the provided reference omits the exam instructions. Kept the
human-label fields untouched and retained unscored status for truncated rows.
Verified reference line contents and source offsets for all rows. No model,
threshold, transcription, or formal subtitle changes were made.

# Session 056

The user supplied the missing exam instructions, including 問題用紙を開けてください。
Updated the eight segment 4 worksheet rows to preserve 開け and identify the
supplemental user-provided reference; updated the summary while preserving the
original audit JSON as a historical snapshot. No transcript, model or code was
changed. Worksheet reference labels now cover 148 rows (131 keep, 3 replace,
14 reject that candidate while the original also differs); human fields remain
untouched.
Saved the five supplied Japanese instruction sentences in
input/source-text1/2024年12月日语N2听力-考试说明补充.md and added an explicit
reference_source column to the worksheet; all 148 file-and-line links verified.

# Session 057

Added candidate-level review evaluation using the review CSV, original source and
homophone artifacts, and the saved 24-target shadow sample. It verifies artifact
hashes, reconstructs stage output, matches source coordinates and reference file
lines, and separates candidate coverage from dependency evidence and reference
comparison. Assistant reference labels remain distinct from human labels;
inconclusive, structure-stopped, ungenerated, unscored and unavailable candidates
are not counted as passes. No correction thresholds or transcript output changed.

Actual 148-row result: 140 scored, six candidate-limited, two not generated;
one supported reference replacement, five supports disagree with reference,
102 inconclusive, 32 structure-stopped and eight unassessable. The exploratory
sample is not a measure of overall accuracy. Full report:
output/jlpt-n2-shadow-exact/shadow-review-24-evaluation.json.
Validation: 107 related tests passed; full suite 863 passed and 15 failed due to
existing missing dataset files. No full audio rerun or commit.

# Session 058

Validated user-produced offline replay reports for segment 101/offset 54 and
segment 102/offset 49 against the saved original stage hashes and target
positions. Each of the 11 candidates completed scoring and dependency checks;
the six previously truncated candidates all yielded inconclusive evidence.
Created a new merged 24-target sample and review CSV, preserving the original
reference labels and human fields, then reran candidate-level evaluation.
Result: 146 scored, two reference candidates ungenerated, 108 inconclusive,
32 structure-stopped, six supported. Formal transcript and source artifacts
remain unchanged. No full audio rerun, model rule change or commit.

# Session 059

Date: 2026-11-03

Investigated the requested cross-speaker subtitle issue. The current domain
models and WhisperX adapter do not retain acoustic speaker IDs; existing turn
candidates are linguistic/timing heuristics. Corrected outdated documentation
that implied production speaker attribution was already active.

Added an independent bounded pyannote shadow probe, two reference-anchor
manifests and a descriptive speaker-overlap evaluator. Compared two 2024 N2
conversation excerpts with reference roles: dominant overlap agreed on 11 of
16 adjacent cue boundaries. These are not independent samples or a general
model accuracy estimate. Short acknowledgements, mixed-label cues and a
cross-male-speaker boundary illustrate that diarization cannot be used as an
unconditional split/merge signal. No audio was manually re-listened to, no
production speaker labels or subtitle rules were added, and output transcripts
were not changed. A local multiprocess resource-tracker warning occurred on
shutdown after successful probe output.

Focused validation: 175 tests passed covering the diagnostic, existing turn
reconstruction, sentence boundary resolver and WhisperX adapter. The full
suite was not rerun. No commit was created.

# Session 060

Date: 2026-11-03

Followed up the cross-speaker shadow disagreements using three locally extracted
2024 N2 audio excerpts, the original Whisper and aligned artifacts, later
sentence-boundary output, alternate same-model diarization crop sizes and a
separate faster-whisper-small local transcription. The short acknowledgement
is missed by speaker clustering in both crops; a mixed-label cue changes its
within-crop relation when crop size changes; two male-labelled reference turns
remain clustered together. The latter also has a possible alignment-held final
syllable, so neither alignment nor the model is treated as ground truth.

Saved three audio clips and a provenance-checked disagreement report; requested
human audio confirmation for the two-male-speaker transition. No full audio
rerun, production rule, cache, subtitle output or automatic threshold changed.
No new production code or tests; full suite not rerun. No commit created.

# Session 061

Date: 2026-11-03

The user listened to the 38:44–38:56 excerpt and confirmed that the utterance
ending in 「席と席の間が狭くなってしまいますよね」 and the response
「うーん、そうですね」 are spoken by different people. Recorded this as a
human-confirmed turn relation, not as an exact transition time or a verified
speaker identity. Both pyannote crops had assigned the corresponding subtitle
intervals the same local label.

Compared local SpeechBrain ECAPA cosine similarities with several reference-
labelled speech windows. Same-speaker and different-speaker anchor scores
partly overlap; the short response is especially uncertain, so no threshold or
production decision was derived. Saved model, window and hash provenance and
updated the diagnostic summary. No production code, subtitle output or model
policy was changed. No new tests; full suite not rerun. No commit created.

# Session 062

Date: 2026-11-03

Integrated a reference-based cross-speaker audit, retaining ambiguous repeated
text for review, including single-line matches with another speaker's exact
wording. Added same-run time-overlap stage traces; overlapping time does not
prove provenance. On the saved 2024 N2 run, the confirmed male-to-male turn was
joined in Whisper and alignment, then separated in sentence resolution and
subtitle construction. Focused audit and turn-boundary tests passed (18 tests);
full suite not rerun. No production boundary rules changed. No commit created.

# Session 063

Date: 2026-11-03

The user confirmed the drama 04:37 comparison as the same speaker and the
22:24 comparison as different speakers. Recorded both with original alignment
and preserved surrounding context for the latter. The former's ASR text differs
from reference, so speaker identity does not prove one sentence is required.
When a quotative-looking tail is followed by the same verb in a predicate ending
with a final particle, preserve the potentially independent boundary across
merge passes, without claiming speaker identity. Bumped the boundary rule
revision; upstream transcription and alignment caches do not need invalidation.
Replayed the full saved drama alignment: one old sentence became two at the
confirmed turn, with no other changes. Replayed the N2 alignment: no sentence
changes. End-to-end recorded subtitle test and 198 focused tests passed; full
suite and full audio retranscription not run. No commit created.

# Session 064

Date: 2026-11-03

Integrated test-collection and reference-diff reporting improvements. Speaker
labels are masked for comparisons without shifting original coordinates; skipped
differences include original text and line-specific endpoints, or explicitly
report that they cannot be located. The five remaining N2 labelled/unlabelled
audit candidates were checked against the saved final subtitles and reference;
unlabelled text does not establish speaker identity. The saved N2 02/04 artifacts
were replayed without retranscribing audio. Direct pytest collection found 978
tests and 40 focused tests passed; the full suite was not run. No commit created.

# Session 065

Date: 2026-11-03

Extended the reference speaker audit to parse inline labels with original line
and character ranges, retain unknown unlabelled text, and report label-like text
in quotations as ambiguous. Added an optional exact-match extractor for adjacent
subtitle cuts inside a labelled reference sentence; candidates require review,
and unmatched or ambiguous pairs are not treated as correct. Generated baseline
reports for 2021-12, 2025-07 and 2025-12 N2 schema 1.5 outputs. These are old
outputs and do not measure current boundary quality. Full audio transcription
and the full test suite were not run. No commit created.

# Session 066

Date: 2026-11-03

Replayed two reference-labelled turn errors on saved 2021-12 and 2025-07 N2
alignment data. Both were merged by conjunctive-tail evidence. Recorded two
reference-labelled same-speaker controls, including one with essentially the
same pause and one with a deictic onset. Audio was not independently listened to.
Added four recorded regression fixtures; the two unresolved turn cases are
strict expected failures. Focused tests: 171 passed and 2 expected failures.
No production boundary rule changed; full suite not run. No commit created.

# Session 067

Date: 2026-11-03

Traced four reference-labelled turn cases through saved same-run Whisper and
alignment artifacts and current boundary reconstruction, including explicit
per-word decision observations for the two internally mixed cases. Inventoried
conjunctive_clause_tail decisions emitted before decision deduplication during
replay of three N2 alignments and one drama alignment. Preserved phase-specific
evidence and conservative reference labels; grouped time boundaries remain
provisional, unknown is not a negative, and emitted decisions may be undone by
later splitting. Saved reports under output/jlpt-n2-speaker-baseline/
conjunctive-audit. No rule or turn_uncertain contract changed, no audio was
retranscribed or independently listened to, and no full suite was run.

# Session 068

Date: 2026-11-03

Reviewed three reference-labelled cross-speaker conjunctive decisions and
three same-speaker controls. Replayed complete saved alignments to sentence
resolution, then passed only the overlapping reconstructed segments through
subtitle construction, merging, readability, validation and writing after
renumbering the extracted segments. Two cross-speaker cases still share a
local subtitle; the 2024 case is separated by a later pass. A same-speaker
control has the same 0.642-second model gap as one cross-speaker example.
Reference labels were not independently audio-confirmed; local subtitle replay
is not a full-audio run. No production rule changed and no full suite was run.

# Session 069

Date: 2026-11-03

Integrated the xfail and quotation audit patch with two refinements: strict
expected failures only accept a dedicated known-merge exception, and quotation
tracking identifies whether each label is inside a specifically unclosed quote.
Confirmed the regression module skips when Sudachi is unavailable (pytest exits
with no-tests-collected status when this is the only skipped module); 60 focused
tests passed and 2 expected failures remain. Full suite not run. No commit created.

# Session 070

Date: 2026-11-03

Investigated a reported 2024 N2 display cut between a subject and its predicate.
The source sentence was intact, but subject dependencies were underweighted in
display-plan selection. Increased the subject-dependency crossing penalty and
the whole-plan length-balance cost, retaining scored alternatives rather than
forbidding cuts after particular particles. Bumped the subtitle display revision.
Replayed all saved word-normalization output through subtitle building, merging,
validation and JSON/SRT writing into a separate output directory: three groups
of cuts changed, including the reported one. Display-builder-only dry runs on
three older datasets found 1, 1 and 3 changed plans; not a substitute for audio
or UI validation. 125 focused tests passed; full suite not run. No commit created.

# Session 071

Date: 2026-11-03

The user clarified that the reported N2 sentence should remain one subtitle.
Allow a bounded length overrun for a marked embedded subject clause when no
internal cut has positive support and the cue meets the duration limit; do not
match particular words. Bumped the display revision and replayed the saved
word-normalization stage through validation and JSON/SRT writing. Compared with
the prior replay, the two reported cues became one and other cue texts were
unchanged. 126 focused tests passed; full suite and app rendering not checked.

# Session 072

Date: 2026-11-03

Replayed the recorded N2 contact sentence and kept a marked subordinate clause
intact before its short main clause, with bounded length and duration. The full
saved-stage display replay changed only this sentence's two cue texts relative
to the prior replay, and retained the previously requested complete sentence.
127 focused tests passed; full suite and app rendering not checked.

# Session 073

Date: 2026-11-03

Kept a bounded reported question as one cue when its only preferred internal
cut separates its quoted clause from the reporting predicate. Replayed the
saved word-normalization stage: only the reported question changed relative to
the prior replay, and both previously reviewed examples retained their cuts.
128 focused tests passed; full suite and app rendering not checked.

# Session 074

Date: 2026-11-03

Re-evaluated candidate sentence boundaries after initial segmentation and used
independent and joint syntax parses to identify an adjacent polite question and
complete following predicate without requiring a pause. A continuation example
was retained as a negative regression. Replaying the saved 2024 N2 pre-boundary
stage changed exactly the reported sentence boundary relative to its recorded
boundary-stage output. 248 focused tests passed; the final output was not
regenerated and the full suite was not run.

# Session 075

Date: 2026-11-03

Prevented a proposed question-response boundary when the complete dependency
parse attaches a connective prefix to the following clause. Added a recorded
N2 regression and independent-response controls. The saved N2 pre-boundary
stage replay differed from the original boundary output only at this prefix and
the previously fixed adjacent question. 250 focused tests passed; final output
was not regenerated and the full suite was not run.

# Session 076

Date: 2026-11-03

Added a bounded structural and timing check for a short adverbial response
before a new clause, with embedded-expression controls. Retained a bounded
conditional question as one cue when internal boundary evidence is weak.
Replayed the saved N2 post-alignment stage through JSON/SRT validation and
writing. Both requested sentences appeared as separate complete cues, and the
prior discourse-prefix correction remained intact. 264 focused tests passed;
full suite and app rendering were not checked.

# Session 077

Date: 2026-11-03

Reduced the preference for an enumerated example inside a marked subordinate
clause and allowed a bounded, penalized length overrun at a complete clause
boundary. Replayed the saved N2 post-alignment stage through JSON/SRT writing:
only the reported presentation cue pair changed relative to the prior replay;
the enumeration control remained unchanged. 265 focused tests passed; full
suite and app rendering were not checked.

# Session 078

Date: 2026-11-03

Retained a bounded embedded-subject construction as one subtitle when no safe
internal cut has positive support. Full saved N2 post-alignment replay changed
only the reported cue group compared with the preceding output. Added the
recorded regression; 266 focused tests passed. Full suite and app rendering
were not checked.

# Session 079

Date: 2026-11-03

Compared local and whole-sentence parses when a complete clause's subject was
attached to a later predicate; protected strong selected clause boundaries in
the subtitle merger. Full saved N2 post-alignment replay changed only the
reported cue group to three parts. Added a regression through the JSON writer;
278 focused tests passed. Full suite and app rendering were not checked.
