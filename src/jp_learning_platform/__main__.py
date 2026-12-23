"""Command line entrypoint for JP Learning Platform."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from collections.abc import Sequence
from pathlib import Path
import sys
from typing import TextIO

from jp_learning_platform import __version__
from jp_learning_platform.application import (
    DEFAULT_OUTPUT_DIRECTORY,
    SubtitlePipelineInputError,
    SubtitlePipelineRequest,
)
from jp_learning_platform.infrastructure import (
    AudioLoader,
    AudioLoaderError,
    AuditableOverlapTextCleaner,
    AuditableRepeatedTextCleaner,
    CompositeSubtitleWriter,
    ConservativeTranscriptAnomalyDetector,
    ConservativeJapaneseQuestionCandidateDetector,
    ConservativeSubtitleMerger,
    ConsoleProgressReporter,
    DEFAULT_HOMOPHONE_MODEL_ID,
    DEFAULT_HOMOPHONE_SCORE_MARGIN,
    DEFAULT_HOMOPHONE_TOP_K,
    DEFAULT_LISTENING_JSON_EXTENSION,
    DEFAULT_WHISPER_COMPUTE_TYPE,
    DEFAULT_WHISPER_DEVICE,
    DEFAULT_WHISPER_MODEL_SIZE,
    DEFAULT_WHISPERX_LANGUAGE,
    BertHomophoneResolver,
    DomainSubtitleValidator,
    FasterWhisperDependencyError,
    FasterWhisperTranscriber,
    FFmpegAudioNormalizer,
    HomophoneResolverDependencyError,
    JapaneseLearningWordNormalizer,
    PauseAwareJapaneseCommaRestorer,
    JapaneseSentenceBoundaryResolver,
    SudachiMorphologicalAnalyzer,
    ListeningJsonWriter,
    LocalPipelineContextCache,
    LocalReadabilityOptimizer,
    SrtSubtitleWriter,
    StageArtifactStore,
    WhisperXAlignerAdapter,
    WordSubtitleBuilder,
    WordNormalizerDependencyError,
)
from jp_learning_platform.workflow import (
    DuplicateSubtitleOutputError,
    SubtitlePipelineRunner,
    SubtitlePipelineRunnerError,
)

_PIPELINE_STAGES = (
    "Audio",
    "Whisper",
    "WhisperX Alignment",
    "Homophone Resolution (optional)",
    "Auditable Overlap Text Cleanup",
    "Auditable Repeated Text Cleanup",
    "Transcript Anomaly Analysis",
    "Sentence Boundary Resolution",
    "Punctuation Attribution",
    "Question Punctuation Candidates",
    "Learning Word Normalization (optional)",
    "Subtitle Builder",
    "Subtitle Display Normalization",
    "Subtitle Merger",
    "Readability Optimizer",
    "Subtitle Validator",
    "Subtitle Writer",
)


HOMOPHONE_DEPENDENCY_MODES = ("off", "audit", "enforce")


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="jp-learning-platform",
        description="Inspect the JP Learning Platform subtitle pipeline release.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Show the package version.",
    )

    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser(
        "status",
        help="Show Version 1.0 subtitle pipeline status.",
    )
    transcribe_parser = subparsers.add_parser(
        "transcribe",
        help="Generate structured listening JSON for an audio/video file or folder.",
    )
    transcribe_parser.add_argument(
        "input_path",
        type=Path,
        help="Audio/video file or folder to transcribe.",
    )
    transcribe_parser.add_argument(
        "--output-dir",
        default=DEFAULT_OUTPUT_DIRECTORY,
        type=Path,
        help=(
            "Directory for generated JSON files and optional SRT exports. "
            "Defaults to output."
        ),
    )
    transcribe_parser.add_argument(
        "--export-srt",
        action="store_true",
        help="Also export SRT subtitles beside the structured JSON output.",
    )
    transcribe_parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable content-addressed result, stage, and normalized-audio reuse.",
    )
    transcribe_parser.add_argument(
        "--model-size",
        default=DEFAULT_WHISPER_MODEL_SIZE,
        help="faster-whisper model size. Defaults to turbo.",
    )
    transcribe_parser.add_argument(
        "--device",
        default=DEFAULT_WHISPER_DEVICE,
        help="Device used by faster-whisper. Defaults to cpu.",
    )
    transcribe_parser.add_argument(
        "--compute-type",
        default=DEFAULT_WHISPER_COMPUTE_TYPE,
        help="faster-whisper compute type. Defaults to int8.",
    )
    transcribe_parser.add_argument(
        "--enable-whisperx",
        action="store_true",
        default=True,
        help="Use WhisperX forced alignment after Whisper transcription (default).",
    )
    transcribe_parser.add_argument(
        "--disable-whisperx",
        action="store_false",
        dest="enable_whisperx",
        help="Disable WhisperX forced alignment.",
    )
    transcribe_parser.add_argument(
        "--whisperx-language",
        default=DEFAULT_WHISPERX_LANGUAGE,
        help="WhisperX alignment language code. Defaults to ja.",
    )
    transcribe_parser.add_argument(
        "--enable-homophone-resolver",
        action="store_true",
        help=(
            "Generate same-reading candidate decisions for review without changing "
            "transcript text. Disabled by default."
        ),
    )
    transcribe_parser.add_argument(
        "--apply-homophone-corrections", action="store_true",
        help="Experimentally apply model-selected homophone candidates to the transcript; requires --enable-homophone-resolver.",
    )
    transcribe_parser.add_argument(
        "--enable-homophone-context-probe-audit",
        action="store_true",
        help=(
            "Record expensive fixed-context shadow probe evidence. "
            "Disabled by default and never changes transcript text."
        ),
    )
    transcribe_parser.add_argument(
        "--enable-word-normalization",
        action="store_true",
        help=(
            "Deprecated no-op: learning-word normalization with Sudachi is "
            "enabled by default."
        ),
    )
    transcribe_parser.add_argument(
        "--disable-word-normalization",
        action="store_true",
        help=(
            "Skip learning-word generation and, unless the homophone resolver "
            "is enabled, Sudachi analysis in the other stages. Output then "
            "contains no learning words."
        ),
    )
    transcribe_parser.add_argument(
        "--homophone-dependency-mode",
        choices=HOMOPHONE_DEPENDENCY_MODES,
        default="off",
        help=(
            "Experimental dependency-parse check for homophone candidates; "
            "requires --enable-homophone-resolver. off (default): not used. "
            "audit: record evidence for corrections that were already "
            "accepted, never changing the result. enforce: also generate "
            "inflected-form candidates and require dependency support for "
            "acceptance. Replacements are only applied when "
            "--apply-homophone-corrections is also set. Compare against a run without it "
            "in a separate output directory."
        ),
    )
    transcribe_parser.add_argument("--homophone-shadow-audit-limit", type=int, default=0,
                                   help="Maximum independent shadow-audit targets; 0 disables it.")
    transcribe_parser.add_argument("--homophone-shadow-audit-segment", type=int, action="append", default=[],
                                   help="Limit independent shadow audit to this segment position; repeatable.")
    transcribe_parser.add_argument("--homophone-shadow-audit-sentence", type=int,
                                   help="Zero-based sentence index within the selected segment.")
    transcribe_parser.add_argument("--homophone-shadow-audit-offset", type=int,
                                   help="Zero-based Unicode code-point offset in the input sentence.")
    transcribe_parser.add_argument("--homophone-shadow-audit-surface",
                                   help="Match the exact original target surface.")
    transcribe_parser.add_argument("--homophone-shadow-audit-include-rejected-decisions", action="store_true",
                                   help="Also audit rejected inflected formal decisions.")
    transcribe_parser.add_argument("--homophone-shadow-audit-include-compound-nouns", action="store_true",
                                   help="Also audit dictionary-decomposable nominal compounds.")
    transcribe_parser.add_argument("--homophone-shadow-audit-candidates", type=int, default=3,
                                   help="Maximum scored candidates per audited target.")
    transcribe_parser.add_argument("--homophone-shadow-audit-model-calls", type=int, default=30,
                                   help="Maximum independent shadow model score calls.")
    transcribe_parser.add_argument("--homophone-shadow-audit-target-model-calls", type=int, default=None,
                                   help="Maximum score calls per independent shadow target "
                                        "(default: estimated 1+N*(1+2K), capped by the global limit).")
    transcribe_parser.add_argument(
        "--homophone-model-id",
        default=DEFAULT_HOMOPHONE_MODEL_ID,
        help=(
            "Masked language model id for homophone resolution. "
            f"Defaults to {DEFAULT_HOMOPHONE_MODEL_ID}."
        ),
    )
    transcribe_parser.add_argument(
        "--homophone-top-k",
        default=DEFAULT_HOMOPHONE_TOP_K,
        type=int,
        help=(
            "Number of language-model candidates to inspect for each token. "
            f"Defaults to {DEFAULT_HOMOPHONE_TOP_K}."
        ),
    )
    transcribe_parser.add_argument(
        "--homophone-score-margin",
        default=DEFAULT_HOMOPHONE_SCORE_MARGIN,
        type=float,
        help=(
            "Required score advantage over the original token before accepting "
            "a same-reading candidate. "
            f"Defaults to {DEFAULT_HOMOPHONE_SCORE_MARGIN}."
        ),
    )

    transcribe_parser.add_argument(
        "--reviewed-corrections", type=Path,
        help="Reviewed source-scoped correction catalog, applied before forced alignment.",
    )
    transcribe_parser.add_argument(
        "--reviewed-subtitle-timing", type=Path,
        help="Reviewed cue timing catalog; applies only to matching audio and subtitle identities.",
    )
    automatic_tail_options = transcribe_parser.add_mutually_exclusive_group()
    automatic_tail_options.add_argument(
        "--automatic-subtitle-tail", action="store_true", default=True,
        help="Extend subtitle playback into sustained low-energy gaps (on by default).",
    )
    automatic_tail_options.add_argument(
        "--disable-automatic-subtitle-tail", dest="automatic_subtitle_tail", action="store_false",
        help="Keep original subtitle endings unless changed by reviewed timing corrections.",
    )
    transcribe_parser.add_argument(
        "--guarded-edge-retry", action="store_true",
        help="Experimental Japanese WhisperX edge repair with baseline playback protection.",
    )
    transcribe_parser.add_argument(
        "--phonetic-shared-boundary", action="store_true",
        help="Move clearly late shared subtitle boundaries using local MFA (off by default).",
    )
    transcribe_parser.add_argument(
        "--phonetic-subtitle-tail", action="store_true",
        help="Extend subtitle tails using agreement between two local MFA alignments (off by default).",
    )
    transcribe_parser.add_argument(
        "--automatic-subtitle-onset", action="store_true",
        help="Try earlier playback starts at separated boundaries using local MFA (off by default).",
    )
    transcribe_parser.add_argument(
        "--enable-response-boundaries", action="store_true",
        help="Split complete short responses before independent replies (experimental, off by default).",
    )
    transcribe_parser.add_argument(
        "--acoustic-merge-veto", action="store_true",
        help="Preserve cross-ASR boundaries when local speaker models agree on a handoff.",
    )
    transcribe_parser.add_argument(
        "--acoustic-shadow-mode", action="store_true",
        help=(
            "Write a read-only acoustic Shadow Report after subtitles are "
            "written. Never changes subtitle output, cache keys, or stage "
            "fingerprints (off by default)."
        ),
    )
    transcribe_parser.add_argument(
        "--acoustic-shadow-report-dir", type=Path, default=None,
        help=(
            "Directory for the acoustic Shadow Report. Defaults to "
            "<output-dir>/acoustic-shadow."
        ),
    )
    transcribe_parser.add_argument(
        "--no-acoustic-shadow-previews", action="store_true",
        help="Skip writing listenable WAV previews for observed windows and candidates.",
    )
    transcribe_parser.add_argument(
        "--experimental-acoustic-boundary-extension", action="store_true",
        help=(
            "Enable experimental one-sided boundary extension using frozen "
            "Round31B/31C/32A algorithms. Default OFF; off = zero behavior change."
        ),
    )
    transcribe_parser.add_argument(
        "--sentence-boundary-reference", type=Path,
        help="UTF-8 speaker-labelled reference for a single input file, used only for sentence boundaries.",
    )
    return parser


def _write_version(output: TextIO) -> None:
    output.write(f"jp-learning-platform {__version__}\n")


def _write_status(output: TextIO) -> None:
    _write_version(output)
    output.write("Version 1.0 subtitle pipeline:\n")
    for index, stage in enumerate(_PIPELINE_STAGES, start=1):
        output.write(f"{index}. {stage}\n")
    output.write(
        "External SDK adapters are supplied through the tool registry and "
        "plugin system.\n"
    )


def _run_transcribe(args: Namespace, output: TextIO, error_output: TextIO) -> int:
    if args.guarded_edge_retry and (
        not args.enable_whisperx or args.whisperx_language != "ja"
        or not (args.phonetic_subtitle_tail and args.phonetic_shared_boundary)
        or args.reviewed_subtitle_timing or args.automatic_subtitle_onset
        or args.apply_homophone_corrections
    ):
        error_output.write("--guarded-edge-retry requires Japanese WhisperX and both phonetic stages, "
                           "without reviewed timing, automatic onset or automatic homophone correction.\n")
        return 1
    if args.automatic_subtitle_onset or args.phonetic_subtitle_tail or args.phonetic_shared_boundary:
        from jp_learning_platform.workflow.automatic_subtitle_onset_stage import (
            check_automatic_subtitle_onset_dependencies,
        )

        try:
            check_automatic_subtitle_onset_dependencies()
        except RuntimeError as error:
            error_output.write(f"{error}\n")
            return 1
    selectors = (args.homophone_shadow_audit_sentence, args.homophone_shadow_audit_offset,
                 args.homophone_shadow_audit_surface)
    if any(x is not None and x < 0 for x in selectors[:2]) or args.homophone_shadow_audit_surface == "":
        error_output.write("Shadow audit indexes must be non-negative and surface cannot be empty.\n")
        return 1
    if any(x is not None for x in selectors) and not args.homophone_shadow_audit_limit:
        error_output.write("Shadow audit selectors require a positive target limit.\n")
        return 1
    if args.homophone_shadow_audit_include_rejected_decisions and not args.homophone_shadow_audit_limit:
        error_output.write("Shadow audit rejected-decision selection requires a positive target limit.\n")
        return 1
    if args.homophone_shadow_audit_include_compound_nouns and not args.homophone_shadow_audit_limit:
        error_output.write("Shadow audit compound-noun selection requires a positive target limit.\n")
        return 1
    if any(x is not None for x in selectors[:2]) and len(args.homophone_shadow_audit_segment) != 1:
        error_output.write("Shadow audit sentence/offset selectors require exactly one segment.\n")
        return 1
    if args.homophone_shadow_audit_limit < 0 or args.homophone_shadow_audit_candidates < 1 or args.homophone_shadow_audit_model_calls < 1 or (args.homophone_shadow_audit_target_model_calls is not None and args.homophone_shadow_audit_target_model_calls < 1) or any(x < 0 for x in args.homophone_shadow_audit_segment):
        error_output.write("Shadow audit limits must be non-negative and candidate/model-call limits positive.\n")
        return 1
    if (args.homophone_shadow_audit_limit or args.homophone_shadow_audit_segment) and not args.enable_homophone_resolver:
        error_output.write("Shadow audit requires --enable-homophone-resolver.\n")
        return 1
    if args.homophone_shadow_audit_segment and not args.homophone_shadow_audit_limit:
        error_output.write("Shadow audit segment selection requires a positive target limit.\n")
        return 1
    if args.homophone_dependency_mode != "off" and not args.enable_homophone_resolver:
        error_output.write(
            "--homophone-dependency-mode requires --enable-homophone-resolver.\n"
        )
        return 1
    if args.apply_homophone_corrections and not args.enable_homophone_resolver:
        error_output.write("--apply-homophone-corrections requires --enable-homophone-resolver.\n")
        return 1
    if args.enable_homophone_resolver:
        error_output.write(
            "Homophone resolver: automatic application ENABLED (experimental); "
            "accepted candidates are written into the transcript.\n"
            if args.apply_homophone_corrections else
            "Homophone resolver: review-only; candidates are recorded in the "
            "stage artifact and the transcript is not changed. "
            "Add --apply-homophone-corrections for the experimental automatic mode.\n"
        )
    resolver_type = JapaneseSentenceBoundaryResolver
    if args.enable_response_boundaries:
        if not _morphological_analysis_enabled(args):
            error_output.write("--enable-response-boundaries requires morphological analysis.\n")
            return 1
        from jp_learning_platform.infrastructure.response_boundary_resolver import ResponseBoundaryResolver

        resolver_type = ResponseBoundaryResolver
    acoustic_merge_veto = None
    if args.acoustic_merge_veto:
        from jp_learning_platform.infrastructure.acoustic_merge_veto import LocalAcousticMergeVeto

        if not _morphological_analysis_enabled(args):
            error_output.write("--acoustic-merge-veto requires morphological analysis.\n")
            return 1
        acoustic_merge_veto = LocalAcousticMergeVeto()
        try:
            acoustic_merge_veto.cache_fingerprint_identity()
        except (ImportError, OSError, ValueError) as error:
            error_output.write(f"Could not load local speaker model files: {error}\n")
            return 1
    speaker_reference_text = None
    if args.sentence_boundary_reference is not None:
        if not args.input_path.is_file():
            error_output.write("--sentence-boundary-reference requires a single input file.\n")
            return 1
        if not _morphological_analysis_enabled(args):
            error_output.write("--sentence-boundary-reference requires morphological analysis.\n")
            return 1
        try:
            speaker_reference_text = args.sentence_boundary_reference.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            error_output.write(f"Could not read sentence boundary reference: {error}\n")
            return 1
    from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer
    writer = _build_writer(args)
    try:
        morphological_analyzer = (
            SudachiMorphologicalAnalyzer()
            if _morphological_analysis_enabled(args)
            else None
        )
    except WordNormalizerDependencyError as error:
        error_output.write(f"{error}\n")
        return 1
    runner = SubtitlePipelineRunner(
        audio_loader=AudioLoader(),
        transcriber=FasterWhisperTranscriber(
            model_size=args.model_size,
            device=args.device,
            compute_type=args.compute_type,
        ),
        builder=WordSubtitleBuilder(analyzer=morphological_analyzer),
        alignment_tail_repairer=AudioAlignmentTailRepairer(),
        writer=writer,
        output_extension=DEFAULT_LISTENING_JSON_EXTENSION,
        aligner=_build_aligner(args),
        reviewed_corrections_json=(args.reviewed_corrections.read_text(encoding="utf-8")
                                   if args.reviewed_corrections else None),
        reviewed_subtitle_timing_json=(args.reviewed_subtitle_timing.read_text(encoding="utf-8")
                                      if args.reviewed_subtitle_timing else None),
        automatic_subtitle_tail=args.automatic_subtitle_tail,
        automatic_subtitle_onset=args.automatic_subtitle_onset,
        phonetic_subtitle_tail=args.phonetic_subtitle_tail,
        phonetic_shared_boundary=args.phonetic_shared_boundary,
        guarded_edge_retry=args.guarded_edge_retry,
        homophone_resolver=_build_homophone_resolver(args),
        overlap_text_cleaner=AuditableOverlapTextCleaner(
            morphological_analyzer=morphological_analyzer
        ),
        repeated_text_cleaner=AuditableRepeatedTextCleaner(
            morphological_analyzer=morphological_analyzer
        ),
        transcript_anomaly_detector=ConservativeTranscriptAnomalyDetector(),
        word_normalizer=_build_word_normalizer(args, morphological_analyzer),
        sentence_boundary_resolver=resolver_type(
            morphological_analyzer=morphological_analyzer,
            speaker_reference_text=speaker_reference_text,
            acoustic_merge_veto=acoustic_merge_veto,
        ),
        punctuation_restorer=(
            PauseAwareJapaneseCommaRestorer(morphological_analyzer)
            if morphological_analyzer is not None
            else None
        ),
        question_punctuation_candidate_detector=(
            ConservativeJapaneseQuestionCandidateDetector(morphological_analyzer)
            if morphological_analyzer is not None
            else None
        ),
        merger=ConservativeSubtitleMerger(),
        optimizer=LocalReadabilityOptimizer(),
        validator=DomainSubtitleValidator(),
        progress_reporter=ConsoleProgressReporter(output=error_output),
        artifact_recorder=StageArtifactStore(
            root_directory=args.output_dir / ".work",
        ),
        cache=(
            None
            if args.no_cache
            else LocalPipelineContextCache(args.output_dir / ".cache")
        ),
        audio_normalizer=FFmpegAudioNormalizer(),
        cache_namespace=(
            f"jp-learning-platform-{__version__}-sentence-provenance-v25"
        ),
        acoustic_shadow_mode=args.acoustic_shadow_mode,
        acoustic_shadow_report_directory=(
            args.acoustic_shadow_report_dir
        ),
        acoustic_shadow_audio_previews=not args.no_acoustic_shadow_previews,
        experimental_acoustic_boundary_extension=(
            args.experimental_acoustic_boundary_extension
        ),
    )

    try:
        from jp_learning_platform.infrastructure.japanese_display_syntax import check_display_syntax_dependencies
        check_display_syntax_dependencies()
        result = runner.run(
            SubtitlePipelineRequest(
                input_path=args.input_path,
                output_directory=args.output_dir,
            )
        )
    except (
        AudioLoaderError,
        DuplicateSubtitleOutputError,
        FasterWhisperDependencyError,
        HomophoneResolverDependencyError,
        WordNormalizerDependencyError,
        RuntimeError,
        SubtitlePipelineInputError,
        SubtitlePipelineRunnerError,
        ValueError,
    ) as error:
        error_output.write(f"{error}\n")
        return 1

    for output_path in result.output_paths:
        output.write(f"{output_path}\n")

    return 0


def _build_writer(args: Namespace) -> ListeningJsonWriter | CompositeSubtitleWriter:
    primary_writer = ListeningJsonWriter(output_directory=args.output_dir)
    if not args.export_srt:
        return primary_writer

    return CompositeSubtitleWriter(
        primary_writer=primary_writer,
        export_writers=(SrtSubtitleWriter(output_directory=args.output_dir),),
    )


def _build_aligner(
    args: Namespace,
) -> WhisperXAlignerAdapter | None:
    if args.enable_whisperx:
        base_aligner = WhisperXAlignerAdapter(
            device=args.device,
            language_code=args.whisperx_language,
        )
    else:
        base_aligner = None

    return base_aligner


def _build_homophone_resolver(args: Namespace) -> BertHomophoneResolver | None:
    if not args.enable_homophone_resolver:
        return None

    dependency_mode = getattr(args, "homophone_dependency_mode", "off")
    syntax_verifier = None
    if dependency_mode != "off":
        from jp_learning_platform.infrastructure.dependency_homophone_verifier import (
            DependencyHomophoneVerifier,
        )

        syntax_verifier = DependencyHomophoneVerifier()
    return BertHomophoneResolver(
        model_id=args.homophone_model_id,
        device=args.device,
        top_k=args.homophone_top_k,
        score_margin=args.homophone_score_margin,
        enable_context_probe_audit=args.enable_homophone_context_probe_audit,
        independent_shadow_limit=args.homophone_shadow_audit_limit,
        independent_shadow_positions=tuple(args.homophone_shadow_audit_segment),
        independent_shadow_sentence=args.homophone_shadow_audit_sentence,
        independent_shadow_offset=args.homophone_shadow_audit_offset,
        independent_shadow_surface=args.homophone_shadow_audit_surface,
        independent_shadow_include_rejected_decisions=args.homophone_shadow_audit_include_rejected_decisions,
        independent_shadow_include_compound_nouns=args.homophone_shadow_audit_include_compound_nouns,
        independent_shadow_candidates=args.homophone_shadow_audit_candidates,
        independent_shadow_model_calls=args.homophone_shadow_audit_model_calls,
        independent_shadow_target_model_calls=args.homophone_shadow_audit_target_model_calls,
        syntax_verifier=syntax_verifier,
        dependency_audit_only=dependency_mode != "enforce",
        apply_automatically=args.apply_homophone_corrections,
    )


def _build_word_normalizer(
    args: Namespace, analyzer: SudachiMorphologicalAnalyzer | None = None,
) -> JapaneseLearningWordNormalizer | None:
    if args.disable_word_normalization:
        return None
    return JapaneseLearningWordNormalizer(analyzer=analyzer)


def _morphological_analysis_enabled(args: Namespace) -> bool:
    """Whether Sudachi analysis feeds the pipeline stages.

    It is on by default. ``--disable-word-normalization`` restores the
    behaviour from before it became the default (no learning words and no
    Sudachi analysis in the boundary and cleanup stages), unless the homophone
    resolver, which needs the analysis, is enabled.
    """
    return not args.disable_word_normalization or args.enable_homophone_resolver


def _run_command(args: Namespace, output: TextIO, error_output: TextIO) -> int:
    if args.version:
        _write_version(output)
        return 0

    if args.command == "transcribe":
        return _run_transcribe(args, output, error_output)

    if args.command in {None, "status"}:
        _write_status(output)
        return 0

    return 0


def main(
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    output = stdout if stdout is not None else sys.stdout
    error_output = stderr if stderr is not None else sys.stderr
    parser = build_parser()
    args = parser.parse_args(argv)
    return _run_command(args, output, error_output)


if __name__ == "__main__":
    raise SystemExit(main())
