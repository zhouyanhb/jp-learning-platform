# Local Audio Transcribe CLI

Homophone candidate prefilter behavior and measured before/after runtime are
documented in `docs/homophone-prefilter-benchmark.md`.

Japanese sentence-boundary and cross-segment dependent-continuation behavior
is documented in `docs/japanese-sentence-boundary-resolution.md`.

The local transcribe CLI generates structured intensive-listening JSON from a
single audio/video file or a folder containing supported media. SRT output is
an optional export.

## Usage

```bash
python -m jp_learning_platform transcribe audio.mp3
python -m jp_learning_platform transcribe lesson.mp4
python -m jp_learning_platform transcribe ./audios
```

Supported video containers are AVI, M4V, MKV, MOV, MP4, and WebM. For video
input, FFmpeg extracts the first audio stream as deterministic mono 16 kHz PCM
before the existing audio loader and transcription stages run. A video without
a decodable audio stream fails with the FFmpeg error instead of producing an
empty transcription.

Generated `.json` files are written to `output/` by default. A custom output
directory can be supplied when needed:

```bash
python -m jp_learning_platform transcribe audio.mp3 --output-dir subtitles
```

Export SRT beside the structured JSON when a subtitle file is needed:

```bash
python -m jp_learning_platform transcribe audio.mp3 --export-srt
```

To apply individually reviewed playback boundaries, add
`--reviewed-subtitle-timing data/reviewed_subtitle_timing/catalog.json`.

For one recording with a UTF-8 speaker-labelled reference, add
`--sentence-boundary-reference "<reference.md>"`. Stage 05 uses adjacent
`女：` and `男：` lines (also `F:` and `M:`) to recover a uniquely matched
handoff using unique matching text on both sides of an original ASR edge,
including an edge between original segments. It does not require a specific
reply or connective and does not infer speakers from text alone. The option
requires morphological analysis and works with a single input file.
Each catalog entry matches audio by SHA-256, then requires a unique exact cue
text and original start/end within one millisecond. A mismatch is recorded and
leaves the cue unchanged. Optional `reviewed_start_seconds` advances a reviewed
start; optional `reviewed_end_seconds` shortens a reviewed ending. At least one
is required, omitted edges remain unchanged, and overlapping another cue is
rejected with a recorded reason. Sentence and word alignment times remain unchanged. Decisions are recorded in the run's
`09a_reviewed_subtitle_timing.json` when stage artifacts are enabled. The
catalog is opt-in and changing it invalidates this stage and later caches.
Reviewed examples are tied to the saved audio and cue output; changed ASR or
display formatting may require a new review rather than a forced match.
The processing stage logs why a correction was not applied and is rerun even
on a cache hit so that warnings and decisions are not lost. Earlier expensive
stages remain cacheable. For video inputs, the reviewed stage sees the extracted
audio, so a catalog hash for the original video will not match: an unmatched
processing audio warning is emitted. A video-level identity mapping has not yet
been implemented. Review the stage artifact and actual processed audio before
creating any video entry.

The command reports per-file stage progress while it runs. Progress is written
to stderr so stdout can continue to list the final generated JSON paths.

## Content-addressed Reuse and Audio Normalization

Caching is enabled by default under `<output-dir>/.cache`. A run identifies the
audio by SHA-256 content rather than its filename, and identifies processing by
the effective stage configuration and implementation. Reuse follows this
order:

1. For video, return the complete result keyed by the original video content.
2. Wait for an already-running identical video task when necessary.
3. On a video miss, reuse or create its deterministic extracted PCM WAV.
4. Hash that PCM and return or resume compatible audio-stage results, including
   results created from a different video container with the same extracted
   audio.
5. Run new model work only after both video-result and extracted-audio reuse
   miss.

Audio inputs use the same stage-level content cache directly, without the
video lookup and extraction steps.

The writer always materializes an output for the current input filename, but a
complete cache hit does not call the audio loader, FFmpeg, Whisper, or later
analysis stages. Whisper, pass-through alignment, and standard WhisperX retain
the original source because they can decode supported compressed audio
directly. Video is the exception: its audio is extracted before loading and
the extracted PCM is reused by Whisper and WhisperX. Both context and
audio writes are atomic, and failed stages are not recorded as successful cache
entries.

Use a cold run for benchmarking or troubleshooting when needed:

```bash
python -m jp_learning_platform transcribe audio.mp3 --no-cache
```

`--no-cache` disables cross-run result, stage, and normalized-audio reuse.

Progress includes separate `pipeline-cache`, `video-audio-extraction`,
`audio-content-cache`, `audio-loader`, `audio-normalization`, individual
model/quality stage, and `pipeline-total` durations. This makes cached and
uncached runs directly comparable.

For a multi-user service, place cache lookup behind the same authorization and
tenant boundary as the uploaded audio and generated result. Content identity
may safely deduplicate computation only when service policy permits it; a hash
match by itself is not authorization to expose another user's result. Cache
retention and capacity cleanup are deployment responsibilities for the local
`<output-dir>/.cache` directory.

ASR model settings can be supplied from the CLI:

```bash
python -m jp_learning_platform transcribe audio.mp3 --model-size small --device cpu --compute-type int8
```

Defaults are:

- `--model-size turbo`
- `--device cpu`
- `--compute-type int8`

Lower-level transcription defaults such as beam size, word timestamps, VAD,
and hallucination silence filtering are centralized in
`docs/pipeline-configuration.md`.

## Quality Stages

The CLI now runs the full subtitle quality workflow:

```text
Video audio extraction (video input only)
-> AudioLoader
-> WhisperStage
-> WhisperXAlignmentStage
-> HomophoneResolutionStage (optional)
-> SentenceBoundaryResolutionStage
-> WordNormalizationStage (optional)
-> SubtitleBuilderStage
-> SubtitleMergerStage
-> ReadabilityOptimizerStage
-> SubtitleValidatorStage
-> SubtitleWriterStage
```

WhisperX forced alignment is enabled by default. It can be disabled explicitly
when the alignment dependency is unavailable:

```bash
python -m jp_learning_platform transcribe audio.mp3 --disable-whisperx
```

Install the optional alignment dependency first:

```bash
python -m pip install -e ".[align]"
```

## Confidence-Gated Retries

The first Whisper pass is intentionally neutral: it fixes the language to
Japanese but does not use a domain prompt or carry previous decoded text across
windows. After that pass, only a bounded number of low-confidence segments are
transcribed again over their original time ranges. A retry may use the nearest
preceding high-confidence text from the same audio as context. Its output
replaces the first pass only when word confidence improves by the configured
margin; otherwise the original result is retained.

## ASR Dependency

The command uses the faster-whisper infrastructure adapter for speech
recognition. Install the optional ASR dependencies before running transcription:

```bash
python -m pip install -e ".[asr]"
```

## Pipeline

The first-stage local CLI uses the existing workflow contracts:

```text
AudioLoader
-> WhisperStage
-> WhisperXAlignmentStage
-> HomophoneResolutionStage (optional)
-> SentenceBoundaryResolutionStage
-> WordNormalizationStage (optional)
-> WordSubtitleBuilder
-> ConservativeSubtitleMerger
-> LocalReadabilityOptimizer
-> DomainSubtitleValidator
-> SubtitleWriterStage
-> ListeningJsonWriter
```

The generated subtitles preserve aligned-word timing through the domain
`Sentence` and `Word` objects. Sudachi writes separate `learning_words` after
sentence boundaries are resolved. The structured JSON schema is version 1.8
(see `docs/listening-json-schema.md`) and contains both collections so study views never need to reinterpret the
authoritative audio timeline.

Optional SRT export writes the same text and timing without additional metadata.

## Progress and Stage Artifacts

Each processed audio file emits one-line progress events for every stage:

```text
[1/2] lesson.mp3 audio-loader started
[1/2] lesson.mp3 audio-loader done 0.01s -> output/.work/20260717_153012_123456/lesson/00_audio_load.json
[1/2] lesson.mp3 whisper started
[1/2] lesson.mp3 whisper done 12.48s -> output/.work/20260717_153012_123456/lesson/01_whisper.json
```

The final structured JSON remains at `output/<audio-name>.json`. When
`--export-srt` is supplied, the optional SRT export is written beside it as
`output/<audio-name>.srt`. Stage artifacts are saved under the output directory:

```text
output/.work/<run-name>/<audio-name>/manifest.json
output/.work/<run-name>/<audio-name>/00_pipeline_cache.json
output/.work/<run-name>/<audio-name>/00_audio_load.json
output/.work/<run-name>/<audio-name>/00_audio_normalization.json
output/.work/<run-name>/<audio-name>/01_whisper.json
output/.work/<run-name>/<audio-name>/02_align.json
output/.work/<run-name>/<audio-name>/02a_forced_alignment.json
output/.work/<run-name>/<audio-name>/04_homophone_resolution.json
output/.work/<run-name>/<audio-name>/05_sentence_boundary_resolution.json
output/.work/<run-name>/<audio-name>/05a_punctuation_attribution.json
output/.work/<run-name>/<audio-name>/06_word_normalization.json
output/.work/<run-name>/<audio-name>/07_build.json
output/.work/<run-name>/<audio-name>/07a_subtitle_display_normalization.json
output/.work/<run-name>/<audio-name>/08_merge.json
output/.work/<run-name>/<audio-name>/09_readability.json
output/.work/<run-name>/<audio-name>/10_validate.json
output/.work/<run-name>/<audio-name>/11_write.json
```

Artifacts contain the source path, output path, file index, stage status,
elapsed time, recorded timestamp, pipeline context, and stage data when the
stage exposes additional data. The manifest records the current stage and the
latest stage artifact path for that audio file.

### 2025-12 おかげ 已确认修正（2026-11-08）

`--reviewed-corrections data/reviewed_transcript_corrections/catalog.json`已包含完整上下文的「昨日ネットに店の紹介記事が出たお金かもね」→「昨日ネットに店の紹介記事が出たおかげかもね」，按文件名与唯一文本匹配，在强制对齐前应用。用户确认依据及当前音频摘要见data/reviewed_transcript_corrections/2025-12-okage-reference.md。匹配并非运行时SHA校验；不是所有お金的全局替换。阶段保留补丁外的空白，并清除目标片段旧词时间以便重新对齐。

当前专项交付为output/jlpt-n2-2025-12-okage-reviewed/，保留最新旧输出的其他字幕，只替换真实重新对齐并生成的目标句/字幕；不是把整份当前代码重放结果直接覆盖旧输出。未处理其他错词、对齐时间或长度目标问题。

### 2025-12 あの 已确认字幕起点（2026-11-08）

已在时间目录中记录第32条「あの完成した花瓶を宅配で送っていただきたいんですが」：原135.881–138.920，用户确认直接截取135.000–138.920完整且无前句。仅提前该字幕起点，不重写句子和词模型时间，不增加统一句首补偿。证据及片段摘要见data/reviewed_subtitle_timing/2025-12-ano-start-review.json；目录按音频SHA、完整字幕文本及原始两端唯一匹配，匹配失败或与其他字幕重叠则不应用并告警。

专项交付output/jlpt-n2-2025-12-okage-ano-reviewed/保留おかげ修正及其他416条字幕。最终JSON结构不增加字段；时间审计仍报告cue_starts_before_sentence，同时以已核验阶段产物标记人工审核，不能据此宣称模型词时间正确。

### 2025-12 カフェ介绍句已确认结束（2026-11-08）

时间目录新增「カフェで男の店員と女の店長が話しています」结束175.071→174.300，起点170.101不变；旧版cue37对应新版cue38，不按序号硬编码。用户确认直接A末尾有下一句，B句尾完整无串音；证据见data/reviewed_subtitle_timing/2025-12-cafe-tail-review.json。按SHA+完整文本+原起止唯一应用，不改下一句起点、句子或词时间，不扩展通用修复阈值。

最新专项交付output/jlpt-n2-2025-12-reviewed/整合おかげ、あの起点和此结束点，417条字幕；与上一份okage-ano交付相比只有第38条结束/duration改变。重新从保存的时间修正前输出应用两条目录记录，审核产物同时保留第32/38条，避免丢失已有审核标识。不是整条ASR重跑或整份音频质量验收。
