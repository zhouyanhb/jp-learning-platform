# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

### Added

- Use recorded ASR boundaries as a small tie-breaker only for safe cue cuts
  independently supported by dependency syntax; preserve selected clause plans.
- Add opt-in, audio-SHA-256 and cue-identity matched reviewed subtitle endings,
  with explicit applied or skipped decisions before final validation.
- Add read-only alignment-tail replay with production decision comparison,
  lineage checks, and configurable shadow thresholds for audio review.

### Fixed

- Recover numbered-item ownership across ASR boundaries using joint sequence
  evidence, preserving counter expressions and separating a confirmed next
  question label without changing recognized text.

- Project selected cue playback starts into explicit source gaps after planning,
  preserving all text cuts and endpoints. Revert the normalization experiment
  that moved a user-rejected cut; retain the listened onset regression.


- Recognize copular discourse restart evidence after marked predicate endings
  without treating tense auxiliaries as that evidence; reconcile explicit
  complete-expression display alternatives while retaining bad-cut assertions.

- Allow diagnostic homophone consumers to read review-only artifacts while
  reporting policy selection separately from actual application; validate output
  against applied decisions and preserve source offsets for unapplied proposals.

- Preserve dependency- and morphology-confirmed adverbial nominal frames
  and their modifier arguments within display cues; retain source text and
  word timing while allowing other long-sentence cuts.
- Keep dependency-confirmed fixed verbal/auxiliary chains together at a
  question-particle candidate, preserving genuine following questions or
  conditional clauses; include the guard in the boundary cache identity.
- Validate reviewed timing catalogs, expose skipped corrections on cached and
  uncached runs, and annotate independently verified review decisions in the
  cue timing audit without suppressing the underlying discrepancy.
- Include alignment-tail decision helpers and audio end detection in that
  stage's cache fingerprint; earlier-stage caches remain reusable.
- Preserve independently framed conversational restarts, including certain
  short acknowledgements, across original and reconstructed ASR boundaries;
  these grammatical cues do not identify speakers.
- Split an independently parsed polite question from a following independent
  clause inside an original ASR segment, while retaining embedded questions;
  this grammatical evidence does not identify speakers.
- Preserve independently framed discourse restarts across conjunctive ASR
  boundaries and keep a following reported-statement boundary intact; the
  decision does not infer speaker identity.
- Separate a paused copular-causal clause from a structurally independent
  discourse restart at a recorded ASR boundary, without inferring speakers;
  register the reviewed 2025 N2 example orthography for pre-alignment correction.
- Reconstruct prefixed nominal dependencies across ASR segments and preserve
  independently parsed polite or imperative sentence boundaries through merging.
- Avoid truncating cue audio at the display duration target when a sentence or
  indivisible word cannot be split safely; retain audio-supported response-tail
  repair and audit abnormal word timings separately.
- Add a read-only cue/learning-word timing audit with validated source
  mappings, partial-word endpoint checks, and explicit unchecked counts.
- Retain a bounded embedded topic and predicate in one cue when no safe
  internal cut has positive syntactic support.
- Let a strongly supported clause boundary compete with a whole short cue,
  preserving tight grammatical continuations and selected boundaries through
  subtitle merging.
- Compare complete clause prefixes when a long dependency parse attaches a
  subject to a later predicate, and protect strong selected clause boundaries
  from subsequent subtitle merging.
- Retain a bounded sentence with an embedded subject clause as one subtitle
  when its safe internal boundaries all have weak syntax support.
- Compare complete-clause cuts with enumeration cuts, allowing a bounded,
  penalized length overrun when a marked subordinate clause is complete.
- Separate a short adverbial response from an independent following clause
  when dependency and timing evidence support a boundary, and retain bounded
  conditional questions as a complete cue when internal evidence is weak.
- Keep a discourse connective attached to its following clause when its
  dependency structure contradicts a proposed question-response boundary.
- Re-evaluate sentence boundaries after an initial split so a complete polite
  question and an independent following predicate can be separated without a
  measured pause; retain embedded questions and incomplete continuations.
- Keep a bounded reported-speech question together when its only preferred
  internal boundary separates the quotation from its reporting predicate.
- Prefer the complete subordinate clause before a short main clause when its
  bounded length and duration allow it, instead of splitting inside the clause.
- Keep a moderately longer subtitle intact when its marked embedded clause has
  no well-supported internal cut and its duration remains within the limit.
- Prefer subtitle cuts that preserve subject–predicate dependencies and avoid
  excessively imbalanced cues when comparing complete display plans.
- Restrict known speaker-turn expected failures to a dedicated exception, skip
  their tests without Sudachi, and report the specific unclosed quotation that
  contains an ambiguous speaker label.
- Report unpaired reference differences with original coordinates and speaker
  labels excluded from comparison; fix direct pytest project imports and update
  the architecture note on speaker diarization.
- Preserve a possible independent boundary when an ambiguous quotative tail is
  followed by the same predicate completed with a sentence-final particle.
- Treat uncertain compound decomposition as an explicit review state instead of
  using coincidental dictionary substrings as proof of a productive split.
- Score independent shadow candidates in the verified formal-output sentence,
  preserving input offsets and skipping targets changed by accepted corrections.
- Sentence-boundary stage fingerprints now include the installed GiNZA parser
  and model versions, because cross-segment merge decisions parse dependencies.
  Upgrading GiNZA re-resolves sentence boundaries and later stages while
  transcription and alignment caches are kept.
- Cache fingerprints include Sudachi and dictionary package versions, including
  the transcriber's retry decisions, and GiNZA model and parser versions for
  sentence boundary resolution and subtitle construction. A Sudachi upgrade
  invalidates transcription and later stages; a GiNZA-only upgrade invalidates
  sentence boundary resolution and later stages.
- Preserve useful lemma candidates for standalone affixes and prefixed verbs,
  without inventing prefixed predicate forms. Learning-word cache fingerprints
  include the morphology rules, while earlier stages retain their cached results.

### Added

- Record reference-labelled cross-speaker merges with same-speaker conjunctive
  continuation controls; keep unresolved cases as strict expected failures.
- Expand reference speaker audits to parse inline turn labels and extract
  same-reference-sentence subtitle cuts for human review.
- Add a reference-based cross-speaker merge audit with repeated-text uncertainty
  and same-run, time-overlap stage traces for manual review.
- Add an offline, bounded speaker-turn shadow probe and reference-anchor
  evaluation for investigating cross-speaker merges without changing subtitles.
- Optionally audit dictionary-supported predicate-plus-nominal-suffix compounds,
  with complete-span checks and explicit abstention from incomparable dependency
  anchors; generated alternatives remain shadow-only and review-required.
- Optionally include rejected formal inflected-word decisions as independent
  shadow-audit targets, retaining sentence morphology and formal decision
  provenance without changing the formal output or existing target order.
- Record per-target budget reasons, including not-started targets and unknown
  causes on execution failures, in independent shadow audit reports.
- Replay exact targets from a review table in one coverage-only batch, sharing
  the model and emitting provenance-checked reports for the review evaluator.
- Independent homophone shadow audits retain sentence-level morphology, check
  replacement boundaries and inflections, and report Sudachi dictionary reading
  alternatives as unconfirmed when audio evidence is unavailable. Formal
  correction remains unchanged.
- Evaluate candidate-level review CSV labels against saved shadow-audit evidence,
  with separate coverage, dependency status and reference-consistency counts.
  Unscored, unavailable and inconclusive cases are not counted as passes.
- Independent homophone shadow audits can select an exact segment, sentence,
  code-point offset and surface, and replay saved stages without retranscribing.
  Ambiguous selections are recorded instead of silently selecting a target.
- Independent homophone shadow audits have per-target and global scoring
  budgets, explicit candidate and dependency statuses, and evaluator coverage
  reporting. Audit failures are recorded without discarding formal output.
- Shadow audit reliability: the candidate cap no longer counts unconfirmed-reading
  candidates, the default per-target budget is estimated and capped by the global
  budget, dependency categories use one shared mapping that separates
  `score_unavailable` from `analysis_unavailable`, and failed-audit reports keep
  the completed-report shape with unknown quantities as `null`.
- Shadow batch replay can score under a shared global budget (`--score`), take
  every unresolved target from the stage artifact (`--all-targets`, review table
  optional), and optionally score unconfirmed readings (`--score-unconfirmed-readings`,
  shadow only; results stay review-required and never authorise replacement).
  Targets not reached when the budget ends are `not_run`, not rejected. The review
  evaluator counts unlabelled shadow candidates and unconfirmed-reading outcomes
  separately from labelled results. Calls made before a mid-scoring failure still
  count against the shared budget, and dependency summaries are split by reading
  evidence (review required, context match without audio, unknown). A shared
  global ceiling is applied to every target, so budget left over keeps scoring.
- Added `homophone_reference_diff`: aligns transcript sentences to a reference script, lists same-reading
  surface differences as human-review candidates (with how the formal homophone stage treated each),
  and counts different-reading and unaligned cases. It never scores or decides a replacement.
- Added `--homophone-dependency-mode {off,audit,enforce}` to expose the existing
  dependency-parse check for homophone candidates (default `off`, unchanged
  behaviour), and an evaluator with labelled replace/keep cases
  (`python -m jp_learning_platform.homophone_dependency_evaluation`) that finds
  corrected sentences after a replacement, matches decisions by exact source
  position, fails ambiguous locations, and reports the stage where each case
  stopped and whether the dependency verifier ran. `audit` attaches the verifier only to already-accepted
  corrections; it is not an independent shadow audit. See
  `docs/homophone-dependency-evaluation.md`.
- Mapped learning words onto subtitle cues. Listening JSON schema 1.8 adds
  `source_start_char`/`source_end_char` to learning words (raw sentence
  offsets) and `learning_word_indexes` / `partial_learning_word_indexes` to
  subtitles. A word cut by a cue boundary is listed in both cues as partial.

- Added morphology to learning words: ordered `lemma_candidates` (several
  when a compound's core is unclear), katakana `reading`, `part_of_speech` and
  the constituent `morphemes` with sentence-relative offsets. Raised the
  listening JSON schema to 1.7.
- Learning-word normalization with Sudachi is now on by default. Use
  `--disable-word-normalization` to skip it; `--enable-word-normalization` is
  a deprecated no-op. A missing Sudachi installation or dictionary now fails before any
  audio processing. The homophone resolver stays optional. `sudachipy` and `sudachidict-core` are
  now declared as default dependencies.

- Added source ranges to display subtitles (`start_char`, `end_char`) and a
  concatenation invariant checked by the domain validator: a sentence's
  subtitles must tile its text and keep its lexical content.
- Made source-range validation strict by default; legacy validation is explicit,
  synthetic source sentences are exported, and significant numeric/word
  punctuation is protected from display rewriting.
- Raised the structured listening JSON schema to 1.6, adding
  `char_offset_unit`, sentence `index`, and subtitle `source_sentence_index`,
  `start_char` and `end_char`.

- Added cached FFmpeg audio extraction for AVI, M4V, MKV, MOV, MP4, and WebM
  inputs before the existing audio subtitle pipeline.

- Added alignment-held-silence and standalone-question-particle sentence
  boundary recovery, connective-clause joining, and maximum-duration subtitle
  merge protection.

- Added content-addressed complete-result and stage caches, process-safe
  duplicate-task coordination, and reusable FFmpeg PCM audio normalization.
- Added explicit cache, audio normalization, per-stage, and end-to-end timing
  output for comparing cold and reused pipeline runs.
- Added separate WhisperX forced-alignment, pyannote diarization, and speaker
  assignment timings while retaining the aggregate alignment duration.

- Added optional Sudachi-backed learning-word normalization that repairs ASR
  fragments while preserving word timing, confidence, and speaker metadata.
- Extended learning-word normalization to join inflectional auxiliaries and
  sahen verb constructions through Sudachi morphology.
- Added longest-first local Sudachi reanalysis for short nominal windows so
  independently recognized nouns are restored without lexical hardcoding.

- Added grammar-aware merging for contiguous cross-segment Japanese dependent
  continuations while preserving punctuation, speaker, and timing boundaries.

- Added sentence-initial Japanese discourse-marker comma restoration without
  changing subtitle boundaries or timing.

- Added risk-based homophone target prefiltering and a reproducible runtime
  benchmark for contextual correction performance.

- Added local audio transcription CLI support for single audio files and
  folders with `output/` as the default output directory.
- Added CLI options for faster-whisper model size, device, and compute type.
- Added full local CLI quality workflow wiring for WhisperX alignment, Qwen
  repair, subtitle merging, readability optimization, and validation stages.
- Added per-file CLI progress logging for local audio transcription.
- Added per-stage JSON artifact persistence under `output/.work/` for local
  audio transcription.
- Added a conservative Qwen repair safety policy that rejects likely content
  additions or deletions before subtitle construction.
- Added internal speaker metadata preservation so subtitle merging keeps
  different speakers in separate SRT cues without displaying speaker labels.
- Added structured intensive-listening JSON as the default local CLI output,
  with SRT available through the optional `--export-srt` flag.
- Added centralized local pipeline configuration defaults for Whisper,
  WhisperX, Qwen repair, subtitle merging, and readability adapters.
- Added optional pyannote.audio speaker diarization for assigning speaker
  identifiers and splitting mixed-speaker subtitle runs.

### Fixed

- Added a second content-cache lookup after video audio extraction so different
  video containers with identical deterministic audio reuse model-stage work.

- Normalized letter-number identifiers, numeric counters, and katakana nominal
  compounds while rejecting incompatible verb-plus-copula auxiliary chains.

- Required independent timing and sentence-final-form evidence before treating
  an aligned `か` as a question boundary, preserving continuous non-final uses
  without lexical exception lists.

- Deferred FFmpeg PCM normalization until an exact-sample adapter such as
  pyannote diarization requires it, avoiding conversion for ordinary MP3
  transcription and preserving cached Whisper work on later-stage failure.
- Kept required pyannote PCM conversion active during `--no-cache` cold runs
  while continuing to disable cross-run artifact reuse.

- Made homophone correction fail closed unless ASR confidence, absolute model
  probability, contextual score ratio, reading, word class, and script profile
  independently support the replacement.
- Added conflict-safe document consistency propagation from strict homophone
  confirmations to matching high-confidence occurrences.
- Extended confirmed propagation to locally better candidates rejected only by
  the strict contextual score-ratio gate.

- Made the package entrypoint report release status and version output when run
  directly.
- Passed pyannote diarization tokens with `use_auth_token` first while keeping
  a `token` fallback for newer pyannote APIs.

## [1.0.0] - 2026-07-17

### Changed

- Released Version 1.0.0 and synchronized package metadata.

### Added

- Added workflow subtitle writer stage contracts and orchestration tests.
- Added workflow subtitle validator stage contracts and orchestration tests.
- Added workflow readability optimizer stage contracts and orchestration tests.
- Added workflow subtitle merger stage contracts and orchestration tests.
- Added workflow subtitle builder stage contracts and orchestration tests.
- Added workflow Qwen repair stage contracts and orchestration tests.
- Added workflow WhisperX alignment stage contracts and orchestration tests.
- Added workflow Whisper stage contracts and orchestration tests.
- Added infrastructure audio loader for supported local audio files.
- Added audio loader tests and documentation.
- Added plugin system contracts for plugin metadata, activation, registration,
  context, and registry errors.
- Added plugin system tests and documentation.
- Added infrastructure tool registry for resolving external tool adapters.
- Added tool registry tests and documentation.
- Added workflow runtime primitives for stages, pipelines, workflows, stage
  results, and ordered execution.
- Added workflow runtime tests and documentation.
- Added domain services for model construction, document validation, and the
  document repository boundary.
- Added domain service tests and documentation.
- Added immutable subtitle pipeline domain models for words, sentences,
  segments, subtitles, documents, and pipeline context.
- Added domain model validation tests and documentation.
- Added Version 1.0 architecture documentation for DDD, Clean Architecture,
  workflow, infrastructure, and plugin boundaries.
- Added source-level architecture boundary metadata and package namespaces.
- Added tests for architecture package registration and dependency rules.
- Initialized the Python package structure for the JP Learning Platform.
- Added project metadata and pytest configuration.
- Added a minimal runnable package entrypoint.
- Added CI checks for compilation and tests.

### Homophone observability (2026-11-07)

- Record actual application separately from model candidate acceptance, preserve review information in stage artifacts, validate historical mode evidence, and stop unsupported review-only consumers before they infer applied edits.
- Announce the current application mode and verify cache reuse when switching modes.

- Preserve a paused evaluative restart with an explanatory nominalizer, with recorded downstream JSON/SRT regression and helper-source cache identity.

- Preserve a slightly over-length final main clause after a dependency-supported subordinate-clause boundary, retaining the existing duration cap and punctuation ownership.

- Avoid rewarding a quoted complement before its reporting predicate as a completed display clause.

- Apply the user-confirmed 2025-12 N2 お金→おかげ correction through the source-scoped reviewed catalog; preserve whitespace outside local reviewed patches so re-alignment retains existing utterance boundary hints.

- Support exact-audio/cue reviewed earlier starts alongside existing shorter endings, reject overlaps, and annotate both in the timing audit; apply the user-confirmed 2025-12「あの」start without changing word or sentence timings.

- Record and apply the user-confirmed 2025-12 cafe-introduction cue ending, preserving the prior reviewed onset and おかげ correction.

- Include the subtitle builder's active module-level display helpers, default parser wrappers and short-response detector dependencies in its cache identity. Helper edits now invalidate the builder and downstream caches while retaining unrelated cached prefixes; display rules and existing outputs are unchanged.
