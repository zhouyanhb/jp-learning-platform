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

# Session 080

Date: 2026-11-04

Compared whole-cue and strongly supported clause-boundary plans for short
sentences rather than accepting every cue under the display length immediately.
Added one recorded positive and three tight-continuation controls, including a
regression through the subtitle merger and JSON writer. Replayed the Nov 4 N2
post-alignment artifact to JSON/SRT; only the reported cue changed relative to
the rerun. 280 focused tests passed; full suite and app rendering not checked.

# Session 081

Date: 2026-11-04

Retained a recorded embedded topic-and-predicate construction as one cue when
its safe internal cuts have negative dependency scores and its length and
duration fit bounded allowances. The full Nov 4 saved post-alignment replay
changed only the reported cue group. Added regression coverage for the cue and
length/duration bounds. 281 focused tests passed; full suite and app rendering
were not checked. The replay preserves existing transcript word choices.

# Session 082

Date: 2026-11-04

Integrated and hardened the cue/sentence time audit. Validated source text,
character ranges, times and mapping before counting words as checked; checked
both edges of split-word endpoint cues and reported invalid, estimated and
unmapped data separately. Added synthetic malformed and split-word controls,
configurable tolerance and collision checks. On the saved Nov 4 N2 output,
3964 complete words were checked, five estimated words skipped, and no natural
cross-cue words were present. The audit does not check audio and does not alter
the 10-second subtitle rule. 134 focused tests passed; full suite not run. No
commit created.

# Session 083

Date: 2026-11-04

Removed duration-cap truncation from whole cues and single-unit cue spans,
retaining full aligned duration where no supported cut exists. Long short-text
sentences can use supported clause boundaries; unsafe fallback cuts are no longer
forced. Added JSON/SRT end-to-end, audio-supported short-response, reasonable
split and overlapping-word audit regressions. Full saved Nov 4 N2 post-alignment
replay showed no cue text or timestamp changes against the prior output. 150
focused tests passed; audio alignment and the full suite remain unverified. No
commit created.

# Session 084

Date: 2026-11-04

Separated the recorded 2021 and 2025 reference-labelled turn boundaries using
pause plus grammatical discourse evidence, without asserting speaker identity.
Preserved same-speaker continuations and the 2021 following reported-statement
boundary; verified the two turn fixtures through JSON and SRT source-range
validation. Saved whole-recording replays of 2021, 2024 and 2025; the comparison
found the two turn boundaries and one preserved following 2021 sentence boundary.
235 focused tests passed; the full suite was not run. The user confirmed the new
2021 following-cue onset is complete and the old onset included previous speech;
other acoustic boundaries remain unverified. The user confirmed the final
subtitles for both target cases passed review. Speaker identity was not inferred
by the rule.
# Session 085

Addressed two reference-labelled question/reply turns already mixed inside
individual ASR segments. Independent polite questions and following clauses
receive a sentence boundary when the local grammatical evidence supports it;
this is not acoustic speaker identification. Four embedded-question controls
and the existing continuation regressions pass. Whole-recording boundary
replays on 2021-12, 2024-12 and 2025-07 introduced only the two intended
boundaries. Downstream JSON and SRT replays preserve them; the changed 2021
sentence also changes its later cue layout. The reference speaker labels were
not independently rechecked by listening in this session, and the boundary
times were not acoustically verified. 241 focused tests passed; full suite
not run.
# Session 086

Added an opt-in reviewed subtitle timing stage and catalog. Audio content is
matched by SHA-256 and cues by exact text and near-exact original times;
unmatched or ambiguous cues are not changed. The stage only shortens cue ends,
records decisions, and runs before final validation. The user-confirmed 2021
and 2025 endings were replayed through JSON and SRT, and 2024 replay produced
no changes. Sentence and word alignment timestamps are not modified. 43
focused tests passed; the full suite was not run.

# Session 087

Reconstructed five 2025-12 N2 reference-labelled cross-turn boundaries,
including acknowledgements and independently framed follow-up clauses. Four
were already mixed in the original ASR segments; one was merged later. The
rule uses grammatical evidence and does not claim speaker identification.
Four full-recording boundary replays showed only the five targeted added
cuts, preserving normalized text. Final 2025-12 JSON and SRT replays preserved
all five; two neighboring cue arrangements changed. No new listening was
performed and boundary timing remains unverified. 250 focused tests passed;
full suite not run.

# Session 088

Added a small ASR-edge tie-break only at safe cue boundaries independently
supported by dependency syntax. No boundary is forced or specially protected
from the merger; whole-sentence and complete-clause plans remain authoritative.
Tests cover exact source mapping, an ASR edge inside a learning word, unsupported
edges, a supported tie and cache identity. Real downstream replays for 2021-12,
2024-12 and 2025-12 showed no final cue text or time changes; no new audio
listening was performed. 74 focused tests passed; the full suite was not run.

# Session 089

Compared committed HEAD 59a5525 resolver, subtitle builder and merger with the
current working versions, keeping other stages and saved inputs constant. Four
N2 recordings with reference text and drama episode 6 were replayed through
JSON/SRT. Changed boundaries, reference-labelled candidates, unaligned units
and manually reference-checked cases are retained under
output/speaker-turn-overall-evaluation; reference relationships for 32 of 44
sentence/cue change records remain unknown. Counts are not accuracy or recall.
The drama reference has no speaker labels. No new audio listening took place.

Validated reviewed-timing catalogs and made unmatched decisions visible on
repeated cached audio and video runs. Video catalog identity currently addresses
extracted audio, not the video container. The timing audit can annotate applied
reviewed cues only after checking stage, run, all cue identities and audio
SHA-256; underlying timing issues are not removed. Real saved 2021 and 2025
cues were reconstructed to verify two review annotations. 150 focused tests
passed; the full suite was not run.

# Session 090

Curated 18 existing speaker-turn diagnostic cases: 12 reference/user-labelled
different-speaker and 6 same-speaker, with evidence provenance, source paths,
audio hashes and approximate listening windows. Three relations were explicitly
confirmed by user listening; other labels are reference-based, not new audio
review. All examples were previously observed and are development material,
not a holdout or a representative performance estimate. One 2025-07 reference-
labelled cross-speaker utterance remains merged in the saved final replay.
No production code or model inference was run for this curation.

# Session 091

Ran a read-only, offline pyannote 3.1 diagnostic on all 18 previously curated
speaker-turn examples, with 8 seconds of context on each side and conservative
local overlap windows. The 18 cases yielded 13 agreement, 3 disagreement and
2 uncertain observations against user/reference relationships, which are not
held-out accuracy estimates. Model timestamps and windows are unverified and
may include other turns. The previously merged 2025-07 example produced
different local model labels; two reference-labelled different-speaker cases
produced the same label, and one user-confirmed same-speaker case produced
different labels. Results, hashes and limitations are recorded under
output/speaker-turn-evaluation-samples/acoustic-v1. Production stages and
thresholds unchanged. Four focused diagnostic tests passed. A known macOS
multiprocess resource_tracker exception occurred at process exit after output
was saved.

# Session 092

Prepared an audio review page for the five disagreements or uncertain samples,
with separate original context and prior comparison windows, optional onset/end
marking and a local JSON export. Actual utterance windows are not yet confirmed;
they require listening. Preselected an unseen-in-project development episode 2
fixed minute and ran a preliminary offline probe on the first adjacent SRT cues
with explicit different names. Model labels were the same, contrary to the SRT
labels, but subtitle/audio alignment is unverified and this single pair is not a
performance measure. Added the sample to the listening page. The preliminary
probe ran before listening confirmation and must be repeated after windows are
confirmed; production logic unchanged.

# Session 093

Processed the user's two rounds of listening-window review. All five original
comparison samples had at least one invalid/mixed/clipped/wrong window. In the
second review, two pairs of replacement windows were user-confirmed complete
and clean: one gave insufficient model speech and has a user/reference speaker
relation conflict; one gave the same model label despite the user's different-
speaker judgment. Four other candidate pairs remain unusable or unverified,
including the previously sampled episode-2 reference whose subtitle timing did
not match the heard words. Reconstructed provisional episode-2 windows using
saved ASR and audio-waveform identity, but not yet heard/confirmed. No model
retraining, threshold or production subtitle change. Five focused evaluator
and probe tests passed.

# Session 094

The user confirmed the corrected episode-2 candidate windows 307.400–309.840
and 309.840–311.440 are complete, clean, and different speakers. Recalculated
from the existing model tracks: both windows have dominant SPEAKER_01, so the
model observation conflicts with the user's confirmed speaker relation. The
clip is one project-unseen development example, not an estimate of generalized
accuracy; model training provenance is unknown. No production decision or
subtitle change. Result recorded in holdout-episode2/verified-window-recalculation.json.

# Session 095

Compared locally cached SpeechBrain ECAPA embeddings with pyannote local
speaker labels on the exact same five audio-window pairs. Two are user-confirmed
clean different-speaker pairs; one user-confirmed same relation conflicts with
the reference; two reference-labelled same-speaker controls have not been
independently listened to. ECAPA similarity on one different-speaker pair
(0.371) is near one provisional same-speaker control (0.380); the disputed
short-response pair is 0.192. No threshold or generalized model comparison is
justified. All 5 model calls succeeded offline. No production subtitle/rule was
modified. Ten focused tests passed; full suite not run. Details and provenance:
output/speaker-turn-evaluation-samples/ecapa-comparison/README.md.

# Session 096

Audited the 417-cue 2025-12 N2 turn-fix replay against its reference. Recorded
23 reference-text differences, four connected-expression/short-sentence cue
cuts, and a missing option-number candidate requiring listening. Cross-speaker
candidate audit aligned 384 cues, could not align 33, and flagged 30 as
ambiguous; this does not prove absence of other merged speakers. User listening
of one `うん／まずは` relation conflicts with reference labels, so it remains
unresolved. Six salient recognition differences already occur in 01 Whisper and
persist in 02/04; this is not evidence for every error. No audio was newly heard,
no full 417-cue acoustic audit was performed, and no production code changed.
See output/jlpt-n2-2025-12/final-acceptance/README.md.

# Session 097

Compared locally cached faster-whisper turbo and large-v3 on 14 selected crops
(8 reference differences, 6 original-reference matches) from 2025-12 N2.
Both used the same short-crop decoding, not the original full-run context/VAD;
reference spelling was not newly checked by listening. Literal accepted-form
coverage was 1/8 versus 2/8 on selected differences and 6/6 versus 5/6 on
controls. These are not WER or generalized accuracy. Traced one additional
postprocessing issue: 01 Whisper `前年` became `全年` in the only accepted
homophone decision, while the reference reads `昨年`. 28/28 local calls
succeeded; no production transcription or rules changed. Full provenance and
limitations are in output/jlpt-n2-2025-12/asr-comparison/README.md. Two focused
matching tests passed.

# Session 098

Audited accepted homophone decisions in one saved run each for 2021-12,
2024-12, 2025-07 and 2025-12: respectively 4, 4, 0 and 1 accepted decisions.
Verified original target offsets and outputs against the same-run alignment
artifacts. Four accepted replacements match available reference text; one
conflicts with the 2025-12 reference (`前年→全年`, reference `昨年`); four are
exam instructions outside the available recording-specific reference. The
latter are not counted as verified successes. These different historical runs
cannot measure precision or recall. Asked user to listen to 06:50.900–06:57.400
of 2025-12 to distinguish the three disputed words; response pending. No
production settings or output changed. Five focused audit tests passed. Details
are in output/homophone-accepted-review/README.md.

# Session 099

User listened to the 2025-12 N2 original audio around 06:50.9–06:57.4 and
confirmed `前年` (ぜんねん). The raw ASR `前年` agrees with the user's hearing;
the accepted homophone replacement `全年` is a confirmed miscorrection, while
the reference `昨年` conflicts with the audio review. Updated the accepted-
replacement review and documented that the reference-only crop comparison must
not count this item as a model recognition error. No production code changed.

# Session 100

Recorded the current evaluation state without changing code. Seven groups of
changed boundaries were listened to and summarised in
output/speaker-turn-overall-evaluation/group-listening-review/assessment.md;
only the E018 new split and the isolated reply in E021 have individual
confirmations, the other multi-cut groups have group-level judgements. They
are development samples. The replay compared three modules at once, so rule-level
attribution is unavailable. Rules and thresholds are not to be adjusted to fit individual
cases until a holdout run exists; independently confirmed problems may still be
fixed with a stated reason and fresh validation. Added
docs/holdout-validation-protocol.md, to be fixed before new holdout material is
chosen or listened to. Documented read-only boundary consolidation and
homophone propagation audits; the propagation rule was not changed.

# Session 101

Parameterized the diagnostic turn replay with explicit pre-boundary artifact,
source media, extracted video audio, output directory and optional code snapshot.
The manifest hashes supplied files and records whether artifact paths could be
matched. It does not establish full lineage or snapshot completeness, and the
individual stage-default values are not serialized. Three focused tests passed;
local audio and video replays completed. The video artifact's recorded source
path is unavailable, so video source identity remains unknown; extracted audio
matches. These replays are diagnostics, not holdout evaluation.

# Session 102 (2026-11-07)

Integrated homophone observability with strict boolean applied fields, explicit
mode validation, and review-required sentence lists in stage artifacts. Verified
returned text before marking edits applied. Kept review-only review annotations
out of final learning JSON. Older consumers reject review-only before assuming
accepted decisions were applied; internal shadow context mapping reads applied.
Added actual runner/local-cache mode-switch coverage plus malformed-state and
multiple-edit tests. No homophone scoring thresholds changed.

Validation for Session 102: 207 focused tests passed, including the real runner/local cache mode switch. A broader run also encountered two failures due to missing data/homophone_shadow_candidates/20260816/baseline.json. Real local model replay preserved the two 2018 source sentences and recorded 方法→法法 and 今日→教 as applied=false. This does not resolve the loss of correct automatic corrections.

# Session 103 (2026-11-07)

Adopted the paused evaluative-restart nominalizer fix. Added a recorded 2023-12
fixture containing 01/02 segments 79–82 and their artifact SHA-256; user confirms
the speaker change after 来やすいと思いまして, not precise playback times.
A real Sudachi/GiNZA downstream regression covers builder, merger, validator,
JSON and SRT. The changed module-level helper source is included in the resolver
cache identity so cached boundary output cannot hide this fix. 215 focused tests
passed. Existing same-speaker controls pass; no newly listened exact-pattern
same-speaker control or independent holdout, and playback times remain unverified.
Other three confirmed 2023-12 boundary problems are not fixed by this change.

# Session 104 (2026-11-07)

Recorded the four user-confirmed 2023-12 speaker changes and their distinct
mechanisms in the audit documentation and project state. The 12:42 fix is
separate from the unchanged 08:18, 43:18 and 43:25 limitations. The proposed
adjectival-modifier exclusion is not adopted: a normal continuation indicates
regression risk, without an ablation result. No production rules or thresholds
changed. Documentation only; YAML parsing and record consistency checked.
No new tests or commit created.

# Session 105 (2026-11-07)

Fixed an outcome-independent selection rule before inspecting candidate audio
metadata. Selected 2010-07 provisionally, hashed the file and checked duration
with ffprobe; no listening or output inspection. Registered the fixed 0–900 s
range and exhaustive review of turns and boundaries. No matching reference
Markdown located; listened turns are required. Repository text search found no
exact filename reference in development records, which does not prove absence
of unrecorded exposure. Baseline/snapshots/stage inputs remain prerequisites.
Documentation only; no production changes, tests added or commit created.

# Session 106 (2026-11-07)

Registered current-version descriptive acceptance rather than an unproven old
code baseline. Saved the code/config snapshot and media identities before
running the fixed first 15 minutes offline. Pipeline completed in 346.63 s.
The diagnostic replay produced identical 159 subtitles; all 60 loaded package
modules match the snapshot. 21 focused tests pass. Time coverage audit saved;
its flags are not listened errors. Prepared all cue WAVs and three continuous
contexts with independent label fields and missing-turn notes. No listening
labels yet; no rule or threshold changes, no improvement/generalization claim.

# Session 107 (2026-11-07)

Imported user listening labels after matching recording hash and cue metadata.
38 cues reviewed: 14 complete/clean, 20 clipped, 4 mixed; independent cut and
speaker labels preserved, including missing evidence and conflicting notes.
13 approximate turn notes say boundaries exist; no exact text matching or
error-rate claim. Read-only stage lookup finds the clipped final-word times
already in 02, with no repair in the first three minutes; first two late cues
include long punctuation timestamps. Flagged separate text-structure issues.
No production rules changed; remaining 121 cues not labelled.

# Session 108 (2026-11-07)

Read-only audio probe reused quiet_tail_end on the 38 labelled cues and normal
controls. Extending the detector window proposes later ends for 19 clipped
cues but also 8 complete_clean controls, so no safe extension rule follows.
Separated the first two long punctuation tails from cue 28 lexical tail and
explicit both-end clipping notes. Stored probe, CSV, source hashes and limits.
No production modifications, candidate acceptance or new listening tasks.
Validated 38 output rows and unchanged production/replay subtitle equality.

# Session 109 (2026-11-07)

Completed read-only punctuation-tail experiment on 159 cues with an explicit
structural gate, existing quiet detector, and final lexical end lower bound.
Four candidates; 14 complete_clean controls unchanged but without comparable
long punctuation, so no safety/generalization claim. Prepared just two A/B
cards for previously listened mixed cues. Candidate audio lengths checked;
source hashes retained, final transcript unchanged. No production code or
threshold modifications; no candidate listening confirmation yet.

# Session 110 (2026-11-07)

Imported candidate listening export after checking audio hash and exact two
candidate records. User confirms cue 1 ending 8.790 s and cue 2 ending 13.714 s
are complete and clean. Saved original labels and confirmation summary. No
production timing or rule changes; two unreviewed candidates and absence of
comparable long-punctuation clean controls remain explicit. YAML validated.

# Session 111 (2026-11-07)

Searched 29 normal boundary records, requiring exact text/end matching before
transferring any label. 26 matched; none is a comparable listened long-
punctuation control. Retained unmatched and missing-evidence states. Inspected
installed alignment source and cached vocabulary: unknown punctuation uses
wildcard emissions, a mechanism clue but not a causal realignment result.
Found an existing 2010-07 output missed by the earlier metadata search; amended
selection provenance without claiming it proves prior tuning/listening.
No source code, timing or threshold changes; no new listening request.

# Session 112 (2026-11-07)

Ran isolated alignment A/B on 34 original segments using identical audio/text
and model. Unicode punctuation omitted only from B acoustic targets; original
characters retained with explicit mapping. The long intervals shifted from
punctuation to preceding lexical characters, so both known late ends did not
improve. Saved negative result, original/shadow sources and raw outputs.
No installed code, final subtitle or threshold changed; no B relisten needed.
Compared A word records against saved 02 and kept unmatched final-text cases
explicit. CTC blank-frame attribution remains a research question.

# Session 113 (2026-11-08)

Instrumented CTC backtrack and merge in isolated namespaces on the same 34
A/B inputs. Every returned point/score and complete alignment output matches
the original implementation/prior outputs. Saved 1154 character summaries and
10291 path frames. Verified long spans comprise one token advance plus 79/103
blank stays, assigned to punctuation in A and lexical い in B. Confidence mixes
blank probabilities; advance frames are not phonetic intervals. Near-window-
end low-confidence clues also occur in a clean control. No timing changes,
blank-removal rule or new listening task. YAML/manifest invariants validated.

# Session 114 (2026-11-08)

Compared original ASR windows with +0.5/+1.0 s tail context on the same 34
segments, text and algorithm. Baseline exactly reproduced; original character
and reviewed terminal mappings complete. Eight clipped and three complete
controls move >50ms under both extensions; six clipped ends roughly converge
but others follow the window or are unstable. A low-score convergent case and
next-model-start crossings remain explicit. Two internal punctuation tails
unchanged. Model-time movement is not phonetic verification. No production
changes, generic padding rule or additional listening request.

# Session 115 (2026-11-08)

Checked three convergent clipped endpoints using raw-audio envelopes and
three clean controls plus an existing listened tight-next-speech control.
Stored threshold sensitivity, frame RMS and plots. Activity between old/new
ends supports investigation but persists beyond proposed ends; clean and tight
controls rule out automatic energy/quiet stopping. Old 2024 audio association
has no archived source hash, explicitly weaker identity evidence. No source,
subtitle or threshold changes, and no additional listening task. Checked 21
feature rows, plots and unchanged final output hash.

# Session 116 (2026-11-08)

Prepared exactly the three authorized end-boundary A/B cases, with shared
short lead-ins and optional full contexts. Original/candidate ends and source
hashes saved; independent completeness/spillover fields and local save/export.
Validated nine sample-accurate WAVs and JavaScript syntax. Candidates not yet
listened, no production timing changes and no additional cases requested.

# Session 117 (2026-11-08)

Verified audio, final JSON, comparison CSV hashes and exact three candidate
records before importing listening results. All three B ends are user-confirmed
complete and clean (19.459/60.224/89.717 s). Scope remains end-only; no sentence
onset or general rule validation. Saved labels and assessment. No timing
catalog, production subtitle or algorithm changes. YAML validated.

# Session 118 (2026-11-08)

Registered exploratory shadow gate before two tight-control model replays.
Both old controls reproduce saved 02 exactly; evaluated 40 cases without
using labels for selection. Five candidates, including three listened passed
ends; no main-config clean selections. Stable shift in a true tight-normal
case is vetoed only by next-model-time margin. 9/27 sensitivity combinations
admit that normal case, demonstrating fragile protection rather than safety.
No production application, extra listening task or retuning on these cases.
Validated mechanism assertions, 40 decisions and unchanged production hash.

# Session 119 (2026-11-08)

Reviewed supplied read-only recording-history scanner, ran full repository
search using a faster equivalent copy after stopping the slow original run.
Constructed-directory comparison matched complete outputs for 150 text
fixtures plus path/hash/skip/decoding cases. Full results show traces and
matching old final source basenames for all 32 N2 inputs. Eight explicitly
exposed development materials include user-reported 2013-07 (31 merge records,
four comparison cases; counts not independently recomputed here). Other 24
have prior outputs but unconfirmed listening/tuning exposure. Current
conservative policy excludes all, with no new candidate selected. Saved raw
hits, per-recording evidence, scripts, limitations and zip; audit-generated
traces distinguished from earlier use. No pipeline, audio or timing changes.

# Session 120 (2026-11-08)

Corrected prior overly conservative selection interpretation: old batch output
alone does not establish development exposure. Verified PNG/manifest collision
2010-12 means July cue 12. Present visible operations on December are inventory
and metadata only, not content/listening/rule use; no claim about unseen chat
history. Keep eight confirmed development exclusions, including user-confirmed
2013-07. Restore Dec-2010 as provisional candidate pending fixed run plan.
Preserved raw audit and recorded superseding decision, no new media run.

# Session 121 (2026-11-08)

Adopted and completed the 2010-12 freeze draft after user confirmed five
10–15-minute review sessions. Verified source SHA and 2685.744 s duration
without reading old output content. Registered fixed first 900 s, no homophone
candidates/reviewed catalogs, offline models and no result cache. Descriptive
acceptance with historical exposure unknown; no tail-rule tuning on this
material. Prepared source/config snapshot and observation wrapper with a
check-only gate. No audio extraction, transcription, replay or listening run.

# Session 122 (2026-11-08)

Ran the frozen Dec-2010 first 900 seconds after check-only identity gates.
Offline/no result cache, no homophone candidates or reviewed catalogs. New
run succeeded in 288.52s: 160 sentences/163 subtitles, JSON/SRT agreement and
validator pass. Loaded 61 project modules match snapshot; stage configuration
evidence and limits saved. Old batch outputs not read or compared. Prepared
all five review batches, 168 sample-accurate WAVs and structured turn notes.
Time audit is descriptive only, not a rule-tuning input. No initial labels or
listening acceptance claim; no production code/threshold changes.

# Session 123 (2026-11-08)

Imported first Dec-2010 review after exact page identity and five file-hash
checks. Preserved 35 listened cue judgements: 15 clean, 14 clipped, 5 mixed,
one uncertain. Captured three distinct internal-turn note findings without
inferring audio cut times or rewriting independent inter-cue relation fields.
Structured turns are empty and completion flags partial; no coverage/error
rate claim, remaining 128 cues unlabelled. Scope includes final first-batch
cue crossing 180s to 183.360s. No rule/time/catalog edits or extra diagnostic
replay; retain descriptive protocol and avoid old output comparison.

# Session 124 (2026-11-08)

Imported second Dec-2010 export with page identity and five hash checks.
First batch unchanged, 40 new listened cues: 21 clean,17 clipped,1 mixed,
1 audio_window blank. Preserved independent boundary judgements and cue54
missing-onset note without mechanism attribution. Added one confirmed internal
turn at cue73, cumulative four note findings. No turn-denominator claim from
empty structured turns. Cumulative75 labelled/88 unlabelled. Navigation now
defaults to batch3; stored data keys unchanged. No runtime/rule/timing edits.

# Session 125 (2026-11-08)

Stopped additional manual review after the user raised its cost; retained
75 labelled/88 unlabelled Dec-2010 cues and frozen descriptive-only status.
Added review closure and UI notice without changing saved label keys.
Read existing July-2010 development output to distinguish sentence-level
か|もしれない from display-only 行く|前に. Recorded narrow priorities,
completion/stop criteria, and explicit unresolved audio/speaker limitations.
No source-code fix, production threshold or transcription changes this turn.

# Session 126 (2026-11-08)

Implemented the first bounded grammar fix using July-2010 development data.
Reproduced zero-gap か|もしれない split as sentence_final_question_particle.
Joint fixed dependency chain now vetoes the question candidate, with no
recording/time/full-sentence exceptions and no pause-threshold changes.
Added real fixture/downstream replay, inflection and genuine-question controls,
structural missing-evidence tests and guard-cache identity coverage. 287
related tests pass; saved July replay changes only target grouping and keeps
all raw word text/order/time/confidence. New cue end167.920 removes prior
short-fragment padding168.108, so phonetic completeness remains unverified.
A synthetic punctuation-token orphan also exists without this fix; scope
stays no-joining across explicit punctuation, not repairing that older issue.
No Dec-2010 tuning/replay, no modifier/head fix or audio rule changes.

# Session 127 (2026-11-08)

Completed second bounded text/display fix on July-2010 development input.
The planner now protects case-marked adverbial nominal heads with attributive
modifier arguments when morphology and dependencies agree; missing evidence
or internal punctuation abstains. No surface noun list/recording exceptions.
Real fixture failed before, passes after through merge/validator/JSON/SRT.
335 related tests pass including legal-clause/short-sentence controls and
cache identity. Full development replay changes only the target middle cut,
keeping151 sentences/158 cues and identical sentence payloads/outer timing.
New cut lies between enumeration items, acoustic precision not verified.
No Dec-2010 tuning/replay or new listening tasks. Two bounded text fixes
complete; broader timing/speaker issues remain explicit limitations.

# Session 128 (2026-11-08)

Delivered full July-2010 reconstruction from saved04d input without rerunning
ASR/alignment:417 sentences,435 cues, matching SRT, source ranges complete.
Replayed identical input/media under archived pre-fix and current code; both
loaded-source snapshot matches verified.436→435 cues with exactly the two
intended grouping changes; all7051 word text/time/confidence records match.
Current default downstream processing remains explicit, not claimed as full
historical production reproduction. Packaged full output, separately named
first15m validation copies, identity/verification records and limitations.
No phonetic-completeness or broader ASR/speaker claim; no Dec-2010 data used.
Archive integrity, file hashes, source interval coverage and bounds checked.

# Session 129 (2026-11-08)

Collected audio-boundary evidence into a finite plan and ran exactly one
eight-case joint-context probe with predeclared stop criteria. No Dec-2010
data, production edits or new listening. All baselines reproduced; three
normal controls become candidates without fragile next-model-time margin.
One selected clipped case is near63.193 rather than listened60.224, so not
a retained successful correction. Corrected summary wording to distinguish
clipped selection from candidate success; archived executed source and no
model/threshold rerun. Route rejected, no parameter rescue. Existing full
deliverable hashes rechecked unchanged. Timing remains unresolved; no new
sample collection or automatic pipeline rule approved.

# Session 130 (2026-11-08)

User corrected the July-2010 display acceptance: split after 行ったんだけど, keep the following enumeration and predicate together. Previous connection-only regression was insufficient. Extend the existing bounded complete-clause length allowance to the final main clause after a supported clause edge; include trailing punctuation in edge mapping and helper sources in cache identity. 103 related real-dependency/export/runner tests passed. Full saved-stage replay changes only the two target cues, 435 cues unchanged; sentence payloads identical. New delivery output/jlpt-n2-2010-07-clause-fix-v2/. No acoustic precision claim, no Dec-2010 data.

# Session 131 (2026-11-08)

User accepted segmentation principles: separate independent sentences; do not split every pause or locally complete phrase inside a coherent sentence; choose syntactic/semantic cuts when needed, then use audio evidence for playback bounds; length remains a soft constraint. Recorded in quality scope and project state without code changes or claim of complete implementation. Scope also distinguishes superseded enumeration-internal July cut from user-approved clause-fix-v2 delivery.

# Session 132 (2026-11-08)

User requested earthquake thought/question cut after 思ってるんだけど. Current v2 actually cut after quoted complement しとかなくちゃって. dependency_boundary_score incorrectly rewarded that quoted advcl equally with the following clause. Exclude PART-marked reported complements linked to following verbs (without enumeration case dependents) from complete-clause reward, preserving ordinary dependency scoring. Include score source in builder cache identity. Real export regression and counterexamples: 98 tests pass. Full July replay: 435 cues, only target two differ versus v2; sentence payloads identical. Deliver output/jlpt-n2-2010-07-clause-fix-v3/. No acoustic validation or Dec-2010 tuning. User clarified 10sec must also be soft; broad duration-planning change still pending, not part of this targeted fix.

# Session 133 (2026-11-08)

User authorized adopting display-probe-and-ablation third-version patch. Applied four added files only: two experiment tools and their tests. Probe captures real helper calls with restoration and input/output identity protection; no copied cost feature. Ablation compiles live planner source with one exact short-character-penalty removal in separate namespace, verifies unchanged rerun, records planner source hash, rejects missing/duplicate edit point. Production rules/weights unchanged. Documented independent single-thread use, current/default scope and downstream/audio limitations. Pre-adoption tests22 pass; real Sudachi/GiNZA three-case verification agrees with prior results, only known smooth-response case changes. Not a quality/generic benefit estimate. Post-adoption focused suite: 120 passed, including both tools, syntax, real recorded export, builder, merger and runner tests. Installed files byte-match reviewed third-version patch. Broader development-only batch remains a separate next task; no Dec-2010 use or new listening.

# Session 134 (2026-11-08)

Executed user-approved preregistered short-character-penalty development diagnosis. Scope restricted to eight explicitly exposed recordings; no frozen Dec-2010 or other23 batch-only recordings. Wrote protocol before metadata selection/results. Latest succeeded word-normalization per recorded_at: July-2010 first15m only; seven other whole saved artifacts. Saved inputs/hashes, Git dirty identity, full source/config snapshot, planner source hash, dependencies/default config and post-run loaded files; all loaded package modules match snapshot, inputs unchanged. 2886 sentences: not_planned1589, harness_mismatch0, unchanged1292, changed5. Not quality rates. Saved randomized A/B text and extra dependencies, reviewed five before key disclosure, preserved uncertainty and known-case recognition, then unblinded;10 changed-cut events. Two independent responses, long quote relative preference, a topic-frame counterexample, and one both-bad determiner/compound pair. No global deletion recommended, no new rule/weight/text output changes or listening. Results docs/display-short-piece-ablation-results-2026-11-08.md and output/display-short-piece-ablation-2026-11-08/. Candidates only for separately bounded independent validation; this task completed.

# Session 135 (2026-11-08)

Reviewed user evidence-reporter structure draft and completed its five-case document-only usefulness check using saved A/B/dependencies and judgments. No new parsing, recordings, planner executions or production changes. E1/E2/E3 summaries add explanation but change none of existing five judgments; response function remains unevaluated. Stop this tool route: no independent reporter or extra probe field now. safe does not equal absence of all necessary cross-boundary relations; raw relations cannot become automatic violations. Evidence standard remains a manual reference. Review docs/short-piece-evidence-usefulness-review-2026-11-08.md records all five and limits, no audio or product-quality claim.

# Session 136 (2026-11-08)

Completed source-only preflight for user char-limit relaxation experiment v3. Some structural outputs have spans/indexes; main embedded/quoted/nominal/topic helpers remain booleans. Existing safe/priority/DP does not supply full necessary-connection-safe alternatives or independent-expression boundary certification. Rules3/4 insufficient under the agreed no-new-judgment-rule scope. Stop at admission evidence insufficient; no ablation, parsing/audio, weights/rules, limits or output changes. Reading-load purpose is a product target, not current code compliance. First-round new admissibility need not equal old overflow fallback because duration feasibility differs. Recorded docs/char-limit-relaxation-preflight-2026-11-08.md; no request for further drafts/listening.

# Session 137 (2026-11-08)

Started user-authorized 2025-12 お金 reviewed-correction check. Latest output/jlpt-n2-202512 still has 出たお金かもね; catalog lacks a Dec-2025 entry and latest01a decisions are empty. Reference line24 and prior two local-ASR crops support 出たおかげかもね, but no prior independent human listening confirmation found. Requested exact-text confirmation asynchronously; no production entry applied pending response. Prepared output/reviewed-correction-2025-12-okage/catalog.proposed.json and patch plus preflight/audio/reference/artifact hashes. Isolated proposal simulation changes only raw segment29, clears stale words, requires forced alignment; wrong filename/duplicate rejection and idempotency pass. Six existing reviewed-stage tests pass. Stage matching is filename+unique normalized text, not SHA-enforced; current source hash recorded, historical content lineage not independently proven. No ASR/alignment/output regenerated yet. After confirmation, apply catalog entry with provenance and verify real forced alignment plus final JSON/SRT/learning words; do not directly edit final words with stale times or expand correction rules.

# Session 138 (2026-11-08)

User explicitly confirmed 出たおかげかもね. Added full-context source-scoped Dec-2025 catalog entry and confirmation provenance (audio SHA recorded; runtime matching remains filename+unique normalized text). Real raw-stage simulation hit only segment29. First complete check caught pre-existing ReviewedTranscriptStage compaction removing its outside space, re-merging two utterances. Fixed only outside-patch whitespace preservation via normalized-to-original character map, no new sentence/alignment rule. Target segment actually re-aligned offline with WhisperX ja CPU; saved all other04d segments unchanged. Controlled full downstream replay417→417, only target cue41 changed, fresh learning word おかげ/オカゲ with nonestimated188.398–188.779 and valid source15–18, cue bounds185.892–189.08 unchanged. Compared whole replay to latest saved final and found unrelated pre-existing current-code cut at161/162 (か|どうか); did NOT ship it. Final delivery assembles only regenerated target sentence/cue into saved final JSON, preserving all other416 cues, all other sentences and every cue time; validated domain and SRT writer. 48 relevant tests pass. Delivery output/jlpt-n2-2025-12-okage-reviewed/. Evidence output/reviewed-correction-2025-12-okage/, with failed attempts preserved and snapshots/loaded-module identity. Old outputs intact; no new audio review or playback precision claim.

# Session 139 (2026-11-08)

Source-stage trace for Dec-2025 cue32 あの完成した花瓶… only. Latest okage-reviewed output preserves start135.881. Raw01 start135.740, あの ends136.060;02 shifts start+0.141, firstあ135.881–135.901/score0. All saved later sentence/cue stages retain aligned start. First observed shift is alignment, not downstream display processing; real acoustic onset and whether raw window clips it remain unverified. Prepared one direct context134.1–139.2 and A135.881/B135.740 ending138.920, no model rerun or new thresholds. output/2025-12-ano-start-investigation/report.json and index.html include source/artifact/clip hashes. Asked two single-point listening questions, pending. No timing/catalog/code/output changes or cue37-tail work; model/ASR time not treated as phonetic truth.

# Session 140 (2026-11-08)

User confirms both direct A135.881 and B135.740 miss あの onset; neither accepted. Saved exact replies without assuming previous-speech/tail labels. Descriptive context waveform shows separate activity around135.15–135.45, before both starts. Single-cue local alignment replay original135.74→139.0 reproduces saved02 first chars; left135.0/134.8 with same right/text gives firstあ135.141/135.122 respectively (score1). Supports input-window clipping, not phonetic truth. Prepared only new C135.000→138.920 in preceding quiet interval with context; asked one completeness/no-prior-intrusion question. No production times/catalog/code changes, no generic padding or cue37 work. Evidence same output/2025-12-ano-start-investigation/, final hash unchanged.

# Session 141 (2026-11-08)

User confirms exact C135.000 clip complete あの onset and no previous-speech intrusion. Saved reply/audio/clip identity and added SHA-scoped timing catalog entry for cue32 original135.881–138.920→135.000–138.920. ReviewedSubtitleTimingStage now supports optional earlier reviewed_start_seconds, retains legacy reviewed_end_seconds, validates finite/directional bounds, preserves omitted actual edge, rejects overlap with any other cue and records/warns reasons. No general onset/alignment rule. Audit reuses edge validation and marks verified start-only corrections while retaining underlying cue_starts_before_sentence. 113 related tests pass incl legacy end-only, invalid starts, wrong hash/identity, overlaps, validation/JSON/SRT/audit. Applied production stage to previous okage-reviewed delivery, all417 cues retained, other416 exact, segments/words/source ranges/indexes unchanged, all endings unchanged, prior end134.64<newstart135.0. New output/jlpt-n2-2025-12-okage-ano-reviewed/; old outputs intact. No cue37 tail work or claimed word-timing repair.

# Session 142 (2026-11-08)

Started only historical cue37 tail check. Resolved numbering: old jlpt-n2-2025-12 cue37 カフェで男の店員と女の店長が話しています maps to current okage-ano delivery cue38; current37 is2番 and untouched. Raw01 same ASR paragraph hasいます end174.060 /男 start174.820;02す173.969–175.071 (1.102sec) and男175.071–175.192. Sentence resolver splits at inherited boundary, saved downstream leaves end175.071. Descriptive waveform low-activity interval around174.2–174.7, later activity~174.8; no phoneme or speaker conclusion from energy. Prepared one A170.101–175.071/B170.101–174.300 plus context172.8–176.2, asked tail intrusion/completeness. Evidence output/2025-12-cafe-tail-investigation/. No production/catalog/timing/rule changes or question-onset work, current output hash unchanged.

# Session 143 (2026-11-08)

User confirms cafe-tail direct A contains next speech, B174.300 complete/no spill. Added exact audioSHA/text/original170.101–175.071 end174.300 catalog record and clip/reply provenance; no production rule/threshold or next-onset changes. Ran production timing stage from saved pre-timing okage output so both earlierあの-start and new cafe-end decisions applied and stayed auditable. Target currentcue38 (historical37), current37 number2 untouched. New delivery output/jlpt-n2-2025-12-reviewed/ keeps417 cues, differs from prior okage-ano delivery only cue38 end/duration; other416 exact, all sentence/word payloads/text/ranges/indexes unchanged, nextcue start175.071 unchanged,おかげ preserved. Domain validator/SRT output/audit2 reviewed cues pass;114 relevant tests passed including multiple-cue edges export/audit. Old outputs intact. Exact cue timing correction only, not a general alignment solution or complete-recording acoustic acceptance.

# Session 144 (2026-11-08)

Completed user-authorized WordSubtitleBuilder cache dependency fix only. Explicit names resolved at fingerprint time cover18 reachable local output helpers, excluding dead_furthest_display_boundary/_raw_offsets; include Sudachi wrapper, dependency scoring, default GinZA wrapper/loader (also explicit instance), short response detector/decode/quiet helper. Existing class-source hash continues covering methods; no display rule/threshold/timing changes.246 related tests pass. Real disk-cache test mutates only padding helper and proves ASR/align/word-normalizer counts stay1, build/merge/optimizer/validator become2, actual SRT changes, next run cache-hits. Shared quiet helper properly also invalidates earlier actual tail repair consumer. Static named call graph guard and per-helper/external changes/non-inference checks included. Output logic AST identical to prior confirmed-code-snapshot after excluding cache fields/method, latest417-cue delivery hashes unchanged. Evidence output/subtitle-builder-cache-dependency-fix-2026-11-08/verification.json and cache-only patch; no recording/model rerun or listening. Next normal cached run rebuilds affected suffix once; no need no-cache. Scope is builder dependencies, not universal mutable/custom/native environment audit.

# Session 145 (2026-11-09)

User requested adapting remaining homophone diagnostic tools to review-only artifacts. Added shared artifact_application_view (mode, per-decision actual applied, legacy inference basis), without changing production resolver, thresholds or default review-only behavior. Dependency case passed/FORMAL_PASS now checks actual application; policy_passed separately describes selection, and selected_not_applied never reports replaced. Actual output rebuilding and output-to-input offset shifts use applied edits. Shadow evaluation describes saved candidate/policy evidence, not transcript effectiveness. Single and batch shadow replay and review-table CLI now explicitly accept validated review-only pairs, propagate resolved applied states and record modes; internal shadow context already respected applied and required no production modification. Audit accepted inventory validates paired output and reconstructs all policy selections in original coordinates separately from actual applied output, fixing the same-sentence multiple-edit context issue. Unknown/contradictory modes remain errors; missing mode remains explicitly inferred legacy.

164 relevant tests passed; two existing shadow-dataset tests still fail because data/homophone_shadow_candidates/20260816/baseline.json is absent. Both failures reproduced with the pre-change code copy; they were not skipped or replaced with synthetic data. Local saved Dec-2025 artifact compatibility check: one policy-selected decision, zero actual edits; synthetic label copied from saved selection only checks the two reporting dimensions, not correction correctness. Shadow sample loads review-only. Evidence output/homophone-review-only-compatibility-2026-11-09/verification.json. No models/audio/new listening/transcription runs, final JSON/SRT untouched; no commit. Onset acoustic method line remains stopped; candidate inventories remain development diagnostics.

# Session 146 (2026-11-09)

User asked whether approved documents had been collected in the project. Audit found okane trace and mode compatibility guide in docs, onset counting scope only in output, and latest activity-onset method stop record still in Downloads. Collected the confirmed onset scope and method stop record into docs with explicit current status; no rerun authorization, no e computation, P1/P2 not promoted to verified. Added docs/diagnostic-inventory-status-2026-11-09.md preserving near-reading and onset descriptive summaries and limitations, including output links that may be absent from source-only bundles. Superseded near-sound tool structure draft not separately imported as a runnable plan. Index links to actual implemented mode contract and corrects pending/current status. Three docs' local links verified; production code, outputs and timing untouched.

# Session 147 (2026-11-09)

User correctly questioned keeping permanent evidence only in generated output/. Confirmed output/ is ignored. Archived 32 selected files (about4.3MB) under data/diagnostic_records/2026-11-09/: near-reading per-recording CSV/summary/combined rows and code identity/reproduction records, onset per-row counts/summary/scope/reproduction records, review-only compatibility verification. Logs and original generated directories untouched. Archive manifest records SHA256 and original paths; copies match byte-for-byte. Historical absolute/output paths inside records remain provenance, not archive-relative runnable paths. Documentation index now links to versionable data archive, not output as sole evidence. No models/audio/full stage source artifacts copied, no production changes or rerun, no Git commit. All archive hashes and local index links checked.

# Session 148 (2026-11-09)

User requested category-level treatment rather than recording-specific repairs. Investigated 2018-07 ところも｜あり from registered normalized input. Safe filtering misses nominal/particle/non-independent-possible-predicate cohesion; GiNZA attaches firstあり back toところ with dep. Tried morphology+direct-dependency guard without surface vocabulary or changed numeric thresholds: local join-only protection moved bad cut into 再生させている｜ところ, so expanded attributive/argument span. Candidate target passed build/merge/validator/JSON/SRT and other structural controls;111 related tests pass. Broader regression group has7failures, same7 reproduce on exact pre-edit builder copy, not masked. Development-only comparison across8allowed inputs (2886sentences, no2010Dec/other23) changes5plans. 2024-12 面接では… turns from2 to3cues with isolated面接では; some other plans become whole long cues due parse overattachment. Rejected generic candidate, restored builder byte-identical to pre-attempt; removed only newly-created active candidate test and fixture after archiving. No case-specific exception tuning, final JSON/SRT/model times unchanged. Evidence/docs: docs/nominal-predicate-boundary-assessment-2026-11-09.md and data/diagnostic_records/2026-11-09/nominal-predicate-candidate-assessment/. Not a production fix; manual timing/catalog entries remain individual mitigation. No new listening or models/audio run.

# Session 149 (2026-11-09)

User requested treating the three issues separately. (1) Old cafe cue37/current38: statically checked current adapter and installed WhisperX absolute-time convention (full audio, segment crop t1/t2, character offsets add t1, adapter preserves timestamps). Current audio SHA matches reviewed timing identity, but supplied historical00 stage records size not content hash; historical audio/code identity not fully proven. No audio decoding, e computation, extension or new boundary rule. Evidence data/diagnostic_records/2026-11-09/time-boundary-prerequisites/verification.json. (2) Nominal-predicate display candidate remains rejected after documented development counterexample; no reactivation or exception tuning. (3) Implemented generic read-only confirmation layer through existing homophone_reference_diff optional --confirmations, not a new parallel tool. Exact saved-input SHA, unique source location/full text/span required; wording/heard-word evidence separate from reading/time; conflicting/unattached/unsupported records explicit. Data catalog connects okage wording confirmation and previously heard zennen; source binding does not prove historical audio identity. Archived old six inventories unchanged; independently annotated results in near-sound-confirmation-layer-v1: okage attached, zennen valid source but no listed difference, other rows unconfirmed. No classification/model rerun to force zennen into near rows. Added source evidence, tests and separate status document. 184 relevant tests pass; same two known missing shadow-dataset tests deselected, not claimed full-suite pass. No production corrections, subtitle times, output JSON/SRT or automatic application changes, no new listening, no commit.

# Session 150 (2026-11-09)

User approved reconciling the seven previously reported display regression failures. Before changes, two present combinations reproduced5 failures; historical195/small-question-config cases passed unchanged, earlier failure trigger not reestablished, not counted as repaired. Classified reproduced5:121 actual connective stranded left;146 stale blanket42char assertion despite existing complete-expression exception; positive53/130/193 old exact-plan expectations excluding acceptable complete-clause plans. Fixed only existing copular discourse-restart morphology after a marked verbal/adjectival predicate; right must be a copula class, not a tense auxiliary. No literal word/recording/offset rule, numeric limit/cost change or speaker inference. Added positive/negative and source-range/JSON/SRT tests; recorded2 preexisting lexical/prefix false positives unchanged, not called successful normal controls. Retained all old plans and forbidden-cut assertions; added explicit reasoned text alternatives,146 permits only exact whole expression, not arbitrary overflow. New alternatives are text-only, not human audio truth.

152 relevant tests pass (110structure/builder/cache/export +42quality/runner/writers), not full suite. Eight approved development stage inputs2886sentences show0changed current before/after plans with source_path=None; old combined fixture121 demonstrates fix. No new recordings/listening/ASR/alignment or final subtitle regeneration. Module helper already in builder fingerprint; changed suffix invalidates on next ordinary run. docs/display-regression-reconciliation-2026-11-09.md and data/diagnostic_records/2026-11-09/display-regression-reconciliation/ preserve before source/fixture, per-case explanations, package identities and development impact check. Rejected nominal-predicate candidate remains absent. No commit.

# Session 151 (2026-11-09)

User authorized completing reference-supported source-keep controls for strategy-selected decisions. Read existing six registered input/04 pairs and primary references; no model, ASR/alignment, new media or listening. Reused inventory and reference-diff fold/mask functions; added compare_selected_reference to existing audit experiment (no parallel CLI). Entire target plus contextual exact block required on both sides unless sentence edge; globally repeated context ambiguous; original-only/selected-only/both/unknown/equivalent separate, reference agreement not correctness.22 selected decisions,0applied in saved review-only artifacts. Primary references:10source-support candidates (includes writing changes),3selected-support,9unresolved.2023企画→気格 is a reference-supported keep-source candidate, not heard/confirmed. Eight聴解 decisions lack reliable primary mapping and2018今日→教 remains conservative unmapped despite known line202; no threshold relaxation. Existing2024 exam supplement separately supports1聴解 decision, not silently merged/cross-recording reused.

Reused generic human layer with explicit candidate_role=policy_selected to avoid confusing policy and reference candidates; known前年 heard-word confirmation attaches supports_source. Current primary reference says前年 at49; old review record cited昨年 at52. Recorded discrepancy without guessing edit origin or treating agreement as independent new evidence. Other decisions remain unconfirmed. No human label creation from reference alone.118 relevant tests passed, not full suite. Fixed records, CSV, exact contexts/lines, hashes, five-module source snapshots and reproducibility driver at data/diagnostic_records/2026-11-09/selected-reference-controls-v1/; docs/selected-homophone-reference-controls-2026-11-09.md. Defaults/production correction policy/final JSON/SRT unchanged; no commit.

# Session 152 (2026-11-09)

User approved checking lexical-validity gates against known risky candidates, reference-supported corrections and normal compound/inflection controls. First reused existing generator code and older diagnostic, then directly queried default Sudachi (no MLM/audio). Crucial correction: 法法 and 気格 are dictionary entries, non-OOV single ordinary nouns; older diagnostic already recorded 法法 dictionary_id0/is_oovfalse, so earlier “not a word” premise was inaccurate, not a novel distinguishing signal. All22saved selected candidates are known single tokens alone and at the contextual target. A dictionary-membership/non-OOV/single-token gate would not separate motivating cases. Strict noun subtype identity rejects both企画→気格 and懲戒→聴解 (サ変可能→一般); strict inflection-class identity rejects reference-supported読ん→呼ん (マ行→バ行). Normal compound/inflected text controls show that multi-token expression or empty whole-surface lookup is not lexical illegality, but are not proof that current single-morpheme target path should support those expressions. No new gate, blacklist, scoring threshold, production code, subtitle or application change; not an effectiveness experiment. Evidence including earlier observation excerpt, current POS/readings/OOV/dictionary IDs and source hashes at data/diagnostic_records/2026-11-09/lexical-validity-precheck/; docs/homophone-lexical-validity-precheck-2026-11-09.md records this stopped direction. No new media/listening/model inference or commit.

# Session 153 (2026-11-10)

Checked existing Nov8 onset re-alignment evidence: same target text/model/audio/right endpoint with left window135.740→135.000 moves predicted あ135.881→135.141; all25 baseline units exactly match saved02. Prior sentence text was not included, so this does not complete proposed context-text experiment or validate predicted onset. Chose read-only B on Dec2025 only:49 saved low-confidence onset candidates,48 uniquely map to final cue starts,1 inside a cue. Same-run10/11 outputs agree (417cues);09a applied no manual timing. All48 stored endpoint gaps positive, min20ms,median2129.5ms,max29571ms; あの gap1241ms. Numerical gaps are not silence/safe advance, no H1/H2 attribution or repair claim. Archived raw old experiment and new bookkeeping under data/diagnostic_records/2026-11-10/onset-gap-check-v1, with hashes and method. No new inference/audio/listening, production code, time or final output changes; no commit.

# Session 154 (2026-11-10)

Closed homophone tool compatibility review after checking current implementation and28passing focused tests in prior turn. Checked inventory accepted_count is len(policy-selected rows), applied_count separately counts actual edits; CLI says policy selected, but bare summary field name itself remains potentially ambiguous, documented without changing schema/code. Registered only internal misuse condition: raw review-only decisions missing applied passed directly to _resolved_target_context can be inferred as legacy; current three entrypoints normalize first, so no present entrypoint defect. No new patch, model, sample/listening, output regeneration or commit.

# Session 155 (2026-11-10)

User authorized category-level necessary-connection changes. Added _necessary_nominal_connection_spans to current safe display boundary filter and fingerprint. Requires exact morphology, direct nominal/case/non-independent continuative predicate dependencies and attributive modifier; excludes bare topics, finite/question predicates, disconnected envelopes and modifier topic/subject/clause absorption. Earlier trial affected tighter-config complete-question regression; bounded final scope to continuative form rather than adding sentence exceptions, kept existing assertions unchanged. Old rejected broad closure remains archived. Real structural positives/negatives, full target build/merge/validate/JSON/SRT export, prior four collateral cases and fingerprint checks163passed. Eight registered development inputs2886sentences58recognized1changed (2018 target), previous collateral plans unchanged. No new audio/listening/ASR/alignment/holdout, limit/weight/speaker/homophone policy or full delivery changes. Evidence data/diagnostic_records/2026-11-10/necessary-connection-change, docs/necessary-connection-protection-2026-11-10.md. No commit; unrelated dirty-worktree edits preserved.

# Session 156 (2026-11-10)

User supplied necessary-connection structure draft. Filled actual morphology/dependency conditions, local-envelope bounds, prior five case results,58recognized/57unchanged, and baseline identity limitation. Read-only supplemental text replay of the same eight registered inputs (no audio/ASR/alignment/new material/listening) computes builder-before-merger distributions:3091cues,25over42chars,10over10sec,max54chars/15.690sec,median18chars/3.360sec both versions; target lengths41/24→23/42, durations7.373/3.906→4.668/6.611sec. Explicit retrospective review, not pre-frozen acceptance; initial candidate was narrowed after complete-question regression, not concealed. Existing163test record verified hashes, no tests rerun for doc-only update. Production builder/test/fixture bytes unchanged. Working candidate retained for review, not formally accepted/fixed; no plan-level evaluator authorized. Review patch against saved local pre-change builder (not independently verified external zip baseline), tests, controls and evidence packaged output/necessary-connection-review-2026-11-10.zip; permanent evidence in data. No commit.

# Session 157 (2026-11-10)

User requested three readonly checks before candidate acceptance. Actual58sentences contain62protected spans,61forward/1reverse-dep (reverse is precisely motivating changed case), max27chars, max enclosing saved planning interval5.714s;0over42/10, including overlap unions. Only3span endpoints exactly match planning boundaries,59use enclosing units, not phonetic truth. Added CSV/JSON and reproducibility script. Acknowledged sentence-final politeあります coreあり is連用形 and is protected, so earlier finite/question exclusion wording was overly broad; updated docs without production change and added2real-analysis tests. Related165passed,0failed; prior163result retained historically. Builder SHA unchanged, no audio/new material/listening/limits/cost/output change; candidate remains worktree unsubmitted, no formal/independent acceptance. Updated review-v2.patch and separate review-v2 zip, original package preserved.

# Session 158 (2026-11-10)

User independently reproduced v2 span CSV counts and builder SHA. Added distinct adoption limitation: sole observed text-grouping improvement involves reverse dep;61forward spans were inert, not evidence of general benefit or harmlessness. No reverse-branch ablation performed, no stronger acoustic/independent effectiveness claim. Stored enclosing planning intervals are upper envelopes on valid stored time axes, not audible duration bounds. Full target regression can expose changed target output when actually run, not universal silent-change prevention. Retain current worktree candidate, defer formal adoption, no commit or new analysis/tuning/material/listening. Existing overbroad finite/question source comment remains recorded for correction before any future submission; no production change, no tests rerun for docs.

# Session 159 (2026-11-10)

User explicitly authorized isolating deferred candidate. Verified production builder matched reviewed candidate SHA42b5a4e315760a4f99212f11b3f8e97d73bc16c59d2960aece98b852270da8e4 before changing anything; diff to saved current-turn baseline contained only candidate helper/declaration/call/filter. Archived exact candidate builder, dedicated tests and controls with original-path hashes, then restored saved pre-candidate builder SHA05aff9b5bc2307e599066582481ae1956b4fccfa709abeafc4e8386861ab6d4c (not Git HEAD); archived-only tests/fixtures removed from active paths, no skips/xfails. Prior confirmed workspace fixes retained byte-for-byte in builder. Removed candidate-only changelog claim, added current-state notices to historical candidate docs and corrected old “adopted” wording. Related restored suite136passed0failed, not full suite; old165pass is historical candidate result. No model/audio/ASR/alignment/listening/output regeneration or commit. Candidate inactive in normal runs;ところもあり generic fix remains unresolved. Permanent archive data/diagnostic_records/2026-11-10/necessary-connection-change/withdrawn-candidate; export output/necessary-connection-withdrawn-2026-11-10.zip. No other worktree reset.

# Session 160 (2026-11-10)

User proposed closing nominal candidate decision and beginning readonly cross-speaker evidence inventory. Clarified actual state: candidate already removed from runtime, not merely uncommitted; explicit decision-record.md chooses defer/adoption archived pending new evidence. Read production domain/WhisperX conversion/text-turn logic, speaker diagnostic/evaluation scripts, existing18-case pyannote and5-pair ECAPA artifacts, reviewed-window recalculations, group-review corrections and known2023 four-case stage excerpts. No models/audio/listening/replay/tests or production changes. Reference labels/user relations are diagnostic evidence, not ready inference signals; raw13/3/2 not performance because invalid windows. Two confirmed-clean different pairs still show same pyannote dominant label; ECAPA no calibrated threshold. Existing18/5batches do not cover2023 targets.08:18 is cross-segment suspended-topic merge;43:18/43:25 already mixed inside ASR segments, need within-segment coverage rather than merge veto only;12:42 remains structural omission fix with validation limits. Docs/cross-speaker-evidence-inventory-2026-11-10.md and permanent12historical-file snapshots+source hashes+stage excerpts saved in data/diagnostic_records/2026-11-10/cross-speaker-evidence-inventory/. Candidate withdrawal production hash remains exact pre-change. No new repair proposed or automatic authority to run probes.

# Session 161 (2026-11-10)

User proposed dictionary/JLPT product scope pending morphology/mapping status. Read current LearningWord/LearningMorpheme/mapper/writer/cache/schema: morphology candidate fields and1.8clickable/partial/raw source mapping exist, dictionary senses/JLPT absent.33related morphology/mapping/JSON tests passed, not whole suite/client. Existing reviewed Dec2025JSON1.8has417cue mapping fields,3948learning words3808nonempty readings3948lemma-candidate lists; presence only, not correctness/coverage. Verified primary EDRDG license/JMdict, official JLPT FAQ and yomitan-jlpt-vocab README/license. Wrote docs/dictionary-jlpt-scope-2026-11-10.md (scope only), proposed explicit offline enrichment into separate new-schema file with versioned data/caches, ambiguity/missing states, no ASR/cut/time changes. JLPT community reference, not official rating; Chinese gloss source not selected, JMdict English provisional only. No production or JSON/data import, client implementation or commit; preflight evidence in data/diagnostic_records/2026-11-10/dictionary-jlpt-preflight/verification.json.

# Session 162 (2026-11-10)

User reviewed dictionary scope, proposed IDs instead of embedded definitions, readonly coverage first, and explicit gloss language choice. Rechecked primary EDRDG license (CC BY-SA4.0 + attribution/update statement), JLPT FAQ and community JLPT repo/license; current JSON constant1.8 and lemma candidate contract confirmed locally. Scope updated: separate versioned dictionary package/ID references (sense reference only when justified, version-bound; no guarantee of license isolation merely by splitting files), no immediate1.9 output. First deliverable proposed read-only existing2025-12 query distribution with occurrence vs unique-query denominators, cue-overlap dedup, whole/part hits, ambiguity/errors separate, not accuracy. Async language question pending; no default English/Chinese, no dataset download, code, new JSON, client or tests changed/run. Prior33test result not rerun this doc-only turn.

# Session 163 (2026-11-10)

User answered gloss-language question: Chinese, first review clearly licensed Chinese sources. Read primary Chinese Wiktionary example/footer and Wikimedia reuse terms; Kaikki zhwiktionary language/raw pages (not English edition), Jitendex-zh README/LICENSE/NOTICE, other candidate source READMEs. Chinese Wiktionary raw extraction is first coverage candidate, not adopted production source; raw metadata currently229.1MBgzip, no package downloaded. Site language display 日语/日語 split and deprecated postprocessing noted; inspect raw language codes before counting. Jitendex-zh explicitly model-translated/reviewed, spare candidate with provenance/quality limits; cannot assume all manual verification. MIT/Unlicense aggregator labels not treated as upstream data clearance. No automatic Chinese/JMdict ID or JLPT mapping assumed. Scope updated with explicit Chinese selection and source review doc, no data import/query code/JSON version/cache/client changes, no tests or audio. Next package download scope remains to be confirmed.

# Session 164 (2026-11-10)

User requested actual download pages/file names/versions/sizes before authorizing any dictionary package download. Rechecked Kaikki zhwiktionary (not English/dictionary/Japanese), source release for greyindex/jitendex-yomitan-zh v2026.08.11-zh.4, API/HTML metadata and HEAD only; fetched225byte SHA text, no dictionary payload. Sandbox DNS prevented initial direct metadata requests, bounded approved metadata-only access succeeded. Kaikki raw gz240275899bytes, Japanese deprecated postprocessed groups36216746/90547237bytes; mutable URLs,no SHA published in inspected pages/HEAD,ETag not a digest. Release dictionary36703585bytes, publisher SHA9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678 agrees API/release/checksum text; optional audit7972139bytes separate. Clarified raw download includes many languages, Japanese filtered after download; subset size not download budget. Confirmed Chinese source doesn't replace JMdict identity/reading/JLPT verification, machine-translation provenance per sense and two-source overlap reporting needed, no guarantee licenses isolated by files. Actual list/docs and JSON metadata stored data/diagnostic_records/2026-11-10/dictionary-jlpt-preflight/download-file-list.*; no query code/tests/runtime/JSON/data-package changes or download authorization inferred.

# Session 165 (2026-11-10)

User supplied coverage scope and requested four startup confirmations before query script. Read full attachment; fixed reviewed1.8input, occurrence/unique-query denominators and cross-cue dedup, union all lemma candidates before ambiguity classification, missing/error/not-queryable separate, entry vs Chinese gloss vs sense distinctions, no assumption particles/numerals/names absent, whole/part hits separate. A→B bridge cannot decide JMdict identity unnecessary; no JLPT/JMdict download in this stage. Source provenance may be inherited package-level, not invented per-sense audit. Confirmed compressed two-package scope276979484bytes (276.98MB/264.15MiB), existing ignored input/dictionaries layout, local-fixed-copy terminology and publishedJitendexSHA. Explained full-review-dedup is full model review and same-sense duplicate cleanup, not human verified; release field order may change. Download scope confirmation only, no package/query code/statistics/JSON change executed. Original draft archived and revised docs/dictionary-coverage-report-scope-2026-11-10.md saved. No tests needed/run for scope-only update.

# Session 166 (2026-11-10)

User supplied read-only package probe and instructed download/run on real packages. Reviewed194-line attachment; preserved original, added standalone experiments probe plus8synthetic tests. Fixed checksum-before-ZIP parsing, duplicate ZIP member rejection, bool sequence handling, complete observed/nested field counters andsamples=0suppression; nonempty gloss fields not asserted Chinese/correct. Downloaded only two confirmed assets276979484bytes to ignoredinput/dictionaries, verified sizes/KaikkiHTTPversion, Jitendex publisherSHA9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678; Kaikki localSHA600f8dd8050369d614cd39c17d12ab24b8ce8b8bf97c7275f424ace0417220ea not publisher authenticated. Streamed Kaikki without1.9GBuncompressed file; ZIP per-member reads, no image extraction. Final combined real report:2981622JSONLrecords0bad,137879ja records127929headwords120979recordsnonemptyglosses74035unknownPOS; not unique senses/coverage. Jitendex218banks435448eight-fieldrows211107distinctpositiveIDs,138529negative rows/75827negative IDs all redirect-glossary, absoluteIDs internally present amongpositive IDs (not independentJMdict proof). All50804source/source-type attrs observed are example-sentence/tat, not translation-audit provenance; index contains package-level machine/attribution statement. Supplementary attribute/redirect counts+reproducer saved.8tests passed, no full suite. No learning-word queries, coverage report, audio/listening, production pipeline/JSON/SRT/schema changes or commit; original reviewed listening JSON hash preserved. Main structure-probe.json, verification, diff, summary and small reviewzip generated. Earlier no-download scope statements marked historical; avoid repeated download.

# Session 167 (2026-11-10)

User challenged claim that new plan-level generation is missing and proposed readonly score audit. Confirmed existing _select_display_plan already global DP; no new candidate generator needed. Used existing probe with actual dependency function capture on two previously exposed inputs, current restored builder. At raw offsets37再生…|ところ score-7,41ところも|あり-6,5しかしその|一方-4,10他社|製品-9; priorities equal dependency scores at these points, allsafe/eligible; current plans choose41and10. Reverse dep is scored, not invisible; compound and acl also already penalized. Distinguish ordinary dependency penalty from reliable necessary-connection semantics/admission; no causal cost explanation or weight change inferred. No audio/ASR/ablation/new material/tests/production changes. Preserved scores/tokens/source hashes under data/diagnostic_records/2026-11-10/known-boundary-score-audit/ and docs/known-necessary-connection-score-audit-2026-11-10.md. Candidate remains withdrawn and builder exactpre-candidate bytes. Dictionary coverage task not replaced or started.


## 2026-11-22 — Source-word onset gap mapping

Confirmed user hearing of leading and trailing bleed in exported 2025-07 cue47.
Fixed exact source-token boundary lookup so a learning-word start uses its own
aligned onset; endpoints and interpolation remain unchanged. Added four
regression cases (three failed before, including the new private keyword; the
continuous control already passed). Relevant tests: 207 passed. Two-recording
normalization/build replay: 68/73 learning-word starts restored, 458/418 build
cues retained, one 2025-07 text-cut migration caused by restored pause scores
remains unreviewed. Cue47 candidate start 220.5055 s, end unchanged 224.598 s;
leading playback unreviewed, trailing bleed still known. Saved reproducer,
patch, full comparison and audio under output/word-onset-gap-fix-2026-11-22/.
No formal output overwrite, MFA rerun, weight changes or Git commit.

2026-11-22 listening follow-up: user confirmed cue47 candidate [220.5055,224.598) has a complete onset and no previous-utterance bleed. Recorded exact clip identity in output/word-onset-gap-fix-2026-11-22/listening-review.json. No trailing-end confirmation or migrated-cut acceptance inferred.

2026-11-22 rejection follow-up: user rejected the migrated offset39 cut.
Reverted only the new normalizer timing lookup and preserved its candidate
patch/tests. Added a recorded normalization-to-builder regression for that
rejection. Implemented playback-only start projection after plan and brief
padding, with strict source correspondence/gap guards; no source IDs, weights
or syntax rules in production. Two-recording replay: all normalized words, text
cuts and end times unchanged; starts adjusted 14/11. Cue47 remains exactly the
already-listened 220.5055 s start; offset39 absent, old20 retained. 214 relevant
tests pass; validation and separate JSON/SRT exports pass for both recordings.
Formal output untouched, no Git commit; trailing bleed and other-start listening
remain pending.

2026-11-22 cue63 listening: user confirmed current-code [298.590,300.033) clip of すぐ取り掛かります。 has a complete ending and no next-utterance bleed. Bound review to clip SHA in output/playback-review-2026-11-22-cue63/listening-review.json. Playback range matches formal export; earlier report was not reproduced, cause unknown. No shortening, player attribution or formal output modification.


## 2026-11-25 — Closed-clause restart fix completed

Implemented category-level v32 sentence-boundary reconstruction for closed
polite/final-particle endings with independent joint roots and explicit right
argument framing. Added real-recording build/merge regressions, quote/connective
controls and cache identity coverage. Preserved trusted ASR reason priority.
Replayed both recordings: four/one added boundaries, zero removals, unchanged
text; all additions match reference periods. Initial apology/explanation split
was excluded by argument-frame evidence. 692 tests passed; three explicit known
misses and one unrelated missing-dataset failure retained and reported. No
formal output overwrite, MFA rerun or commit. New audio endpoints need listening.


## 2026-11-25 — Dependent-prefix lexical guard

User requested category-level treatment of ASR 良し月 for 年月. Reproduced the false prefix completion 家具は良し in _minimal_dependent_prefix_length. Added a joint lexical-dependency veto for compound/fixed/flat/nummod and within-token cuts; no lexical substitutions or weights changed. Resolver revision v33 and helper digest cover caching. Two regressions include the erroneous and corrected temporal expressions; 310 related tests passed, three existing conservative misses remain xfailed. Full 2025-07 resolver replay saved under output/furniture-transcription-audit-2026-11-25/. ASR text remains uncorrected; different-reading multi-token recognition repair is outside existing same-reading homophone candidates and needs separate recognition/alignment validation. No formal outputs overwritten.


## 2026-11-25 — Number ownership reconstruction

Implemented category-level v34 sequence confirmation across ASR entries,
contextual suffix ambiguity with independent anchors, and strongly paused
question-label separation after confirmed items. No lexical replacement or
recording IDs. Real group now yields 2+body,3+body,4+body, standalone3番. Added
quantity/counter/ordinal/ambiguous-colour and unanchored-partial controls.
315 core tests pass, six ownership controls pass; broad run 699 pass, three
existing xfails, one existing missing-dataset failure. Full 2025-07 replay moves
only the two misplaced item boundaries and separates the next header (3 added,
2 removed); 2025-12 unchanged. Validation passes after build/merge. Formal
outputs untouched; タグ recognition and audio endpoint listening unresolved.
No Git commit.

## 2026-11-26 — Duplicate question-label tail and complete option replay

Implemented conservative category-level duplicate-label removal in v35: confirmed
option run plus explicit ASR edges, zero confidence, very short duplicated digit,
held preceding word and imminent matching question header. Numeric body prefixes
require a separately aligned ASR marker and demonstrated morphological fusion;
ordinary counts and ordinals remain protected. Only a uniquely located complete
source sentence authorizes deletion, with explicit diagnostic and narrow source
preservation exemption. Existing audio tail repair then shortens held さ without
new thresholds, producing one complete 4一人で旅をする良さ cue at 1506.540–1509.583.
Twelve new tests cover positive build integration and negative controls. Broad
regression: 712 passed, three existing xfails, one pre-existing missing fixture.
Whole July text comparison to v34 differs only by the duplicate digit; December
text unchanged. Formal outputs untouched. Candidate WAV saved for listening;
its endpoint has not been accepted by user. No Git commit.

## 2026-11-26 — Duplicate-label option tail listening

User confirmed option-4.wav has a complete tail. Recorded only tail completeness;
next-sentence bleed remains unreviewed. No production code or formal output changed.

## 2026-11-26 — 先生 onset diagnostic listening

User confirmed the diagnostic 804.640–810.260 s clip has a complete opening.
This accepts completeness, not 804.640 as a production boundary and not absence
of prior speech. Formal cue155 remains 805.440. Whisper, alignment and 05 already
share that late start; latest onset stage records no accepted change, and lacks
rejection diagnostics. Historical frozen MFA corpus150 maps 先生 to 800.953 s
(origin790.753 + relative10.200), outside the 100–450 ms gate; this historical
observation is not proof of the latest run's rejection reason. Preserved evidence
in output/sensei-onset-audit-2026-11-26/diagnosis.json. Current temporary MFA setup
has no mfa executable or local model files, so no real rerun performed. No code
or production timing changed; investigate long-gap paired-window alignment
before considering any wider eligibility threshold.

## 2026-11-26 — Nine playback boundary reports

Generated exact PCM clips from the current 2025-07 JSON and ±0.8 s diagnostic
context for nine reported boundaries. Saved output/source digests, neighbour
cues and exact ranges in output/playback-nine-audit-2026-11-26/manifest.json.
A06 is now one complete cue starting1214.477 rather than reported1216.220;
provided both latest and reported slices with the same1221.093 end. Some cue
indices also differ. Listening pending; cannot assign player vs timing cause
from intervals alone. No formal outputs or production code modified.

## 2026-11-26 — Nine exact playback clips confirmed defective

User confirms A01,A02,A03,A05,A06,A07,A08,A09 contain following-speech bleed;
A04 truncates this sentence's tail. Feedback bound to exact latest-JSON clips
in playback-nine-audit manifest. These are output timing defects, not attributed
to Movlingo. Eight bleed cues end exactly at the following saved start; seven
have long held final lexical characters (0.60–1.56 s), A05/A09 also carry trailing
punctuation intervals. A04 final す is20 ms and saved next-cue gap0.924 s.
Existing extension-only automatic tail stage requires gap>=1.75 s, so all nine
are excluded and their ends are unchanged across merge/onset/tail stages.
Saved aligned-word and gate evidence in confirmed-findings.json. Zero gap and
held durations are observations, not automatic repair criteria. No fixed trimming,
threshold widening, production code or formal output changes made this turn.

## 2026-11-26 — Frozen pair measurements and A04 phonetic candidate

Reused the existing fixed-pair checker unchanged (10 ms, ±1 s, -45/-50/-55 dBFS)
on nine defects plus confirmed-clean cues42/47, verifying source/output digests.
Saved results and script in playback-nine-audit/read-only-boundary-check. All
8 bleed cases have preceding low-energy intervals; confirmed-clean cue47 also
has endpoint activity and a similar quiet interval, disproving sufficiency of
these measurements for automatic trimming. No ownership inferred from energy.
Historical saved MFA pair211 uniquely matches A04, all five batch conditions
place final phone end1124.904, versus saved1124.320; following start1125.244.
Exported model-derived A04 candidate and584 ms added-only audio; listening pending,
no rule/threshold/time in production changed. Eight zero-gap pairs lack matching
saved MFA alignments. Current temporary MFA executable/model files are missing;
no dependencies installed and no real model rerun claimed.

## 2026-11-26 — A04 model-tail listening accepted

User confirmed A04-model-tail.wav [1123.024,1124.904) has a complete tail and
no following-speech bleed. Bound feedback to the model-derived candidate, keeping
the original version truncation verdict. This is one accepted candidate, not
validation of a category-level automatic rule. Formal output/code unchanged.

## 2026-11-26 — General two-window tail evidence experiment

Added generic read-only prepare/run/compare script and20 synthetic tests. Same
candidate assessment handles shortening/extension; exact token mapping, finite
ordered phones, agreement of both edges, terminal-word bounds, preserved quiet
endpoints and frozen energy checks. All candidates require listening; no
production integration. Prepared11 regression/control pairs and22 full-text
windows with corpus/source/output/script digests. User confirmed the configured
MFA paths, but actual checks show mfa missing, Python3.14 missing standard library,
and registered acoustic/G2P archives plus full dictionary absent. Found extracted
model fragments only; did not replace registered dependencies or download models.
Attempted real run exits3 at dependency check. Saved environment status beside
prepared experiment. Restoration of a complete MFA environment is required for
real alignment and clean-control evaluation before any production rule decision.

## 2026-11-26 — Real MFA tail experiment
MFA 3.3.10 and all three Japanese models available in .tools/mfa. Both windows completed for all 11 pairs. Frozen assessment proposes one shortening (A07, 1424.277 -> 1422.811), pending listening. Both clean controls unchanged. A04 reproduces 1124.904 but the quiet-original guard rejects it despite accepted listening evidence. Formal timings unchanged.

A07 listening: user confirmed the two-window candidate [1418.231, 1422.811)
has a complete tail and no following speech. Evidence is bound to the WAV in
two-window-phonetic-v1/listening-results.json. Formal timings unchanged.

Held-out phonetic tail experiment: 22 pairs across 2018-12 and 2024-07, zero proposals.
User review of six originals found H01 head truncation only reported, H03 clean,
H02/H04 tail truncation and H05/H06 following speech bleed. Three confirmed tail
defects were vetoed for a quiet original endpoint; H06 failed the terminal-region
guard. Produced four diagnostic clips from agreed phone ends for listening.
No production rules or timings changed.

Held-out listening: user confirmed H02, H04, H05 phonetic candidates complete
with no following speech. H06 remains pending full-cue review.

User corrected H06 original listening verdict to tail truncation, superseding
the earlier bleed label. The model-derived shortening remains unvalidated.

Latest H06 listening correction supersedes the previous tail-truncation label:
all words audible, ending abrupt. Count separately from missing speech or
following-speech bleed. Shortened diagnostic version remains unreviewed.

E01 extension control: user confirms original complete and candidate adds no
audible background, noticeable wait or following speech. Six extension cases:
five verified improvements and one original already complete with no reported
side effects. Production rule unchanged.

2023-12 extension-only replay: 9 sampled pairs, 7 proposals. User blind review
found all 7 original clips truncated and all 7 extensions complete, with no
reported added background, noticeable wait or following speech. Exact A/B
ranges and verdicts saved in phonetic-tail-extension-heldout/listening-results.
Normal-boundary coverage remains limited. No production integration.

2026-11-27 B01: user confirmed same speaker and three diagnostic playback
ranges, including 時 after extending the third tail. Resolver v37 now recognizes
a paused connective clause followed by a pronominal topic and complete direct
question. Full 2012-07 stage-05 replay produced the desired split, with one
new-rule decision. 306 selected tests passed. Playback endpoints remain separate
from the sentence rule; no formal exports replaced.

2026-11-28: Added opt-in --acoustic-merge-veto with offline pyannote and ECAPA.
Live stage-05 replay of 2025-07 and 2019-12 restored one confirmed cross-ASR
handoff each; original ordered words and times were identical before and after.
323 selected tests passed. Formal exports untouched. Playback onset and short
response handoffs are separate unresolved work.


## 2026-12-01 — Speaker identity methods documented; contextual gate not promoted

Recorded tested speaker signals, evidence and failure modes in
docs/speaker-identity-evidence-trials-2026-12-01.md and linked it from the
cross-speaker audit. New contextual ECAPA supplement gate: 7/24 accepted and
correct, 0 accepted errors, 17/24 abstain (29.2% coverage), below frozen 12/24
minimum; stopped without reading the holdout or adjusting rules. Role-purity
expansion paused. No new method or gate was integrated into generation code.
Clarified that pre-existing opt-in --acoustic-merge-veto and explicit
--sentence-boundary-reference remain separate existing paths and were not
changed or revalidated in this work.

## 2026-12-01 — Detached question label before scene narration

Investigated the 2025-12 output where the question-ending digit `2` remained
with the prior prompt and a later isolated `番` appeared before a scene
introduction. Existing recovery already required a weak zero-confidence digit,
an ASR edge, isolated label audio, and a complete preceding question, but it
only accepted a question immediately after the label. The current layout has a
scene introduction before the next question, so it was rejected. Extended the
structural recovery to accept the existing label-before-scene pattern followed
by a question within two seconds. No recording-specific text or timestamp was
added. Source-audio replay and broader regression validation remain pending;
the reported output is not yet marked fixed. See
docs/japanese-sentence-boundary-resolution.md.

Follow-up: diagnosed a separate question split (`男の人はこの後` / `まず何をしますか`). Stage 05 retained the ASR fragments; the generic scorer had only a long-gap penalty and the 1.083 s gap exceeded its 1.0 s grammar limit. Added a structural temporal-frame + ordering-adverb + interrogative-action continuation, bounded by the existing 1.25 s connective limit, without changing global weights. Added these module-level helpers to the resolver cache identity after finding that the first cached replay reused an old stage 05 result. Replayed the full 2025-12 pipeline from cached same-audio Whisper/alignment; stage 05 onward ran, final cue 82 is the complete question, the preceding scene intro remains separate, cue 37/38 are question then `2番`, and validation succeeded. Total 354.85 s. Independent regression coverage remains pending.

2026-12-01 follow-up: fixed the 2025-12 builder cut that emitted `そうですねスムーズに` / `ご案内...`. The sentence was 43 characters and already required a display split; the safe boundary after the exact leading response `そうですね` lost to a later cut because the planner charged a short-character-fragment penalty. Added an exemption for the short-character component only at safe, exact leading complete-response boundaries; no global weights changed and no split is forced when the sentence fits. Such a standalone response cue gets display `。`. Updated normalization to validate source character ranges while allowing presentation punctuation. Cached-upstream full pipeline completed: cue43 `そうですね。` 189.481–190.504; cue44 starts `スムーズにご案内...` 190.504–195.824. Compared stage-07 records: only these two cue records changed (the other 423 match); pipeline validation succeeded. No unit tests were added or run. Unseen response expressions and recordings remain unvalidated; do not report this as a measured category-wide accuracy improvement. See `docs/japanese-sentence-boundary-resolution.md`.

2026-12-08 follow-up: extended the response-boundary candidate to a sentence-initial complete response followed by a discourse launcher (`えっと／ええと／あの／それでは`) only when that boundary is safe and source audio confirms the frozen pause detector and terminal pitch rise. The response boundary is retained through the short-sentence candidate filter and receives high planner priority; it is still not forced, and other cuts/whole sentence remain eligible. On the 2025-12 sentence `そうだねえっと今調理が追いついていないからキッチンの手伝いを優先してくれる`, quiet begins 196.901 s, 463 ms before `えっと`, and terminal-rise detection passes. Full cached-upstream pipeline: cue45 `そうだね。` 196.340–197.364; cue46 starts `えっと今調理...` 197.364–202.384. Stage-07 comparison against immediately preceding run found only sentence41 changed (one cue became two); final validator succeeded. Both target response splits are in latest JSON/SRT. No tests added/run. Limitation: acoustic thresholds are reused from the request-boundary detector and have not been calibrated on independent response/filler controls; listed launcher class and unseen recordings remain pending.
