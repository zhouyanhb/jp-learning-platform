# Architecture

This repository uses:

- Domain Driven Design
- Clean Architecture
- Workflow Engine
- Tool Registry
- Plugin System

Architecture is frozen for Version 1.0.

---

# Layers

```
Application

↓

Workflow

↓

Domain

↓

Infrastructure

↓

SDK
```

---

# Workflow

Workflow orchestrates execution.

Workflow never contains business logic.

---

# Stage

One Stage.

One Responsibility.

Stages communicate only through PipelineContext.

---

# Domain

Domain owns all business rules.

Domain never depends on Infrastructure.

---

# Infrastructure

Infrastructure wraps third-party libraries.

Examples:

- Whisper
- WhisperX
- Qwen API
- FFmpeg

---

# Plugin

Plugins are optional capabilities.

Plugins register themselves.

Workflow depends on interfaces only.

---

# Tool Registry

All external tools are resolved through Tool Registry.

Workflow never instantiates SDK directly.

---

# Repository Layout

```
docs/

src/

tests/

scripts/

diagrams/
```

Repository structure is stable.

Avoid unnecessary restructuring.

---

# Architecture Specification

Detailed implementation documentation lives in:

```
docs/architecture.md
```

Layer boundary metadata lives in:

```
src/jp_learning_platform/architecture.py
```

Workflow runtime implementation lives in:

```
src/jp_learning_platform/workflow/runtime.py
```

Local audio SRT pipeline runner implementation lives in:

```
src/jp_learning_platform/workflow/subtitle_pipeline_runner.py
```

Tool registry implementation lives in:

```
src/jp_learning_platform/infrastructure/tool_registry.py
```

Plugin system implementation lives in:

```
src/jp_learning_platform/plugins/system.py
```

Audio loader implementation lives in:

```
src/jp_learning_platform/infrastructure/audio_loader.py
```

Faster Whisper transcription adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/faster_whisper_transcriber.py
```

Word-aware subtitle builder adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/word_subtitle_builder.py
```

Japanese learning-word normalization adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/japanese_word_normalizer.py
```

SRT subtitle writer adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/srt_subtitle_writer.py
```

WhisperX alignment adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/whisperx_aligner.py
```

Acoustic speaker diarization is not part of the production pipeline. An earlier
pyannote.audio adapter existed (see the historical session log) but is no longer in
the source tree, and the current Word, Sentence, Segment and Subtitle models carry no
speaker identity. A bounded, offline diagnostic probe lives in:

```
experiments/speaker_turn_shadow.py
experiments/evaluate_speaker_shadow.py
```

It writes raw crop-local diarization intervals and never changes subtitles, caches or
merge decisions; see docs/speaker-turn-shadow-evaluation.md.

Qwen repair adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/qwen_repairer.py
```

Local subtitle quality adapter implementation lives in:

```
src/jp_learning_platform/infrastructure/subtitle_quality.py
```

Local subtitle pipeline configuration defaults live in:

```
src/jp_learning_platform/infrastructure/pipeline_config.py
```

Whisper stage implementation lives in:

```
src/jp_learning_platform/workflow/whisper_stage.py
```

WhisperX alignment stage implementation lives in:

```
src/jp_learning_platform/workflow/whisperx_alignment_stage.py
```

Qwen repair stage implementation lives in:

```
src/jp_learning_platform/workflow/qwen_repair_stage.py
```

Subtitle builder stage implementation lives in:

```
src/jp_learning_platform/workflow/subtitle_builder_stage.py
```

Subtitle merger stage implementation lives in:

```
src/jp_learning_platform/workflow/subtitle_merger_stage.py
```

Readability optimizer stage implementation lives in:

```
src/jp_learning_platform/workflow/readability_optimizer_stage.py
```

Subtitle validator stage implementation lives in:

```
src/jp_learning_platform/workflow/subtitle_validator_stage.py
```

Subtitle writer stage implementation lives in:

```
src/jp_learning_platform/workflow/subtitle_writer_stage.py
```
