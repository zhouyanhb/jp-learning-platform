# JP Learning Platform

AI-powered Japanese learning platform focused on the Version 1.0 subtitle pipeline.

## Release

Current package version: `1.0.0`.

Release notes are maintained in `docs/release-1.0.md`.

## Scope

Version 1.0 is limited to the subtitle pipeline:

Audio -> Whisper -> WhisperX Alignment -> Homophone Resolution -> Sentence Boundary Resolution -> Learning Word Normalization -> Subtitle Builder -> Subtitle Merger -> Readability Optimizer -> Subtitle Validator -> Subtitle Writer

Features outside this pipeline are intentionally out of scope for Version 1.0.

## Requirements

- Python 3.12 or newer

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Install ASR support when generating subtitles from audio:

```bash
python -m pip install -e ".[asr]"
python -m pip install -e ".[align]"
```

## Run

```bash
python -m jp_learning_platform
python -m jp_learning_platform status
python -m jp_learning_platform --version
python -m jp_learning_platform transcribe audio.mp3
python -m jp_learning_platform transcribe ./audios
python -m jp_learning_platform transcribe audio.mp3 --export-srt
python -m jp_learning_platform transcribe audio.mp3 --model-size small --device cpu --compute-type int8
python -m jp_learning_platform transcribe audio.mp3 --disable-whisperx
python -m jp_learning_platform transcribe audio.mp3 --no-cache
```

The entrypoint reports the Version 1.0 subtitle pipeline status. External SDK
adapters are supplied through the tool registry and plugin system.

The `transcribe` command accepts one audio/video file or a folder containing
supported media and writes structured `.json` files to `output/` by default.
Video audio is extracted through FFmpeg and cached before the existing audio
pipeline runs. Video results are checked first; after a video miss, the
deterministically extracted audio is hashed so another video with the same
audio can reuse existing Whisper and later-stage results. Use
`--export-srt` when an SRT file should be written beside the JSON output. Use
`--output-dir` only when a custom output directory is needed.
WhisperX forced alignment is enabled by default; use `--disable-whisperx` only
when word-level forced alignment is intentionally unavailable.
Automatic subtitle tail extension is enabled by default for audio and video.
Use `--disable-automatic-subtitle-tail` to turn it off for a run.
Use `--automatic-subtitle-onset` to try earlier playback starts at separated
subtitle boundaries. It requires `mfa` on PATH and the local `japanese_mfa`
acoustic model, dictionary, and G2P model. It is off by default.
A candidate must advance the start by 100–450 ms and retain at least 100 ms
after the previous subtitle, both in batch alignment and in a separate alignment
of the identical audio window and text. The later of the two starts is used.
On supported POSIX MFA installations, one preloaded parent serves both batch
alignment and separate checks. `JP_MFA_ONSET_CONCURRENCY` sets the maximum
number of fresh child processes (integer 1–16, default 2). Any completed job
frees a slot immediately; a failed job stops further scheduling. Invalid settings
are rejected at onset stage entry, including when no candidates exist. The parsed
limit is included in cache identity and recorded as `mfa.concurrency`. This is a
configured upper bound for worker mode; CLI fallback remains sequential.
Each alignment retains its own corpus and alignment state. Worker startup
failures fall back to sequential CLI calls. Stage data records the mode,
fallback reason, and startup, batch, and check timings. Full pronunciation
dictionaries are retained. Separate alignment adds processing time and can
reject useful advances near the 100 ms cutoff. The two runs use the same model
and can share errors.
MFA subprocesses use `PYTHONHASHSEED=0`, overriding any inherited hash seed for
those processes to stabilize corpus ordering. The seed is recorded in stage
data and included in cache identity. Model feature parameters are preserved.
Read-only MFA reproducibility diagnostics are available through
`PYTHONPATH=src python -m experiments.compare_mfa_runs --help`.
New runs record the current hash seed and condition C's one-shot preloaded worker
backend. Historical reports retain their registered settings in `--compare-only`.

MFA onset artifacts also include `data.mfa.job_profiles`: per-job wall-clock
measurements for setup, dictionary loading, feature generation, alignment,
analysis and export. `inclusive_seconds` includes nested steps;
`exclusive_seconds` subtracts instrumented child steps. Do not sum inclusive
measurements or treat concurrent job totals as stage elapsed time. Unavailable
hooks and CLI fallback are explicitly marked. These measurements do not change
alignment parameters or onset eligibility.

Each job also records CPU deltas for the alignment process and its reaped
subprocesses. These are not phase attribution or proof of I/O waiting.
Set `JP_MFA_ONSET_PROFILE=1` to collect `profile.pstats` and a cumulative top-60
function ranking (adds overhead; do not use profiled times for speed claims).
Set `JP_MFA_ONSET_DIAGNOSTICS=<directory>` to retain timing, profiles and logs
in a unique session directory, including failures, before temporary cleanup.
Log subdirectories are preserved. The retained path is printed to stderr and
included in successful stage artifacts. Persistence is best effort; a forced
process kill can leave incomplete diagnostics. Without this setting, detailed
files remain temporary; `data.mfa.job_profiles` still retains task summaries.
CLI fallback has no method-level or CPU profile and is explicitly marked
unavailable. Cached stages do not rerun diagnostics.


During transcription, the command reports the current file and pipeline stage
to stderr. Per-stage JSON artifacts are saved under
`output/.work/<run-name>/<audio-name>/`, while final listening JSON remains at
`output/<audio-name>.json`.

Successful work is cached by audio content, complete analysis configuration,
and stage implementation under `output/.cache/`. Identical reruns reuse the
complete result without decoding or normalizing the audio again. Use
`--no-cache` for an intentionally cold run.

## Checks

```bash
python -m compileall src tests
python -m pytest
```

## Architecture

Version 1.0 architecture documentation is maintained in `docs/architecture.md`.
The source-level layer metadata is defined in `jp_learning_platform.architecture`.

## Domain Models

Core subtitle pipeline models are documented in `docs/domain-models.md`.

## Domain Services

Domain factories, validators, and repository boundaries are documented in
`docs/domain-services.md`.

## Workflow Runtime

Workflow orchestration primitives are documented in `docs/workflow-runtime.md`.

## Pipeline Configuration

Local pipeline configuration defaults are documented in
`docs/pipeline-configuration.md`.

## Local Audio Transcribe CLI

Local audio and folder transcription to structured JSON is documented in
`docs/local-audio-srt-cli.md`.

## Whisper Stage

Whisper transcription stage contracts are documented in `docs/whisper-stage.md`.

## WhisperX Alignment Stage

WhisperX alignment stage contracts are documented in
`docs/whisperx-alignment-stage.md`.

## Subtitle Builder Stage

Subtitle builder stage contracts are documented in
`docs/subtitle-builder-stage.md`.

## Subtitle Merger Stage

Subtitle merger stage contracts are documented in
`docs/subtitle-merger-stage.md`.

## Readability Optimizer Stage

Readability optimizer stage contracts are documented in
`docs/readability-optimizer-stage.md`.

## Subtitle Validator Stage

Subtitle validator stage contracts are documented in
`docs/subtitle-validator-stage.md`.

## Subtitle Writer Stage

Subtitle writer stage contracts are documented in
`docs/subtitle-writer-stage.md`.

## Tool Registry

External tool adapter resolution is documented in `docs/tool-registry.md`.

## Plugin System

Optional capability registration is documented in `docs/plugin-system.md`.

## Audio Loader

Local audio loading is documented in `docs/audio-loader.md`.

## Roadmap

The implementation roadmap is maintained in `.ai/ROADMAP.md`.

### Subtitle syntax analysis

Long subtitle cues use GiNZA dependency parsing over the complete sentence.
Install the local parser and Japanese model with:

```sh
python -m pip install -e ".[subtitle-syntax]"
```

Candidate display boundaries are scored by crossing dependency arcs, completed
predicate clauses and aligned audio pauses, within character and duration limits.
Object, subject, topic, modifier and predicate dependencies are evaluated in
context; there is no special boundary preference for the spelling of a particle.
The model is loaded once, only when a long sentence needs display splitting.
Missing model dependencies produce an installation error rather than silently
falling back to particle-specific scoring.

### Reviewed transcript corrections

For recordings with reviewed source text, supply a source-scoped correction catalog:

```sh
python -m jp_learning_platform transcribe --help
# Add these options to your existing transcribe command:
# --enable-whisperx --reviewed-corrections data/reviewed_transcript_corrections/catalog.json
```

The catalog contains reviewed corrections for the December 2024 N2 recording,
with its reference document recorded alongside the corrections. This is an
explicit review mechanism, not general automatic semantic correction. Each
source phrase must match exactly once after whitespace normalization. Missing
or ambiguous matches are reported and skipped. Corrections spanning ASR
segments merge those spans before WhisperX computes fresh word times; previous
word times are discarded. The stage writes `01a_reviewed_transcript_corrections.json`.
Catalog contents participate in cache fingerprints, so a changed review cannot
reuse the previous corrected result. Other recordings are left unchanged.

### Alignment tails and brief display cues

The CLI repairs anomalously held final words after sentence resolution and before
learning-word normalization. It requires both an unusually long final aligned
word and a stable quiet interval in the original audio. The original and repaired
ends are recorded in `05d_alignment_tail_repair.json`; unavailable or inconclusive
audio leaves the alignment unchanged. Learning-word times are then recomputed.

Display splitting avoids leaving a final piece shorter than 0.65 seconds when an
earlier candidate boundary fits. Independent brief cues may use the following
gap to reach 0.65 seconds, with a 0.04-second margin before the next cue. This
changes subtitle display times only and never moves the next cue or joins
unrelated sentences. The final cue is not extended beyond its known ending.
