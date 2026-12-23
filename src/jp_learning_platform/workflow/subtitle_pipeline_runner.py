"""Subtitle pipeline runner for local audio inputs."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from hashlib import sha256
import inspect
import json
from pathlib import Path
from time import monotonic
from typing import Protocol

from jp_learning_platform.application import (
    AudioInputDiscovery,
    SubtitlePipelineItemResult,
    SubtitlePipelineRequest,
    SubtitlePipelineResult,
)
from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
    AcousticShadowObserver,
)
from jp_learning_platform.workflow.progress import (
    NoOpProgressReporter,
    PipelineProgressEvent,
    PipelineProgressStatus,
    ProgressReporter,
    StageArtifactRecord,
    StageArtifactRecorder,
    StagePhaseTiming,
)
from jp_learning_platform.workflow.homophone_stage import (
    HomophoneResolutionStage,
    HomophoneResolver,
)
from jp_learning_platform.workflow.qwen_repair_stage import QwenRepairStage, QwenRepairer
from jp_learning_platform.workflow.readability_optimizer_stage import (
    ReadabilityOptimizer,
    ReadabilityOptimizerStage,
)
from jp_learning_platform.workflow.sentence_boundary_stage import (
    SentenceBoundaryResolutionStage,
    SentenceBoundaryResolver,
)
from jp_learning_platform.workflow.overlap_text_cleanup_stage import (
    OverlapTextCleaner,
    OverlapTextCleanupStage,
)
from jp_learning_platform.workflow.repeated_text_cleanup_stage import (
    RepeatedTextCleaner,
    RepeatedTextCleanupStage,
)
from jp_learning_platform.workflow.punctuation_attribution_stage import (
    InternalPunctuationRestorer,
    PunctuationAttributionStage,
)
from jp_learning_platform.workflow.question_punctuation_candidate_stage import (
    QuestionPunctuationCandidateDetector,
    QuestionPunctuationCandidateStage,
)
from jp_learning_platform.workflow.subtitle_display_normalization_stage import (
    SubtitleDisplayNormalizationStage,
)
from jp_learning_platform.workflow.transcript_anomaly_stage import (
    TranscriptAnomalyAnalysisStage,
    TranscriptAnomalyIsolationStage,
    TranscriptAnomalyDetector,
)
from jp_learning_platform.workflow.transcript_omission_shadow_stage import (
    TranscriptOmissionShadowStage,
)
from jp_learning_platform.workflow.word_normalization_stage import (
    WordNormalizationStage,
    WordNormalizer,
)
from jp_learning_platform.workflow.runtime import (
    ExecutionEngine,
    Stage,
    StageExecutionEvent,
    Workflow,
    create_pipeline,
)
from jp_learning_platform.workflow.subtitle_builder_stage import (
    SubtitleBuilder,
    SubtitleBuilderStage,
)
from jp_learning_platform.workflow.subtitle_merger_stage import (
    SubtitleMerger,
    SubtitleMergerStage,
)
from jp_learning_platform.workflow.subtitle_validator_stage import (
    SubtitleValidator,
    SubtitleValidatorStage,
)
from jp_learning_platform.workflow.subtitle_writer_stage import (
    SubtitleWriter,
    SubtitleWriterStage,
)
from jp_learning_platform.workflow.whisper_stage import WhisperStage, WhisperTranscriber
from jp_learning_platform.workflow.whisperx_alignment_stage import (
    WhisperXAligner,
    WhisperXAlignmentStage,
)

DEFAULT_SUBTITLE_OUTPUT_EXTENSION = ".srt"
DEFAULT_AUDIO_HASH_CHUNK_BYTES = 1024 * 1024


class AudioLoader(Protocol):
    """Audio loader contract required by the pipeline runner."""

    def load(self, source_path: Path) -> object:
        """Validate and load a local audio source."""


class PipelineContextCache(Protocol):
    """Content-addressed cache required by the runner."""

    def audio_digest(self, source_path: Path) -> str: ...

    def load_context(
        self, audio_digest: str, stage_fingerprint: str
    ) -> PipelineContext | None: ...

    def save_context(
        self,
        audio_digest: str,
        stage_fingerprint: str,
        context: PipelineContext,
    ) -> Path: ...

    def work_lock(self, audio_digest: str, pipeline_fingerprint: str) -> object: ...

    def normalized_audio_directory(self, audio_digest: str) -> Path: ...


class AudioNormalizer(Protocol):
    """Normalize uploaded media for audio-model stages."""

    def normalize(
        self,
        source_path: Path,
        cache_directory: Path,
        audio_digest: str,
    ) -> Path: ...


class SubtitlePipelineRunnerError(RuntimeError):
    """Base error for subtitle pipeline runner failures."""


class DuplicateSubtitleOutputError(SubtitlePipelineRunnerError):
    """Raised when multiple audio inputs would write the same subtitle path."""

    def __init__(self, output_path: Path) -> None:
        self.output_path = output_path
        super().__init__(f"Duplicate subtitle output path: {output_path}")


class VideoAudioExtractionError(SubtitlePipelineRunnerError):
    """Raised when a video source cannot be prepared for audio processing."""


def _normalize_output_extension(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("output_extension must be a string.")

    normalized = value.strip()
    if not normalized:
        raise ValueError("output_extension must not be empty.")

    if not normalized.startswith("."):
        raise ValueError("output_extension must start with a dot.")

    if "/" in normalized or "\\" in normalized:
        raise ValueError("output_extension must not contain path separators.")

    return normalized


@dataclass(frozen=True, slots=True)
class _PipelineRunProgress:
    source_path: Path
    output_path: Path
    file_index: int
    file_total: int
    reporter: ProgressReporter
    artifact_recorder: StageArtifactRecorder | None = None

    def emit(
        self,
        stage_name: str,
        status: PipelineProgressStatus,
        context: PipelineContext,
        elapsed_seconds: float | None = None,
        data: object | None = None,
        message: str = "",
    ) -> None:
        artifact_path = None
        if self.artifact_recorder is not None:
            artifact_path = self.artifact_recorder.record(
                StageArtifactRecord(
                    source_path=self.source_path,
                    output_path=self.output_path,
                    file_index=self.file_index,
                    file_total=self.file_total,
                    stage_name=stage_name,
                    status=status,
                    context=context,
                    elapsed_seconds=elapsed_seconds,
                    data=data,
                    message=message,
                )
            )

        self.reporter.report(
            PipelineProgressEvent(
                source_path=self.source_path,
                output_path=self.output_path,
                file_index=self.file_index,
                file_total=self.file_total,
                stage_name=stage_name,
                status=status,
                elapsed_seconds=elapsed_seconds,
                artifact_path=artifact_path,
                message=message,
            )
        )

    def stage_started(self, event: StageExecutionEvent) -> None:
        self.emit(
            stage_name=event.stage_name,
            status=PipelineProgressStatus.STARTED,
            context=event.context,
        )

    def stage_succeeded(self, event: StageExecutionEvent) -> None:
        if isinstance(event.data, tuple) and all(
            isinstance(item, StagePhaseTiming) for item in event.data
        ):
            for phase in event.data:
                self.emit(
                    stage_name=phase.phase_name,
                    status=PipelineProgressStatus.SUCCEEDED,
                    context=event.context,
                    elapsed_seconds=phase.elapsed_seconds,
                    data=phase,
                    message=f"component-of:{event.stage_name}",
                )
        self.emit(
            stage_name=event.stage_name,
            status=PipelineProgressStatus.SUCCEEDED,
            context=event.context,
            elapsed_seconds=event.elapsed_seconds,
            data=event.data,
        )

    def stage_failed(self, event: StageExecutionEvent) -> None:
        self.emit(
            stage_name=event.stage_name,
            status=PipelineProgressStatus.FAILED,
            context=event.context,
            elapsed_seconds=event.elapsed_seconds,
            message=event.error_message,
        )

    def total_finished(
        self,
        *,
        elapsed_seconds: float,
        succeeded: bool,
        message: str = "",
    ) -> None:
        """Report end-to-end time without creating a stage artifact."""
        self.reporter.report(
            PipelineProgressEvent(
                source_path=self.source_path,
                output_path=self.output_path,
                file_index=self.file_index,
                file_total=self.file_total,
                stage_name="pipeline-total",
                status=(
                    PipelineProgressStatus.SUCCEEDED
                    if succeeded
                    else PipelineProgressStatus.FAILED
                ),
                elapsed_seconds=elapsed_seconds,
                message=message,
            )
        )


@dataclass(frozen=True, slots=True)
class SubtitlePipelineRunner:
    """Run the local audio subtitle output pipeline."""

    audio_loader: AudioLoader
    transcriber: WhisperTranscriber
    builder: SubtitleBuilder
    writer: SubtitleWriter
    aligner: WhisperXAligner | None = None
    repairer: QwenRepairer | None = None
    reviewed_corrections_json: str | None = None
    reviewed_subtitle_timing_json: str | None = None
    alignment_tail_repairer: object | None = None
    homophone_resolver: HomophoneResolver | None = None
    word_normalizer: WordNormalizer | None = None
    sentence_boundary_resolver: SentenceBoundaryResolver | None = None
    punctuation_restorer: InternalPunctuationRestorer | None = None
    question_punctuation_candidate_detector: (
        QuestionPunctuationCandidateDetector | None
    ) = None
    overlap_text_cleaner: OverlapTextCleaner | None = None
    repeated_text_cleaner: RepeatedTextCleaner | None = None
    transcript_anomaly_detector: TranscriptAnomalyDetector | None = None
    merger: SubtitleMerger | None = None
    optimizer: ReadabilityOptimizer | None = None
    validator: SubtitleValidator | None = None
    discovery: AudioInputDiscovery = AudioInputDiscovery()
    engine: ExecutionEngine = ExecutionEngine()
    progress_reporter: ProgressReporter = NoOpProgressReporter()
    artifact_recorder: StageArtifactRecorder | None = None
    cache: PipelineContextCache | None = None
    audio_normalizer: AudioNormalizer | None = None
    cache_namespace: str = "subtitle-pipeline-v1"
    output_extension: str = DEFAULT_SUBTITLE_OUTPUT_EXTENSION
    automatic_subtitle_tail: bool = True
    automatic_subtitle_onset: bool = False
    phonetic_subtitle_tail: bool = False
    phonetic_shared_boundary: bool = False

    # Acoustic Local Realignment Shadow Mode. Default off. The observer is not
    # a Stage: it never appears in ``_stages()``, never contributes to
    # ``_cumulative_stage_fingerprints()``, and never touches the pipeline
    # context cache. See ``infrastructure/acoustic_shadow_observer.py``.
    acoustic_shadow_mode: bool = False
    acoustic_shadow_report_directory: Path | None = None
    acoustic_shadow_audio_previews: bool = True
    acoustic_shadow_observer: object | None = None

    # Experimental acoustic boundary extension. Default off; off = zero behavior change.
    # Independent of acoustic_shadow_mode. Uses frozen R31B/R31C/R32A algorithms.
    experimental_acoustic_boundary_extension: bool = False
    guarded_edge_retry: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "output_extension",
            _normalize_output_extension(self.output_extension),
        )

    def run(self, request: SubtitlePipelineRequest) -> SubtitlePipelineResult:
        if not isinstance(request, SubtitlePipelineRequest):
            raise TypeError("request must be a SubtitlePipelineRequest.")

        audio_paths = self.discovery.discover(request.input_path)
        output_paths = tuple(
            self.output_path_for(source_path, request.output_directory)
            for source_path in audio_paths
        )
        self._ensure_unique_outputs(output_paths)

        request.output_directory.mkdir(parents=True, exist_ok=True)

        items: list[SubtitlePipelineItemResult] = []
        file_total = len(audio_paths)
        for file_index, (source_path, output_path) in enumerate(
            zip(audio_paths, output_paths, strict=True),
            start=1,
        ):
            file_started_at = monotonic()
            context = PipelineContext(
                run_id=f"transcribe-{source_path.stem}",
                document=Document(source_path=source_path),
                working_directory=self._working_directory_for(
                    source_path,
                    request.output_directory,
                ),
            )
            progress = _PipelineRunProgress(
                source_path=source_path,
                output_path=output_path,
                file_index=file_index,
                file_total=file_total,
                reporter=self.progress_reporter,
                artifact_recorder=self.artifact_recorder,
            )
            try:
                if self.cache is None:
                    self._execute_uncached(
                        source_path=source_path,
                        context=context,
                        progress=progress,
                    )
                else:
                    self._execute_cached(
                        source_path=source_path,
                        context=context,
                        progress=progress,
                    )
            except Exception as error:
                progress.total_finished(
                    elapsed_seconds=monotonic() - file_started_at,
                    succeeded=False,
                    message=str(error),
                )
                raise

            progress.total_finished(
                elapsed_seconds=monotonic() - file_started_at,
                succeeded=True,
            )
            items.append(
                SubtitlePipelineItemResult(
                    source_path=source_path,
                    output_path=output_path,
                )
            )

        return SubtitlePipelineResult(items=tuple(items))

    def _execute_uncached(
        self,
        *,
        source_path: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> None:
        processing_source_path = source_path
        normalized = False
        if self.discovery.is_video(source_path):
            processing_source_path = self._extract_video_audio(
                source_path=source_path,
                audio_digest=None,
                cache_directory=context.working_directory / "video-audio",
                context=context,
                progress=progress,
            )
            context = _rebind_context(
                context,
                source_path=processing_source_path,
                working_directory=context.working_directory,
                run_id=context.run_id,
            )
            normalized = True
        self._load_audio(processing_source_path, context, progress)
        stages = self._stages()
        processing_stages = stages[:-1]
        writer_stage = stages[-1]
        for stage in processing_stages:
            if (
                not normalized
                and self.audio_normalizer is not None
                and _stage_requires_normalized_audio(stage)
            ):
                context = _rebind_context(
                    context,
                    source_path=self._normalize_audio(
                        source_path=processing_source_path,
                        audio_digest=None,
                        cache_directory=context.working_directory / "audio",
                        context=context,
                        progress=progress,
                    ),
                    working_directory=context.working_directory,
                    run_id=context.run_id,
                )
                normalized = True
            context = self._execute_stages((stage,), context, progress)

        context = _rebind_context(
            context,
            source_path=source_path,
            working_directory=context.working_directory,
            run_id=context.run_id,
        )
        context = self._apply_acoustic_boundary_extension(
            source_path=source_path,
            context=context,
            execution_path="uncached",
            progress=progress,
        )
        self._execute_stages((writer_stage,), context, progress)
        self._observe_acoustic_shadow(
            source_path=source_path,
            context=context,
            execution_path="uncached",
            progress=progress,
        )

    def _execute_cached(
        self,
        *,
        source_path: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> None:
        assert self.cache is not None
        if self.discovery.is_video(source_path):
            self._execute_cached_video(
                source_path=source_path,
                context=context,
                progress=progress,
            )
            return

        cache_stage_name = "pipeline-cache"
        progress.emit(
            stage_name=cache_stage_name,
            status=PipelineProgressStatus.STARTED,
            context=context,
        )
        cache_started_at = monotonic()
        audio_digest = self.cache.audio_digest(source_path)
        stages = self._stages()
        processing_stages = stages[:-1]
        writer_stage = stages[-1]
        fingerprints = _cumulative_stage_fingerprints(
            self.cache_namespace,
            processing_stages,
            audio_normalizer=self.audio_normalizer,
        )
        pipeline_fingerprint = fingerprints[-1]

        with self.cache.work_lock(audio_digest, pipeline_fingerprint):
            context = self._resume_cached_processing(
                cache_digest=audio_digest,
                fingerprints=fingerprints,
                processing_stages=processing_stages,
                processing_source_path=source_path,
                context=context,
                progress=progress,
                cache_stage_name=cache_stage_name,
                cache_started_at=cache_started_at,
                normalized=False,
            )

            context = _rebind_context(
                context,
                source_path=source_path,
                working_directory=context.working_directory,
                run_id=context.run_id,
            )
            context = self._apply_acoustic_boundary_extension(
                source_path=source_path,
                context=context,
                execution_path="cached",
                progress=progress,
            )
            self._execute_stages((writer_stage,), context, progress)
            self._observe_acoustic_shadow(
                source_path=source_path,
                context=context,
                execution_path="cached",
                progress=progress,
            )

    def _execute_cached_video(
        self,
        *,
        source_path: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> None:
        assert self.cache is not None
        stages = self._stages()
        processing_stages = stages[:-1]
        writer_stage = stages[-1]
        video_digest = self.cache.audio_digest(source_path)
        video_fingerprints = _cumulative_stage_fingerprints(
            self.cache_namespace,
            processing_stages,
            audio_normalizer=self.audio_normalizer,
            source_preprocessor=self.audio_normalizer,
        )
        video_pipeline_fingerprint = video_fingerprints[-1]
        cache_stage_name = "pipeline-cache"
        progress.emit(
            stage_name=cache_stage_name,
            status=PipelineProgressStatus.STARTED,
            context=context,
        )
        cache_started_at = monotonic()

        with self.cache.work_lock(video_digest, video_pipeline_fingerprint):
            # Reviewed timing must execute on every run so skipped decisions
            # and provenance remain visible, even on a video result cache hit.
            cached_context = (None if self.reviewed_subtitle_timing_json is not None or self.automatic_subtitle_tail
                              or self.automatic_subtitle_onset or self.phonetic_subtitle_tail or self.phonetic_shared_boundary
                              else self.cache.load_context(video_digest, video_pipeline_fingerprint))
            progress.emit(
                stage_name=cache_stage_name,
                status=PipelineProgressStatus.SUCCEEDED,
                context=cached_context or context,
                elapsed_seconds=monotonic() - cache_started_at,
                message="complete-result-hit" if cached_context else "miss",
            )
            if cached_context is None:
                extracted_path = self._extract_video_audio(
                    source_path=source_path,
                    audio_digest=video_digest,
                    cache_directory=self.cache.normalized_audio_directory(
                        video_digest
                    ),
                    context=context,
                    progress=progress,
                )
                extracted_digest = self.cache.audio_digest(extracted_path)
                audio_fingerprints = _cumulative_stage_fingerprints(
                    self.cache_namespace,
                    processing_stages,
                    audio_normalizer=self.audio_normalizer,
                )
                audio_cache_stage = "audio-content-cache"
                progress.emit(
                    stage_name=audio_cache_stage,
                    status=PipelineProgressStatus.STARTED,
                    context=context,
                )
                audio_cache_started_at = monotonic()
                with self.cache.work_lock(
                    extracted_digest,
                    audio_fingerprints[-1],
                ):
                    context = self._resume_cached_processing(
                        cache_digest=extracted_digest,
                        fingerprints=audio_fingerprints,
                        processing_stages=processing_stages,
                        processing_source_path=extracted_path,
                        context=context,
                        progress=progress,
                        cache_stage_name=audio_cache_stage,
                        cache_started_at=audio_cache_started_at,
                        normalized=True,
                    )
                self.cache.save_context(
                    video_digest,
                    video_pipeline_fingerprint,
                    context,
                )
            else:
                context = cached_context

            context = _rebind_context(
                context,
                source_path=source_path,
                working_directory=context.working_directory,
                run_id=context.run_id,
            )
            context = self._apply_acoustic_boundary_extension(
                source_path=source_path,
                context=context,
                execution_path="cached-video",
                progress=progress,
            )
            self._execute_stages((writer_stage,), context, progress)
            self._observe_acoustic_shadow(
                source_path=source_path,
                context=context,
                execution_path="cached-video",
                progress=progress,
            )

    def _resume_cached_processing(
        self,
        *,
        cache_digest: str,
        fingerprints: tuple[str, ...],
        processing_stages: tuple[Stage, ...],
        processing_source_path: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
        cache_stage_name: str,
        cache_started_at: float,
        normalized: bool,
    ) -> PipelineContext:
        assert self.cache is not None
        # Resume before playback timing changes; their decisions and warnings are not
        # contained in cached PipelineContext, so a later hit would hide them.
        review_index = next((i for i, stage in enumerate(processing_stages)
                             if stage.name in {'reviewed-subtitle-timing', 'automatic-subtitle-tail',
                                               'automatic-subtitle-onset', 'phonetic-subtitle-tail',
                                               'phonetic-shared-boundary'}),
                            len(fingerprints))
        if self.guarded_edge_retry:
            # The two branches share one live first-pass model output.
            review_index = next(i for i, s in enumerate(processing_stages)
                                if isinstance(s, WhisperXAlignmentStage))
        cached_index, cached_context = self._longest_cached_context(
            cache_digest, fingerprints[:review_index],
        )
        cache_message = (
            "complete-result-hit"
            if cached_index == len(processing_stages) - 1
            else "stage-prefix-hit"
            if cached_context is not None
            else "miss"
        )
        progress.emit(
            stage_name=cache_stage_name,
            status=PipelineProgressStatus.SUCCEEDED,
            context=cached_context or context,
            elapsed_seconds=monotonic() - cache_started_at,
            message=cache_message,
        )
        if cached_context is not None:
            context = _rebind_context(
                cached_context,
                source_path=processing_source_path,
                working_directory=context.working_directory,
                run_id=context.run_id,
            )
        elif context.document.source_path != processing_source_path:
            context = _rebind_context(
                context,
                source_path=processing_source_path,
                working_directory=context.working_directory,
                run_id=context.run_id,
            )

        next_stage_index = cached_index + 1
        remaining_stages = processing_stages[next_stage_index:]
        if any(
            isinstance(stage, WhisperStage | WhisperXAlignmentStage)
            for stage in remaining_stages
        ):
            self._load_audio(processing_source_path, context, progress)

        for stage_index, stage in enumerate(
            remaining_stages,
            start=next_stage_index,
        ):
            if (
                not normalized
                and self.audio_normalizer is not None
                and _stage_requires_normalized_audio(stage)
            ):
                processing_source_path = self._normalize_audio(
                    source_path=processing_source_path,
                    audio_digest=cache_digest,
                    cache_directory=self.cache.normalized_audio_directory(
                        cache_digest
                    ),
                    context=context,
                    progress=progress,
                )
                context = _rebind_context(
                    context,
                    source_path=processing_source_path,
                    working_directory=context.working_directory,
                    run_id=context.run_id,
                )
                normalized = True
            context = self._execute_stages((stage,), context, progress)
            self.cache.save_context(
                cache_digest,
                fingerprints[stage_index],
                context,
            )
        return context

    def _normalize_audio(
        self,
        *,
        source_path: Path,
        audio_digest: str | None,
        cache_directory: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> Path:
        assert self.audio_normalizer is not None
        stage_name = "audio-normalization"
        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.STARTED,
            context=context,
        )
        started_at = monotonic()
        try:
            digest = audio_digest or _audio_digest(source_path)
            normalized_path = self.audio_normalizer.normalize(
                source_path,
                cache_directory,
                digest,
            )
        except Exception as error:
            progress.emit(
                stage_name=stage_name,
                status=PipelineProgressStatus.FAILED,
                context=context,
                elapsed_seconds=monotonic() - started_at,
                message=str(error),
            )
            raise
        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.SUCCEEDED,
            context=context,
            elapsed_seconds=monotonic() - started_at,
            message=(
                "source-compatible"
                if normalized_path == source_path
                else "normalized-cache-ready"
            ),
        )
        return normalized_path

    def _extract_video_audio(
        self,
        *,
        source_path: Path,
        audio_digest: str | None,
        cache_directory: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> Path:
        if self.audio_normalizer is None:
            raise VideoAudioExtractionError(
                "Video input requires an FFmpeg audio extractor."
            )
        stage_name = "video-audio-extraction"
        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.STARTED,
            context=context,
        )
        started_at = monotonic()
        try:
            digest = audio_digest or _audio_digest(source_path)
            extracted_path = self.audio_normalizer.normalize(
                source_path,
                cache_directory,
                digest,
            )
        except Exception as error:
            progress.emit(
                stage_name=stage_name,
                status=PipelineProgressStatus.FAILED,
                context=context,
                elapsed_seconds=monotonic() - started_at,
                message=str(error),
            )
            raise VideoAudioExtractionError(str(error)) from error
        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.SUCCEEDED,
            context=context,
            elapsed_seconds=monotonic() - started_at,
            data=extracted_path,
            message="extracted-audio-cache-ready",
        )
        return extracted_path

    def _longest_cached_context(
        self,
        audio_digest: str,
        fingerprints: tuple[str, ...],
    ) -> tuple[int, PipelineContext | None]:
        assert self.cache is not None
        for index in range(len(fingerprints) - 1, -1, -1):
            context = self.cache.load_context(audio_digest, fingerprints[index])
            if context is not None:
                return index, context
        return -1, None

    def _execute_stages(
        self,
        stages: tuple[Stage, ...],
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> PipelineContext:
        workflow = Workflow(
            name="audio-to-subtitle-output",
            pipeline=create_pipeline("audio-to-subtitle-output", stages),
        )
        results = self.engine.execute(workflow, context, observer=progress)
        return results[-1].context

    def _observe_acoustic_shadow(
        self,
        *,
        source_path: Path,
        context: PipelineContext,
        execution_path: str,
        progress: "_PipelineRunProgress",
    ) -> None:
        """Run the read-only Shadow Observer after the official output is written.

        This is deliberately *not* a pipeline stage. The observer is invoked
        once per file after the writer stage has produced the official result,
        on every execution path (uncached, cached, cached video, full cache
        hit, partial stage-cache hit).

        Failure containment: any exception raised here is swallowed and
        reported through the progress stream only. The already-written
        subtitle output is never modified, and no stage fingerprint, cache
        entry, or review artifact is affected.
        """
        if not self.acoustic_shadow_mode:
            return

        try:
            observer = self.acoustic_shadow_observer or AcousticShadowObserver(
                report_directory=(
                    self.acoustic_shadow_report_directory
                    if self.acoustic_shadow_report_directory is not None
                    else context.working_directory / "acoustic-shadow"
                ),
                aligner=self.aligner,
                audio_normalizer=self.audio_normalizer,
                write_audio_previews=self.acoustic_shadow_audio_previews,
            )
            observer.ensure_model_loaded(
                f"execution-path:{execution_path}"
            )
            observer.observe(
                context=context,
                source_path=source_path,
                execution_path=execution_path,
            )
            # Keep one instance so a multi-file run decodes each file once.
            if self.acoustic_shadow_observer is None:
                object.__setattr__(self, "acoustic_shadow_observer", observer)
        except Exception as error:  # noqa: BLE001 - shadow must never break production
            progress.emit(
                stage_name="acoustic-shadow",
                status=PipelineProgressStatus.FAILED,
                context=context,
                message=f"shadow observer failed: {type(error).__name__}: {error}",
            )

    def _apply_acoustic_boundary_extension(
        self,
        *,
        source_path: Path,
        context: PipelineContext,
        execution_path: str,
        progress: "_PipelineRunProgress",
    ) -> PipelineContext:
        """Apply experimental acoustic boundary extension before writer.

        This is a non-stage pre-writer hook. It never modifies cache, stage
        fingerprints, or the pipeline context itself. On any failure, original
        subtitles are preserved and the exception is swallowed.

        Returns the original context if no adjustments were applied, or a new
        context with the adjusted document if any were.

        Only runs when ``experimental_acoustic_boundary_extension=True``.
        """
        if not self.experimental_acoustic_boundary_extension:
            return context

        try:
            from jp_learning_platform.infrastructure.acoustic_boundary_extension import (
                AcousticBoundaryExtensionHook,
            )
            from jp_learning_platform.infrastructure.acoustic_shadow_pcm import (
                PcmEvidenceReader,
            )
            from jp_learning_platform.infrastructure.acoustic_shadow_sources import (
                FrozenAcousticModules,
            )

            # Create or reuse observer instance (mirrors shadow mode pattern)
            observer = self.acoustic_shadow_observer
            if observer is None:
                from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
                    AcousticShadowObserver,
                )
                observer = AcousticShadowObserver(
                    report_directory=(
                        self.acoustic_shadow_report_directory
                        if self.acoustic_shadow_report_directory is not None
                        else context.working_directory / "acoustic-shadow"
                    ),
                    aligner=self.aligner,
                    audio_normalizer=self.audio_normalizer,
                    write_audio_previews=False,  # No previews for extension
                )
                # Keep one instance so a multi-file run decodes each file once
                object.__setattr__(self, "acoustic_shadow_observer", observer)

            # Create PCM reader fresh for each file (PcmEvidenceReader caches internally)
            pcm_reader = PcmEvidenceReader()

            # Load frozen modules
            frozen_modules = FrozenAcousticModules()

            # Determine audit report path
            audit_report_path = (
                self.acoustic_shadow_report_directory
                if self.acoustic_shadow_report_directory is not None
                else context.working_directory / "acoustic-shadow"
            ) / "boundary-extension-audit.json"

            # Run hook and capture the (potentially) new document
            hook = AcousticBoundaryExtensionHook(
                observer=observer,
                pcm_reader=pcm_reader,
                frozen_modules=frozen_modules,
                audit_report_path=audit_report_path,
            )
            new_document = hook.run(document=context.document, source_path=source_path)

            # Fix 6: if hook returned a different document, rebind the context
            # for the writer stage to use
            if new_document is not context.document:
                import dataclasses
                return dataclasses.replace(context, document=new_document)

        except Exception as error:  # noqa: BLE001 - extension must never break production
            progress.emit(
                stage_name="acoustic-boundary-extension",
                status=PipelineProgressStatus.FAILED,
                context=context,
                message=f"extension hook failed: {type(error).__name__}: {error}",
            )

        # No adjustments applied (or early return / failure): return original context
        return context

    def output_path_for(self, source_path: Path, output_directory: Path) -> Path:
        return Path(output_directory) / (
            f"{Path(source_path).stem}{self.output_extension}"
        )

    def _stages(self) -> tuple[Stage, ...]:
        stages: list[Stage] = [WhisperStage(self.transcriber)]

        if self.reviewed_corrections_json is not None:
            from jp_learning_platform.workflow.reviewed_transcript_stage import ReviewedTranscriptStage
            if self.aligner is None:
                raise ValueError("Reviewed transcript corrections require forced audio alignment.")
            stages.append(ReviewedTranscriptStage(self.reviewed_corrections_json))
        if self.aligner is not None:
            stages.append(WhisperXAlignmentStage(self.aligner))

        if self.repairer is not None:
            stages.append(QwenRepairStage(self.repairer))

        if self.homophone_resolver is not None:
            stages.append(HomophoneResolutionStage(self.homophone_resolver))

        if self.overlap_text_cleaner is not None:
            stages.append(OverlapTextCleanupStage(self.overlap_text_cleaner))

        if self.repeated_text_cleaner is not None:
            stages.append(RepeatedTextCleanupStage(self.repeated_text_cleaner))

        if self.transcript_anomaly_detector is not None:
            stages.append(
                TranscriptAnomalyAnalysisStage(self.transcript_anomaly_detector)
            )
            if hasattr(self.transcriber, "recognize_omission_candidates"):
                stages.append(
                    TranscriptOmissionShadowStage(
                        self.transcript_anomaly_detector,
                        self.transcriber,
                    )
                )

        if self.sentence_boundary_resolver is not None:
            stages.append(
                SentenceBoundaryResolutionStage(self.sentence_boundary_resolver)
            )
            stages.append(PunctuationAttributionStage(self.punctuation_restorer))
            if self.question_punctuation_candidate_detector is not None:
                stages.append(
                    QuestionPunctuationCandidateStage(
                        self.question_punctuation_candidate_detector
                    )
                )

        if self.alignment_tail_repairer is not None:
            from jp_learning_platform.workflow.alignment_tail_stage import AlignmentTailRepairStage
            stages.append(AlignmentTailRepairStage(self.alignment_tail_repairer))

        if self.word_normalizer is not None:
            if self.transcript_anomaly_detector is not None:
                stages.append(
                    TranscriptAnomalyIsolationStage(
                        self.transcript_anomaly_detector
                    )
                )
            stages.append(WordNormalizationStage(self.word_normalizer))

        stages.append(SubtitleBuilderStage(self.builder))

        if self.sentence_boundary_resolver is not None:
            stages.append(SubtitleDisplayNormalizationStage())

        if self.merger is not None:
            stages.append(SubtitleMergerStage(self.merger))

        if self.optimizer is not None:
            stages.append(ReadabilityOptimizerStage(self.optimizer))

        from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage

        reviewed_timing = (ReviewedSubtitleTimingStage(self.reviewed_subtitle_timing_json)
                           if self.reviewed_subtitle_timing_json is not None else None)
        if self.automatic_subtitle_onset:
            from jp_learning_platform.workflow.automatic_subtitle_onset_stage import AutomaticSubtitleOnsetStage

            stages.append(AutomaticSubtitleOnsetStage(reviewed_timing))
        if self.automatic_subtitle_tail:
            from jp_learning_platform.workflow.automatic_subtitle_tail_stage import AutomaticSubtitleTailStage

            stages.append(AutomaticSubtitleTailStage(reviewed_timing))
        if self.phonetic_subtitle_tail:
            from jp_learning_platform.workflow.phonetic_subtitle_tail_stage import PhoneticSubtitleTailStage

            stages.append(PhoneticSubtitleTailStage(reviewed_timing))
        if self.phonetic_shared_boundary:
            from jp_learning_platform.workflow.phonetic_subtitle_tail_stage import PhoneticSharedBoundaryStage

            stages.append(PhoneticSharedBoundaryStage(reviewed_timing))
        if reviewed_timing is not None:
            stages.append(reviewed_timing)

        if self.validator is not None:
            stages.append(SubtitleValidatorStage(self.validator))

        if self.guarded_edge_retry:
            from .guarded_edge import install_guard
            stages = install_guard(stages, self)
        stages.append(SubtitleWriterStage(self.writer))
        return tuple(stages)

    def _ensure_unique_outputs(self, output_paths: tuple[Path, ...]) -> None:
        seen: set[Path] = set()
        for output_path in output_paths:
            if output_path in seen:
                raise DuplicateSubtitleOutputError(output_path)
            seen.add(output_path)

    def _working_directory_for(
        self,
        source_path: Path,
        output_directory: Path,
    ) -> Path:
        if self.artifact_recorder is not None:
            return self.artifact_recorder.audio_directory(source_path)

        return output_directory / ".work" / source_path.stem

    def _load_audio(
        self,
        source_path: Path,
        context: PipelineContext,
        progress: _PipelineRunProgress,
    ) -> None:
        stage_name = "audio-loader"
        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.STARTED,
            context=context,
        )
        started_at = monotonic()
        try:
            loaded_audio = self.audio_loader.load(source_path)
        except Exception as error:
            progress.emit(
                stage_name=stage_name,
                status=PipelineProgressStatus.FAILED,
                context=context,
                elapsed_seconds=monotonic() - started_at,
                message=str(error),
            )
            raise

        progress.emit(
            stage_name=stage_name,
            status=PipelineProgressStatus.SUCCEEDED,
            context=context,
            elapsed_seconds=monotonic() - started_at,
            data=loaded_audio,
        )


__all__ = [
    "AudioNormalizer",
    "AudioLoader",
    "DEFAULT_SUBTITLE_OUTPUT_EXTENSION",
    "DuplicateSubtitleOutputError",
    "PipelineContextCache",
    "SubtitlePipelineRunner",
    "SubtitlePipelineRunnerError",
    "VideoAudioExtractionError",
]


def _cumulative_stage_fingerprints(
    namespace: str,
    stages: tuple[Stage, ...],
    *,
    audio_normalizer: AudioNormalizer | None,
    source_preprocessor: object | None = None,
) -> tuple[str, ...]:
    cumulative: list[str] = []
    if source_preprocessor is None:
        previous = sha256(namespace.encode("utf-8")).hexdigest()
    else:
        source_configuration = json.dumps(
            _stable_configuration(source_preprocessor),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        previous = sha256(
            f"{namespace}:{source_configuration}".encode("utf-8")
        ).hexdigest()
    for stage in stages:
        stage_configuration = _stable_configuration(stage)
        if isinstance(stage, WordNormalizationStage):
            dependencies = getattr(stage.normalizer, "cache_fingerprint_dependencies", None)
            if callable(dependencies):
                stage_configuration = {
                    "stage": stage_configuration,
                    "dependencies": dependencies(),
                }
        if _stage_requires_normalized_audio(stage):
            stage_configuration = {
                "stage": stage_configuration,
                "audio_normalizer": _stable_configuration(audio_normalizer),
            }
        payload = json.dumps(
            stage_configuration,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        previous = sha256(f"{previous}:{payload}".encode("utf-8")).hexdigest()
        cumulative.append(previous)
    return tuple(cumulative)


def _stage_requires_normalized_audio(stage: Stage) -> bool:
    consumer = getattr(stage, "aligner", None)
    if consumer is None:
        consumer = getattr(stage, "transcriber", None)
    return bool(getattr(consumer, "requires_normalized_audio", False))


def _audio_digest(source_path: Path) -> str:
    digest = sha256()
    with Path(source_path).open("rb") as source:
        while chunk := source.read(DEFAULT_AUDIO_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_configuration(value: object) -> object:
    """Serialize the state that takes part in a stage cache fingerprint.

    Dataclass field contract: private names (``_`` prefix) and container
    values stay excluded, and every other public field participates by
    default. A field opts out only by declaring
    ``field(metadata={"cache_fingerprint": False})``; field names are never
    interpreted, so business names such as ``max_tokens`` or
    ``secret_detection_threshold`` keep their configuration in the
    fingerprint.
    """
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_stable_configuration(item) for item in value]
    if isinstance(value, list | dict | set):
        return {"type": type(value).__name__}
    if is_dataclass(value):
        configuration: dict[str, object] = {
            "type": f"{type(value).__module__}.{type(value).__qualname__}",
            "implementation": _implementation_digest(type(value)),
        }
        for item in fields(value):
            if item.name.startswith("_"):
                continue

            if item.metadata.get("cache_fingerprint") is False:
                continue

            field_value = getattr(value, item.name)

            if isinstance(field_value, list | dict | set):
                continue

            configuration[item.name] = _stable_configuration(field_value)
        _add_environment_identity(configuration, value)
        return configuration
    configuration = {
        "type": f"{type(value).__module__}.{type(value).__qualname__}",
        "implementation": _implementation_digest(type(value)),
    }
    _add_environment_identity(configuration, value)
    return configuration


def _add_environment_identity(
    configuration: dict[str, object],
    value: object,
) -> None:
    """Record external analysis versions (for example the Sudachi dictionary).

    Components whose output depends on installed analysis packages expose
    ``cache_fingerprint_identity``; hashing class source alone cannot see a
    package or dictionary upgrade.
    """
    identity = getattr(value, "cache_fingerprint_identity", None)
    if callable(identity):
        configuration["environment"] = identity()


def _implementation_digest(value_type: type[object]) -> str | None:
    try:
        source = inspect.getsource(value_type)
    except (OSError, TypeError):
        return None
    return sha256(source.encode("utf-8")).hexdigest()


def _rebind_context(
    context: PipelineContext,
    *,
    source_path: Path,
    working_directory: Path,
    run_id: str,
) -> PipelineContext:
    return PipelineContext(
        run_id=run_id,
        working_directory=working_directory,
        document=Document(
            source_path=source_path,
            segments=context.document.segments,
            subtitles=context.document.subtitles,
        ),
    )
