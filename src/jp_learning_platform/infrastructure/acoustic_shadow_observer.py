"""Read-only Acoustic Local Realignment Shadow Observer (Round 29C).

The observer is **not** a pipeline stage. It has no name, never appears in
``SubtitlePipelineRunner._stages()``, and therefore contributes nothing to
``_cumulative_stage_fingerprints()`` or ``_stable_configuration()``. The runner
calls it after the writer stage has produced the official output, on every
execution path, exactly once per input file.

Guarantees:

* it never mutates ``PipelineContext``, ``Document``, or ``Subtitle``;
* no exception escapes ``observe()`` -- failures are reported, not raised;
* it never re-decodes audio per candidate (one decode per file, cached);
* it never initializes a model per candidate;
* ``automatic_action`` is always ``ABSTAIN``.

Status semantics, which the report states itself:

* ``RISK`` is not a confirmed truncation;
* ``UNKNOWN`` is not safe;
* rank 1 is not complete.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter
from typing import Any, Sequence

from jp_learning_platform.domain.models import (
    Document,
    PipelineContext,
    Sentence,
    Subtitle,
)
from jp_learning_platform.infrastructure.acoustic_shadow_features import (
    _ms_to_samples,
    AcousticShadowFeatureError,
    ProbeEvidence,
    candidate_describe,
    measure_probe,
    peak_rms,
    probe_offsets,
    region_describe,
)
from jp_learning_platform.infrastructure.acoustic_shadow_pcm import (
    AcousticShadowPcmError,
    PcmEvidenceReader,
    PcmWindow,
    SHADOW_PCM_CHANNELS,
    SHADOW_PCM_SAMPLE_RATE,
    SHADOW_PCM_SAMPLE_WIDTH_BYTES,
)
from jp_learning_platform.infrastructure.acoustic_shadow_review_policy import (
    review_policy_summary,
)
from jp_learning_platform.infrastructure.acoustic_shadow_sources import (
    AcousticShadowSourceError,
    FrozenAcousticModules,
)

# Report contract. Every final subtitle receives exactly one status.
STATUS_SKIPPED = "SKIPPED"
STATUS_ANALYZED = "ANALYZED"
STATUS_BLOCKED = "BLOCKED"
STATUS_ERROR = "ERROR"

VALID_STATUSES = frozenset({STATUS_SKIPPED, STATUS_ANALYZED, STATUS_BLOCKED, STATUS_ERROR})

# The observer never authorizes anything.
AUTOMATIC_ACTION = "ABSTAIN"

ANCHOR_SOURCE_UNAVAILABLE = "UNAVAILABLE"

RISK_NONE = "NONE"
RISK_EDGE = "WINDOW_EDGE"
RISK_ANCHOR_COVERAGE = "ANCHOR_COVERAGE"
RISK_ADJACENT_REGION = "ADJACENT_REGION"
RISK_UNKNOWN = "UNKNOWN"

BLOCKER_CTC_ANCHOR_UNAVAILABLE = (
    "CTC token evidence is not available in the production pipeline. "
    "whisperx_aligner.align() does not request return_char_alignments=True and "
    "keeps only word-level start/end; no char_start/char_end, emission, trellis, "
    "backtrack or blank_id value exists anywhere under src/jp_learning_platform/. "
    "Frozen candidate generation requires non-empty integer anchor samples, so "
    "candidates are not invented here."
)

INTERPRETATION_RULES = (
    "RISK is a flag for review, not a confirmed truncation.",
    "UNKNOWN means evidence is missing; it does not mean the boundary is safe.",
    "Rank 1 is a review ordering, not a proof of completeness.",
    "automatic_action is always ABSTAIN in shadow mode.",
)

# Local window expansion, in milliseconds, applied to the subtitle range. This
# is a measurement search radius, not a decision threshold.
LOCAL_WINDOW_EXPAND_MS = 500.0

MAX_WINDOW_DURATION_MS = 3_000.0

REPORT_SCHEMA_VERSION = "acoustic-shadow-mode-v1"

SHADOW_REPORT_FILE_NAME = "acoustic-shadow-report.json"


class AcousticShadowObserverError(RuntimeError):
    """Raised only for programming errors; runtime failures are reported."""


@dataclass(frozen=True, slots=True)
class AcousticShadowObservation:
    """One run's shadow report, plus where it was written."""

    report_path: Path | None
    report: dict[str, Any]
    decode_count: int
    model_load_count: int
    error_count: int
    blocked_count: int

    @property
    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(self.report.get("subtitles", ()))


@dataclass(slots=True)
class _ModelLoadRecord:
    reason: str | None = None
    count: int = 0

    def describe(self) -> dict[str, object]:
        return {"reason": self.reason, "load_count": self.count}


@dataclass(slots=True)
class AcousticShadowObserver:
    """Observe final subtitles without touching production output.

    ``aligner`` is optional. When it is present and already holds a loaded
    alignment model, the observer reuses that instance and loads nothing. When
    it is absent (for example on a cache hit), the observer records that fact
    and may load at most once per run.
    """

    report_directory: Path
    source_module_loader: FrozenAcousticModules = field(
        default_factory=FrozenAcousticModules
    )
    pcm_reader: PcmEvidenceReader = field(default_factory=PcmEvidenceReader)
    aligner: Any | None = None
    audio_normalizer: Any | None = None
    write_audio_previews: bool = True
    preview_directory: Path | None = None
    preview_sample_rate: int = 16_000

    # Declared because ``slots=True`` forbids attributes that were not declared.
    # Both are per-run observer state, never part of the construction contract.
    _model_load: _ModelLoadRecord = field(default_factory=_ModelLoadRecord, init=False)
    _bound_document_path: Path | None = field(default=None, init=False, repr=False)
    _ctc_state: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _pcm_resolutions: dict[Path, tuple[Path | None, tuple[str, str] | None]] = field(
        default_factory=dict, init=False, repr=False,
    )
    _pcm_input: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._model_load = _ModelLoadRecord()
        self._bound_document_path = None
        self._ctc_state = {}
        if self.preview_directory is None:
            self.preview_directory = self.report_directory / "audio-previews"

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def observe(
        self,
        *,
        context: PipelineContext,
        source_path: Path,
        execution_path: str,
    ) -> AcousticShadowObservation:
        """Produce the shadow report for one completed run.

        Never raises. Any internal failure becomes an ``ERROR`` record and the
        official output stays untouched.
        """
        started = perf_counter()
        report_errors: list[dict[str, str]] = []

        self._bound_document_path = Path(context.document.source_path)
        self._pcm_resolutions.clear()
        self._pcm_input = {}

        try:
            provenance = self._provenance()
        except AcousticShadowSourceError as error:
            provenance = {}
            report_errors.append(
                {"stage": "frozen_source_load", "error_type": type(error).__name__,
                 "message": str(error)}
            )

        try:
            subtitles = tuple(context.document.subtitles)
            sentences = _flatten_sentences(context.document)
        except Exception as error:  # pragma: no cover - defensive
            report_errors.append(
                {"stage": "context_read", "error_type": type(error).__name__,
                 "message": str(error)}
            )
            subtitles, sentences = (), []

        records: list[dict[str, Any]] = []
        for subtitle in subtitles:
            try:
                records.append(
                    self._observe_subtitle(
                        subtitle=subtitle,
                        sentences=sentences,
                        source_path=source_path,
                    )
                )
            except Exception as error:
                records.append(
                    _error_record(
                        subtitle,
                        stage="observe_subtitle",
                        error=error,
                    )
                )

        # Add a separate human-review queue after the frozen ranker and all
        # raw evidence have been recorded. Never alter ranking or subtitles.
        policy_summary = review_policy_summary(records)

        blocked_count = sum(1 for r in records if r["status"] == STATUS_BLOCKED)
        error_count = sum(1 for r in records if r["status"] == STATUS_ERROR)

        any_ctc_anchors = any(
            r.get("anchor_source") == "CTC_VITERBI" for r in records
        )

        report = {
            "schema_version": REPORT_SCHEMA_VERSION,
            "mode": "read-only-shadow",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "run_id": _safe(context.run_id),
            "execution_path": execution_path,
            "official_output_path": _safe(source_path),
            "frozen_sources": provenance,
            "coordinate_contract": {
                "unit": "integer sample index",
                "frame": "the audio file named in pcm_file, as resolved during the run",
                "note": (
                    "Raw video time, normalized audio time, and local window time "
                    "are never mixed. Times are converted to samples exactly once."
                ),
            },
            "anchor_source": "CTC_VITERBI" if any_ctc_anchors else ANCHOR_SOURCE_UNAVAILABLE,
            "ctc_blocker": BLOCKER_CTC_ANCHOR_UNAVAILABLE if not any_ctc_anchors else None,
            "interpretation_rules": list(INTERPRETATION_RULES),
            "model_load": self._model_load.describe(),
            "decode_count": self.pcm_reader.decode_count,
            "pcm_input": dict(self._pcm_input),
            "report_errors": report_errors,
            "subtitles": records,
            "review_policy": policy_summary,
            "elapsed_seconds": perf_counter() - started,
        }

        report_path = self._write_report(report)
        if report_path is not None:
            report["report_path"] = str(report_path)

        return AcousticShadowObservation(
            report_path=report_path,
            report=report,
            decode_count=self.pcm_reader.decode_count,
            model_load_count=self._model_load.count,
            error_count=error_count,
            blocked_count=blocked_count,
        )

    # ------------------------------------------------------------------
    # Per-subtitle analysis
    # ------------------------------------------------------------------

    def _observe_subtitle(
        self,
        *,
        subtitle: Subtitle,
        sentences: tuple[Sentence, ...],
        source_path: Path,
    ) -> dict[str, Any]:
        identity = _subtitle_identity(subtitle)

        if not subtitle.has_source_range:
            return _record(
                subtitle=subtitle,
                status=STATUS_SKIPPED,
                trigger_reason="SUBTITLE_HAS_NO_SOURCE_CHAR_RANGE",
                detail={
                    "reason": (
                        "Legacy cues built without source tracking carry no "
                        "start_char/end_char, so no source sentence can be named."
                    )
                },
            )

        sentence_index = subtitle.source_sentence_index
        if sentence_index is None or not 0 <= sentence_index < len(sentences):
            return _record(
                subtitle=subtitle,
                status=STATUS_BLOCKED,
                trigger_reason="SOURCE_SENTENCE_NOT_FOUND",
                detail={
                    "source_sentence_index": sentence_index,
                    "available_sentences": len(sentences),
                },
            )

        sentence = sentences[sentence_index]
        
        start_char, end_char = subtitle.start_char, subtitle.end_char
        if (start_char is None or end_char is None
                or not 0 <= start_char < end_char <= len(sentence.text)):
            return _record(
                subtitle=subtitle, status=STATUS_BLOCKED,
                trigger_reason="INVALID_SOURCE_CHAR_RANGE",
            )
        target_text = sentence.text[start_char:end_char]

        window, pcm_evidence, pcm_blocked = self._resolve_pcm_window(
            subtitle=subtitle,
            sentence=sentence,
            source_path=source_path,
        )
        if pcm_blocked is not None:
            return _record(
                subtitle=subtitle,
                status=STATUS_BLOCKED,
                trigger_reason=pcm_blocked[0],
                detail={
                    "message": pcm_blocked[1],
                    "pcm_file": (
                        pcm_evidence.describe() if pcm_evidence is not None else None
                    ),
                    "subtitle_time_range": _time_range_dict(subtitle.time_range),
                },
            )

        assert window is not None and pcm_evidence is not None
        sample_rate = pcm_evidence.sample_rate

        acoustic_core = self._frozen().acoustic_core()
        candidate_result = self._generate_candidates(
            acoustic_core=acoustic_core,
            window=window,
            sample_rate=sample_rate,
            text=target_text,  # Issue 4: Use subtitle's char range, not full sentence
        )

        ranking = self._rank(
            window=window,
            sample_rate=sample_rate,
            candidate_result=candidate_result,
            text=target_text,  # Issue 4: Use subtitle's char range, not full sentence
        )

        preview_paths = self._write_previews(
            subtitle=subtitle,
            window=window,
            sample_rate=sample_rate,
            candidate_result=candidate_result,
        )

        # Compute WAV hashes for written preview files and add to candidate records
        if preview_paths:
            self._add_wav_hashes(candidate_result, preview_paths, window)

        risk_status = _risk_status(candidate_result, ranking)

        return _record(
            subtitle=subtitle,
            status=STATUS_ANALYZED,
            trigger_reason="FINAL_SUBTITLE_WRITTEN",
            detail={
                "source_sentence": {
                    "index": sentence_index,
                    "text": _safe(sentence.text),
                    "time_range": _time_range_dict(sentence.time_range),
                    "char_range": [subtitle.start_char, subtitle.end_char],
                    "target_text": target_text,
                    "word_count": len(sentence.words),
                },
                "subtitle_time_range": _time_range_dict(subtitle.time_range),
                "window": {
                    "start_sample": window.global_start_sample,
                    "end_sample_exclusive": window.global_end_sample_exclusive,
                    "duration_samples": window.duration_samples,
                },
                "pcm_file": pcm_evidence.describe(),
                "window_sha256": self.pcm_reader.window_sha256(window),
                "regions": {
                    str(threshold): region_describe(regions)
                    for threshold, regions in candidate_result["regions_by_threshold"].items()
                },
                "candidates": candidate_result["candidates"],
                "candidate_count": len(candidate_result["candidates"]),
                "generation_basis": candidate_result["generation_basis"],
                "features": candidate_result["features"],
                "ranking": ranking,
                "risk_status": risk_status,
                "audio_previews": preview_paths,
                "caveat": (
                    "Acoustic-only evidence. "
                    + (
                        "CTC anchors were extracted and used for candidate generation. "
                        if candidate_result["generation_basis"]["anchor_source"] != ANCHOR_SOURCE_UNAVAILABLE
                        else "No CTC anchor was available, so no "
                        "candidate is asserted to contain a complete pronunciation."
                    )
                ),
            },
        )

    # ------------------------------------------------------------------
    # Evidence resolution
    # ------------------------------------------------------------------

    def _resolve_pcm_window(
        self,
        *,
        subtitle: Subtitle,
        sentence: Sentence,
        source_path: Path,
    ) -> tuple[PcmWindow | None, Any, tuple[str, str] | None]:
        """Return ``(window, evidence, blocker)``.

        Exactly one of the last two is populated. A missing or unusable audio
        file is a BLOCKED result with a reason, never an invented window.
        """
        resolved, blocker = self._resolve_pcm_source(source_path)
        if blocker is not None:
            return None, None, blocker
        assert resolved is not None
        evidence = self.pcm_reader.evidence_for(resolved)
        if evidence is None:
            return None, None, (
                "AUDIO_DECODE_BLOCKED", "Validated PCM evidence is unavailable.",
            )

        sample_rate = evidence.sample_rate
        total = evidence.total_samples

        start_seconds = min(subtitle.time_range.start_seconds, sentence.time_range.start_seconds)
        end_seconds = max(subtitle.time_range.end_seconds, sentence.time_range.end_seconds)

        start_sample = int(start_seconds * sample_rate)
        end_sample = int(end_seconds * sample_rate)

        # The frozen builder computes the window from times; hand it the times
        # and the total duration so the rounding rule stays with the frozen code.
        builder = self._frozen().acoustic_core().LocalWindowBuilder(
            sample_rate=sample_rate,
            expand_ms=LOCAL_WINDOW_EXPAND_MS,
            max_window_duration_ms=MAX_WINDOW_DURATION_MS,
        )
        try:
            local_window = builder.build_window(
                target_start_time=start_seconds,
                target_end_time=end_seconds,
                repeat_start_time=start_seconds,
                repeat_end_time=end_seconds,
                total_audio_duration=evidence.duration_seconds,
            )
        except (ValueError, OverflowError) as error:
            return None, None, (
                "LOCAL_WINDOW_BLOCKED",
                f"Frozen window builder refused the range: {error}",
            )

        start = int(local_window.start_sample)
        end = int(local_window.end_sample_exclusive)
        if end <= start:
            return None, None, ("LOCAL_WINDOW_BLOCKED", "Frozen builder returned an empty window.")

        clipped = self.pcm_reader.window(
            resolved,
            start_sample=max(0, start),
            end_sample_exclusive=min(end, total),
        )
        if clipped is None:
            return None, None, (
                "LOCAL_WINDOW_BLOCKED",
                "The local window does not overlap any decoded sample.",
            )
        return clipped, evidence, None

    def _resolve_pcm_source(
        self, source_path: Path,
    ) -> tuple[Path | None, tuple[str, str] | None]:
        """Resolve once per observation, including failure.

        The result is reused across all subtitles; a failed normalization
        must never launch FFmpeg again for the next subtitle.
        """
        key = Path(source_path)
        if key not in self._pcm_resolutions:
            self._pcm_resolutions[key] = self._prepare_pcm_source(key)
        return self._pcm_resolutions[key]

    def _prepare_pcm_source(
        self, source_path: Path,
    ) -> tuple[Path | None, tuple[str, str] | None]:
        resolved = self._resolve_audio_path(source_path)
        self._pcm_input = {
            "requested_source_path": str(source_path),
            "bound_source_path": str(resolved) if resolved is not None else None,
            "normalization_attempt_count": 0,
        }
        if resolved is None:
            self._pcm_input["status"] = "BLOCKED"
            return None, (
                "AUDIO_FILE_UNAVAILABLE",
                "The audio path bound during the run could not be resolved.",
            )

        # Round 29G is scoped to the observed MP3 input blocker. Existing WAV
        # inputs stay on their original path. Video extraction/time mapping
        # and other media formats are deliberately not changed.
        normalized_mp3 = resolved.suffix.lower() == ".mp3"
        try:
            if normalized_mp3:
                from jp_learning_platform.infrastructure.pipeline_cache import (
                    FFmpegAudioNormalizer,
                )

                normalizer = (
                    self.audio_normalizer
                    if self.audio_normalizer is not None
                    else FFmpegAudioNormalizer()
                )
                digest = hashlib.sha256()
                with resolved.open("rb") as handle:
                    while chunk := handle.read(1 << 20):
                        digest.update(chunk)
                audio_digest = digest.hexdigest()

                # Only shadow-owned artifacts. A fresh directory prevents a
                # previous nonempty but stale WAV from being returned by the
                # normalizer's cache shortcut. Retain the exact WAV for audit.
                parent = self.report_directory / "normalized-audio"
                parent.mkdir(parents=True, exist_ok=True)
                directory = Path(mkdtemp(prefix=f"{audio_digest[:12]}-", dir=parent))
                self._pcm_input.update({
                    "mode": "MP3_NORMALIZATION",
                    "source_sha256": audio_digest,
                    "normalization_attempt_count": 1,
                    "normalizer": type(normalizer).__name__,
                })
                original = resolved
                resolved = Path(normalizer.normalize(original, directory, audio_digest))
                # Only accept an artifact in the newly allocated shadow
                # directory, never a substituted unrelated audio file.
                if resolved.resolve().parent != directory.resolve():
                    raise AcousticShadowPcmError(
                        "Normalizer did not return the shadow-owned PCM artifact."
                    )
            else:
                self._pcm_input["mode"] = "DIRECT"

            full = self.pcm_reader.read(resolved)
            evidence = self.pcm_reader.evidence_for(resolved)
            if full is None or evidence is None:
                raise AcousticShadowPcmError("Audio is not readable as 16-bit PCM WAV.")
            if normalized_mp3 and (
                evidence.sample_rate != SHADOW_PCM_SAMPLE_RATE
                or evidence.channels != SHADOW_PCM_CHANNELS
                or evidence.sample_width_bytes != SHADOW_PCM_SAMPLE_WIDTH_BYTES
                or evidence.total_samples <= 0
            ):
                raise AcousticShadowPcmError("Normalized MP3 is not 16 kHz mono PCM16.")

            self._pcm_input.update({
                "status": "OK",
                "pcm_file": evidence.describe(),
            })
            return resolved, None
        except Exception as error:
            reason = (
                "AUDIO_NORMALIZATION_BLOCKED" if normalized_mp3
                else "AUDIO_DECODE_BLOCKED"
            )
            message = f"{type(error).__name__}: {error}"
            self._pcm_input.update({"status": "BLOCKED", "error": message})
            return None, (reason, message)

    def _resolve_audio_path(self, source_path: Path) -> Path | None:
        """Return the audio file the observer will actually read, if any.

        ``PipelineContext`` does not carry the audio path (see
        ``domain/models.py:411-421``), so the observer uses the bound
        ``document.source_path`` -- the file the production stages last wrote
        into the context -- and never guesses a normalized path.
        """
        for candidate in (Path(source_path), self._bound_document_path):
            if isinstance(candidate, Path) and candidate.is_file():
                return candidate
        return None

    def _generate_candidates(
        self,
        *,
        acoustic_core: Any,
        window: PcmWindow,
        sample_rate: int,
        text: str,
    ) -> dict[str, Any]:
        """Run the frozen detector and generator over one local window.
        
        Extracts CTC anchors from the local PCM window using the aligner model,
        then invokes the frozen candidate generator with those anchors.
        """
        detector = acoustic_core.AcousticRegionDetector(sample_rate=sample_rate)
        pcm = window.samples

        regions_by_threshold: dict[float, list[Any]] = {}
        candidates: list[dict[str, Any]] = []
        generation_basis: dict[str, Any] = {
            "detector": {
                "window_ms": 20.0,
                "step_ms": 10.0,
                "thresholds": [0.01, 0.03, 0.05],
                "note": "Frozen Round 26B defaults; measurement scales, not decision thresholds.",
            },
            "generator": "NOT_INVOKED",
            "generator_reason": None,
            "anchor_samples": [],
            "anchor_source": ANCHOR_SOURCE_UNAVAILABLE,
        }

        try:
            regions_by_threshold = detector.detect_all_regions(pcm)
            flat = [r for regions in regions_by_threshold.values() for r in regions]
            generation_basis["region_count"] = len(flat)
        except (ValueError, AcousticShadowFeatureError) as error:
            generation_basis["region_error"] = f"{type(error).__name__}: {error}"

        # Extract CTC anchors from the local PCM window
        anchor_evidence, anchor_error = self._extract_ctc_anchors(window=window, text=text)
        
        if anchor_error is not None:
            generation_basis["generator_reason"] = anchor_error
        elif not anchor_evidence:
            generation_basis["generator_reason"] = "No anchor samples extracted"
        else:
            # We have anchors, invoke the frozen candidate generator
            generation_basis["generator"] = "AcousticSpanCandidateGenerator"
            generation_basis["anchor_source"] = "CTC_VITERBI"
            generation_basis["anchor_samples"] = anchor_evidence
            
            # Extract integer sample values for the frozen generator
            anchor_sample_ints = [int(a["global_sample"]) for a in anchor_evidence]
            
            try:
                # Prepare regions for the generator (using all detected regions)
                all_regions = []
                for threshold_regions in regions_by_threshold.values():
                    all_regions.extend(threshold_regions)
                
                # Call frozen candidate generator
                generator = acoustic_core.AcousticSpanCandidateGenerator()
                candidate_spans = generator.generate_candidates(
                    local_pcm=pcm,
                    global_start_sample=window.global_start_sample,
                    regions=all_regions,
                    anchor_samples=anchor_sample_ints,
                )
                
                # Convert CandidateSpan objects to dictionaries for the report
                for span in candidate_spans:
                    candidates.append({
                        "start_sample": span.start_sample,
                        "end_sample_exclusive": span.end_sample_exclusive,
                        "generation_method": span.generation_method,
                        "source_threshold": span.source_threshold,
                        "included_regions": span.included_regions,
                        "base_region_indices": span.base_region_indices,
                        "extends_before": span.extends_before,
                        "extends_after": span.extends_after,
                        "touches_window_edge": span.touches_window_edge,
                        "anchor_coverage_risk": span.anchor_coverage_risk,
                        "adjacent_region_risk": span.adjacent_region_risk,
                        "source_mapping": span.source_mapping,
                    })
                
                generation_basis["candidate_count"] = len(candidates)
                
            except ValueError as error:
                generation_basis["generator_error"] = f"{type(error).__name__}: {error}"

        window_reference_rms: float | None = None
        if len(pcm):
            try:
                window_reference_rms = peak_rms(pcm)
            except AcousticShadowFeatureError:
                window_reference_rms = None

        return {
            "regions_by_threshold": {k: v for k, v in regions_by_threshold.items()},
            "candidates": candidates,
            "generation_basis": generation_basis,
            "features": [],
            "window_reference_rms": window_reference_rms,
        }

    def _rank(
        self,
        *,
        window: PcmWindow,
        sample_rate: int,
        candidate_result: dict[str, Any],
        text: str | None = None,
    ) -> dict[str, Any]:
        """Run CTC Competition and V2-A ranker on candidates with real model outputs.

        Implements Round 29E deterministic engineering fixes:
        - Real model inference via verified input pattern (copy, batch, float logits)
        - Frozen CTC competition module loaded via FrozenAcousticModules
        - Real text relations via greedy collapse and Round 28 logic
        - Real WAV byte hashes (not PCM hash)
        - Full bounds check: 0 <= local_start < local_end <= len(window.samples)
        - Tight-reference features: head/tail 80ms RMS, missing stays missing
        - Complete candidate detail under 'candidates' key for evidence validation
        """
        if not candidate_result["candidates"]:
            return {
                "ranking_status": "NO_CANDIDATES",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "reason": (
                    "No acoustic candidate was generated because no real CTC "
                    "anchor exists in production. No ranking was performed."
                ),
            }

        # Load frozen CTC competition module via source_module_loader
        try:
            competition = self.source_module_loader.ctc_candidate_competition()
        except Exception as error:
            return {
                "ranking_status": "MISSING_FROZEN_MODULE",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "reason": f"Failed to load frozen CTC competition module: {error}",
            }

        ranker_module = self._shadow_ranker_module()
        
        # Initialize CTC state for model inference
        self._ensure_ctc_state()
        if not self._ctc_state:
            return {
                "ranking_status": "MISSING_CTC_STATE",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "reason": "CTC model state is not available in the aligner.",
            }

        model = self._ctc_state["model"]
        blank_id = self._ctc_state["blank_id"]
        dictionary = self._ctc_state["dictionary"]

        # Convolution geometry comes from the model config via the frozen
        # geometry() function, never hardcoded. The frozen competition contract
        # requires the exact width/hop the model was verified with.
        try:
            cfg = model.config
            width, hop = competition.geometry(
                [int(k) for k in cfg.conv_kernel],
                [int(s) for s in cfg.conv_stride],
            )
            vocab = int(cfg.vocab_size)
        except Exception as error:
            return {
                "ranking_status": "MISSING_MODEL_GEOMETRY",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "reason": f"Could not derive convolution geometry: {type(error).__name__}: {error}",
            }

        # Both the anchor and competition paths use the same dictionary mapping.
        target_tokens, target_unmapped = self._map_target_tokens(
            text=text or "", dictionary=dictionary, blank_id=blank_id,
        )
        if target_unmapped or not target_tokens:
            return {
                "ranking_status": "MISSING_TARGET_EVIDENCE",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "target_unmapped": target_unmapped,
                "reason": "Target is empty or contains unmappable characters.",
            }

        rows: list[dict[str, Any]] = []
        features: list[dict[str, Any]] = []
        candidates_detail: list[dict[str, Any]] = []
        emission_shape: list[int] | None = None

        # Build target_clean for text relation (frozen Round 28D uses complete
        # target strings, not individual tokens)
        target_clean = "".join(target_tokens).strip("|")

        import torch

        # Verified model-input pattern (from _extract_ctc_anchors): writable PCM
        # copy, batch dim, float logits, 2-D [T, V] emission after batch squeeze.
        def infer_fn(pcm_segment):
            tensor = torch.from_numpy(pcm_segment.copy()).float().unsqueeze(0)  # [1, T]
            with torch.no_grad():
                logits = model(tensor).logits  # [1, T, V]
                log_probs = torch.log_softmax(logits.float(), dim=-1)  # [1, T, V]
                return log_probs[0].contiguous()  # [T, V]

        # Run the frozen competition scoring ONCE for the whole group. score_sample
        # computes the full-window emission (for emission_shape and full logp) and
        # a per-candidate crop emission, returning blank/target/double-target
        # competition scores plus restricted-path diagnostics. Tokens are the raw
        # characters; offset is the window's global start so candidates (given in
        # global coords) are sliced correctly inside the window.
        window_start = int(window.global_start_sample)
        window_length = len(window.samples)

        candidates_for_scoring = [
            {
                "candidate_id": f"candidate_{i:03d}",
                "start_sample": int(c["start_sample"]),
                "end_sample_exclusive": int(c["end_sample_exclusive"]),
                "wav_sha256": "",  # filled below with the real WAV byte hash
            }
            for i, c in enumerate(candidate_result["candidates"])
        ]

        score_result: dict[str, Any] | None = None
        try:
            score_result = competition.score_sample(
                window.samples,
                window_start,
                candidates_for_scoring,
                target_tokens,
                dictionary,
                blank_id,
                vocab,
                width,
                hop,
                infer_fn,
            )
            full_emission_shape = score_result.get("full_frames")
            emission_shape = [full_emission_shape, vocab] if full_emission_shape else None
        except Exception as error:
            return {
                "ranking_status": "COMPTETITION_SCORING_FAILED",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": None,
                "candidates": [],
                "reason": f"Frozen CTC competition scoring failed: {type(error).__name__}: {error}",
            }

        # Map candidate_id -> competition row for fast lookup.
        scored_rows = {r["candidate_id"]: r for r in score_result.get("candidates", [])}

        # Frozen Round 28 greedy collapse: merge adjacent identical tokens, then
        # drop blanks. Reused verbatim from round28d_joint_diagnostics.collapse.
        def collapse(path: list[int], blank: int) -> list[int]:
            out: list[int] = []
            last: int | None = None
            for i in path:
                if i != last and i != blank:
                    out.append(i)
                last = i
            return out

        # Map integer id -> dictionary key (character) for token surfacing.
        inv_dictionary = {int(v): k for k, v in dictionary.items()}

        # Tight-reference union of all valid candidate ranges, +/- 80ms, used as
        # the shared scale reference for boundary probes (frozen Round 28D rule).
        valid_spans = [
            (int(c["start_sample"]), int(c["end_sample_exclusive"]))
            for c in candidate_result["candidates"]
            if window_start <= int(c["start_sample"]) < int(c["end_sample_exclusive"])
            <= int(window.global_end_sample_exclusive)
        ]

        # Compute tight-reference range: union of all valid spans +/- 80ms
        # Frozen Round 28D: lo = min_start - 1280, hi = max_end + 1280
        if valid_spans:
            tight_ref_start = min(s for s, e in valid_spans)
            tight_ref_end = max(e for s, e in valid_spans)
            # Extend by 80ms on both sides (in global coordinates)
            extension_samples = _ms_to_samples(sample_rate, 80)
            tight_ref_lo = max(window_start, tight_ref_start - extension_samples)
            tight_ref_hi = min(window.global_end_sample_exclusive, tight_ref_end + extension_samples)
            # Convert to local coordinates for slicing
            tight_ref_local_start = max(0, tight_ref_lo - window_start)
            tight_ref_local_end = min(window_length, tight_ref_hi - window_start)
            # Compute tight-reference RMS from that range
            tight_ref_rms = peak_rms(window.samples[tight_ref_local_start:tight_ref_local_end])
        else:
            # Fallback: use full window
            tight_ref_local_start = 0
            tight_ref_local_end = window_length
            tight_ref_rms = peak_rms(window.samples)

        for candidate_index, candidate in enumerate(candidate_result["candidates"]):
            candidate_id = f"candidate_{candidate_index:03d}"
            candidate_start = int(candidate["start_sample"])
            candidate_end = int(candidate["end_sample_exclusive"])

            # Convert to local coordinates with full bounds check. Out-of-range or
            # empty candidates never reach the ranker.
            local_start = candidate_start - window_start
            local_end = candidate_end - window_start

            if not (0 <= local_start < local_end <= window_length):
                features.append({
                    "candidate_id": candidate_id,
                    "error": (
                        f"Candidate outside window bounds: [{local_start}, {local_end}) "
                        f"not in [0, {window_length})"
                    ),
                })
                continue

            candidate_pcm = window.samples[local_start:local_end]
            duration_ms = int((candidate_end - candidate_start) * 1000 / sample_rate)

            # Real PCM hash from the float32 slice.
            pcm_sha256 = hashlib.sha256(candidate_pcm.astype("<f4").tobytes()).hexdigest()

            # Real WAV byte hash: write a genuine PCM16 WAV and hash its bytes.
            # This is a distinct value from the PCM hash and is never conflated.
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = Path(tmp.name)

            wav_result = _write_pcm16_wav(tmp_path, candidate_pcm, sample_rate=sample_rate)
            if wav_result is None:
                tmp_path.unlink(missing_ok=True)
                features.append({
                    "candidate_id": candidate_id,
                    "error": "Failed to write WAV file for hash computation",
                })
                continue

            wav_sha256 = hashlib.sha256(tmp_path.read_bytes()).hexdigest()
            tmp_path.unlink()  # Clean up temp file

            try:
                # Pull this candidate's frozen competition scores.
                scored = scored_rows.get(candidate_id)
                crop = (scored or {}).get("crop") or {}
                ctc_status = crop.get("status", "MISSING")

                # Real text relation via frozen Round 28D greedy collapse on the
                # candidate crop emission. Reuse the verified collapse() and
                # classification using complete target aliases.
                relation = "UNKNOWN"
                text_relation: dict[str, Any] = {"greedy_tokens": None}
                if ctc_status == "OK" and target_tokens:
                    try:
                        crop_emission = infer_fn(candidate_pcm)  # [T, V]
                        greedy_ids = collapse(
                            crop_emission.argmax(dim=-1).tolist(), blank_id
                        )
                        greedy_tokens = [
                            inv_dictionary.get(i, "<unk>") for i in greedy_ids
                        ]
                        clean = "".join(greedy_tokens).strip("|")
                        
                        # Frozen Round 28D: aliases is a tuple of complete target
                        # strings. For sample_103 target "ありがとうございます", this is
                        # just ("ありがとうございます",).
                        aliases = (target_clean,)  # No variants for this target
                        if clean in aliases:
                            relation = "TARGET_MATCH"
                        elif clean:
                            # Check if clean starts with any complete alias and is longer
                            prefixes = [
                                a for a in aliases
                                if clean.startswith(a) and len(clean) > len(a)
                            ]
                            if prefixes:
                                relation = "EXTRA_TEXT_HINT"
                        
                        text_relation = {
                            "greedy_ids": greedy_ids,
                            "greedy_tokens": greedy_tokens,
                            "target_tokens": target_tokens,
                            "aliases": aliases,
                            "clean": clean,
                        }
                    except Exception:
                        relation = "UNKNOWN"

                # probe_offsets accepts global coordinates and returns local spans.
                head_span, tail_span = probe_offsets(
                    sample_rate=sample_rate,
                    candidate_start_sample=candidate_start,
                    candidate_end_sample_exclusive=candidate_end,
                    window_start_sample=window_start,
                    window_end_sample_exclusive=window_start + window_length,
                )

                try:
                    evidence: ProbeEvidence = measure_probe(
                        window.samples,
                        sample_rate=sample_rate,
                        head_start=head_span[0],
                        head_end=head_span[1],
                        tail_start=tail_span[0],
                        tail_end=tail_span[1],
                        tight_reference_rms=tight_ref_rms,
                    )
                    head_rms, tail_rms, complete = evidence.boundary_features()
                except AcousticShadowFeatureError:
                    head_rms, tail_rms, complete = None, None, False

                # Add to features for backward compatibility
                features.append({
                    "candidate_id": candidate_id,
                    "start_sample": candidate_start,
                    "end_sample_exclusive": candidate_end,
                    "duration_ms": duration_ms,
                    "pcm_sha256": pcm_sha256,
                    "wav_sha256": wav_sha256,
                    "boundary_measurement_complete": complete,
                    "head_span_inside_window": list(head_span),
                    "tail_span_inside_window": list(tail_span),
                })

                # Add to candidates detail for evidence validation
                candidates_detail.append({
                    "candidate_id": candidate_id,
                    "start_sample": candidate_start,
                    "end_sample_exclusive": candidate_end,
                    "pcm_sha256": pcm_sha256,
                    "wav_sha256": wav_sha256,
                    "ctc_status": ctc_status,
                    "ctc_candidate_scores": {
                        "logp_blank": crop.get("logp_blank"),
                        "logp_target": crop.get("logp_target"),
                        "logp_double_target": crop.get("logp_double_target"),
                    } if ctc_status == "OK" else None,
                    "relation": relation,
                    "text_relation": text_relation,
                    "head_rms_80": head_rms,
                    "tail_rms_80": tail_rms,
                })

                # Add to rows for V2-A ranker
                rows.append({
                    "review_id": candidate_id,
                    "candidate_id": candidate_id,
                    "start_sample": candidate_start,
                    "end_sample_exclusive": candidate_end,
                    "duration_ms": duration_ms,
                    "pcm_sha256": pcm_sha256,
                    "wav_sha256": wav_sha256,
                    "ctc_status": ctc_status,
                    "relation": relation,
                    "head_rms_80": head_rms,
                    "tail_rms_80": tail_rms,
                })

            except Exception as error:
                features.append({
                    "candidate_id": candidate_id,
                    "error": f"{type(error).__name__}: {error}",
                })
                continue

        if not rows:
            return {
                "ranking_status": "MISSING_BOUNDARY_EVIDENCE",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": emission_shape,
                "candidates": [],
                "reason": "Boundary features could not be measured for any candidate.",
            }

        candidate_result["features"] = features
        try:
            ranking = ranker_module.rank(rows)
        except ValueError as error:
            return {
                "ranking_status": "RANKER_REFUSED",
                "review_candidate": None,
                "action": AUTOMATIC_ACTION,
                "emission_shape": emission_shape,
                "candidates": candidates_detail,
                "reason": f"Frozen V2-A ranker refused the group: {error}",
            }

        return {
            "ranking_status": ranking["ranking_status"],
            "review_candidate": ranking["review_candidate"],
            "action": ranking["action"],
            "emission_shape": emission_shape,
            "candidates": candidates_detail,
            "features": features,
            "target_tokens": target_tokens,
            "target_unmapped": target_unmapped,
            "geometry": {"width": width, "hop": hop},
            "tight_reference": {
                "range_local": [tight_ref_local_start, tight_ref_local_end],
                "rms": tight_ref_rms,
            },
            "ranker_provenance": self.source_module_loader.provenance(),
            "note": "Shadow measurement only. The frozen ranker always returns ABSTAIN.",
        }

    @staticmethod
    def _map_target_tokens(
        *, text: str, dictionary: dict[str, int], blank_id: int,
    ) -> tuple[list[str], list[tuple[str, int]]]:
        """Dictionary-first mapping; unsupported spoken characters block.

        Keep the existing non-speaking punctuation allowance, but never drop
        or invent a long-vowel token. Preserve dictionary-supported characters.
        """
        tokens: list[str] = []
        unmapped: list[tuple[str, int]] = []
        for index, char in enumerate(text):
            token_id = dictionary.get(char)
            if token_id is not None:
                if token_id == blank_id:
                    unmapped.append((char, index))
                else:
                    tokens.append(char)
            elif not char.isspace() and char not in '、。「」『』（）：？！…・':
                unmapped.append((char, index))
        return tokens, unmapped

    def _build_target_tokens_with_long_vowel(
        self, *, text: str, dictionary: dict[str, int],
    ) -> list[str]:
        tokens, unmapped = self._map_target_tokens(
            text=text, dictionary=dictionary,
            blank_id=self._ctc_state.get("blank_id", 0),
        )
        return [] if unmapped else tokens

    def _build_target_ids_with_long_vowel(
        self, *, text: str, dictionary: dict[str, int],
    ) -> list[int]:
        return [dictionary[token] for token in self._build_target_tokens_with_long_vowel(
            text=text, dictionary=dictionary,
        )]

    # ------------------------------------------------------------------
    # Model lifecycle
    # ------------------------------------------------------------------

    def _frozen(self) -> Any:
        return self.source_module_loader

    def _shadow_ranker_module(self) -> Any:
        return self.source_module_loader.shadow_ranker()

    def ensure_model_loaded(self, reason: str) -> None:
        """Load the aligner model at most once, and say why.

        Called only when the runner knows no model instance exists (a cache
        hit, where the alignment stage never ran). Loading is per run, never
        per candidate.
        """
        if self.aligner is None:
            return
        if self._model_load.count > 0:
            return
        loader = getattr(self.aligner, "_load_model", None)
        if loader is None:
            return
        try:
            whisperx = self.aligner._load_dependency()
            loader(whisperx)
        except Exception as error:  # pragma: no cover - model load failure
            self._model_load.reason = f"{reason}: load failed ({type(error).__name__})"
            return
        self._model_load.reason = reason
        self._model_load.count += 1

    # ------------------------------------------------------------------
    # CTC anchor extraction
    # ------------------------------------------------------------------

    def _ensure_ctc_state(self) -> None:
        """Ensure CTC model state is extracted from aligner, if available."""
        if self._ctc_state:
            return
        if self.aligner is None:
            return
        
        # Extract model and metadata from aligner
        model = getattr(self.aligner, "_align_model", None)
        metadata = getattr(self.aligner, "_metadata", None)
        
        if model is None or metadata is None:
            return
        
        # Access dictionary from metadata (it's a dict, not an attribute)
        dictionary = metadata.get("dictionary") if isinstance(metadata, dict) else None
        blank_id = 0
        if isinstance(dictionary, dict):
            for char, code in dictionary.items():
                if char == '[pad]' or char == '<pad>':
                    blank_id = int(code)
                    break
        
        self._ctc_state = {
            "model": model,
            "blank_id": blank_id,
            "dictionary": dictionary or {},
        }

    def _extract_ctc_anchors(
        self,
        *,
        window: PcmWindow,
        text: str,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Run CTC inference and extract anchor evidence for the given text.
        
        Returns (anchor_evidence, error_message). Each anchor is a dict with:
        - target_index: index into the token sequence
        - token: the character
        - token_id: integer token ID
        - frame: peak frame index
        - probability: peak probability
        - global_sample: integer sample coordinate in the source file
        
        If anchors are successfully extracted, error_message is None. 
        Otherwise anchor_evidence is empty.
        
        Any character that cannot be mapped to the CTC vocabulary causes a BLOCKED
        result. Punctuation and spaces are allowed to be unmapped per frozen rules.
        """
        self._ensure_ctc_state()
        if not self._ctc_state:
            return [], "CTC model not available in aligner"
        
        model = self._ctc_state["model"]
        blank_id = self._ctc_state["blank_id"]
        dictionary = self._ctc_state["dictionary"]
        
        target_tokens, unmapped_chars = self._map_target_tokens(
            text=text, dictionary=dictionary, blank_id=blank_id,
        )
        target_ids = [dictionary[token] for token in target_tokens]
        anchor_evidence: list[dict[str, Any]] = []

        # Any character that cannot be mapped causes BLOCKED
        if unmapped_chars:
            unmapped_str = "".join(c for c, _ in unmapped_chars[:20])
            return [], f"Unmapped characters in text: {unmapped_str} (positions: {[i for _, i in unmapped_chars[:20]]})"
        
        if not target_ids:
            return [], f"No characters in text found in CTC vocabulary: {text[:50]}"
        
        # Convert PCM to torch tensor and run inference
        try:
            import torch
            import torch.nn.functional as F
            
            # Window samples are already at 16kHz (PcmEvidenceReader ensures this)
            pcm_array = window.samples
            if len(pcm_array) < 400:  # Minimum 25ms at 16kHz
                return [], f"Window too short for CTC inference: {len(pcm_array)} samples"
            
            audio_tensor = torch.from_numpy(pcm_array.copy()).float()
            
            # Run model inference - use same pattern as Round 27
            device = next(model.parameters()).device
            dtype = next(model.parameters()).dtype
            audio_tensor = audio_tensor.to(device=device, dtype=dtype)
            
            # Add batch dimension: [T] -> [1, T]
            audio_tensor = audio_tensor.unsqueeze(0)
            
            with torch.no_grad():
                outputs = model(audio_tensor)
                logits = outputs.logits  # [1, T, V]
            
            # Compute log probabilities
            log_probs = F.log_softmax(logits, dim=-1)  # [1, T, V]
            
            # Remove batch dimension: [1, T, V] -> [T, V] (2D tensor required)
            log_probs = log_probs.squeeze(0)
            
        except Exception as error:
            return [], f"CTC inference failed: {type(error).__name__}: {error}"
        
        # Call frozen Viterbi alignment - pass 2D torch.Tensor, not list
        try:
            ctc_core = self.source_module_loader.ctc_core()
            alignment_result = ctc_core.ctc_viterbi_align(
                log_probs=log_probs,  # 2D torch.Tensor [T, V]
                target_ids=target_ids,
                blank_id=blank_id,
            )
            
            # Check validity - must check alignment_result.valid
            if not alignment_result.valid:
                return [], f"Viterbi alignment failed: {alignment_result.failure_reason or 'unknown'}"
            
        except Exception as error:
            return [], f"Viterbi alignment failed: {type(error).__name__}: {error}"
        
        # Convert frame spans to global sample spans
        # Frame stride is the hop length from the model config (320 samples per frame at 16kHz for wav2vec2)
        FRAME_STRIDE = 320
        for token_align in alignment_result.target_alignments:
            target_idx = token_align["target_index"]
            if not 0 <= target_idx < len(target_tokens):
                return [], "Viterbi target index outside mapped target tokens"
            char = target_tokens[target_idx]

            # Use peak_frame as the anchor point
            peak_frame = token_align["peak_frame"]
            sample_offset = peak_frame * FRAME_STRIDE
            global_sample = window.global_start_sample + sample_offset
            
            anchor_evidence.append({
                "target_index": target_idx,
                "token": char,
                "token_id": token_align["token_id"],
                "frame": peak_frame,
                "probability": token_align["peak_probability"],
                "global_sample": global_sample,
            })
        
        if not anchor_evidence:
            return [], "Viterbi alignment produced no token alignments"
        
        return anchor_evidence, None

    # ------------------------------------------------------------------
    # Outputs
    # ------------------------------------------------------------------

    def _provenance(self) -> dict[str, dict[str, str]]:
        loader = self.source_module_loader
        loader.acoustic_core()
        loader.ctc_core()
        loader.shadow_ranker()
        return loader.provenance()

    def _write_previews(
        self,
        *,
        subtitle: Subtitle,
        window: PcmWindow,
        sample_rate: int,
        candidate_result: dict[str, Any],
    ) -> list[str]:
        """Write the original window and any candidate spans as listenable WAV.

        Previews are written at the *file's own* sample rate, so what a reviewer
        hears maps 1:1 onto the sample coordinates in the report. If no candidate
        was generated, only the window is written; nothing is synthesized to
        fill the gap.
        """
        if not self.write_audio_previews or self.preview_directory is None:
            return []
        if not len(window.samples):
            return []

        self.preview_directory.mkdir(parents=True, exist_ok=True)
        stem = f"subtitle-{subtitle.index:05d}"
        paths: list[str] = []

        window_path = self.preview_directory / f"{stem}-window.wav"
        if _write_pcm16_wav(window_path, window.samples, sample_rate=sample_rate) is not None:
            paths.append(str(window_path))

        window_start = int(window.global_start_sample)
        for candidate_index, candidate in enumerate(candidate_result["candidates"]):
            start = int(candidate["start_sample"]) - window_start
            end = int(candidate["end_sample_exclusive"]) - window_start
            if end <= start:
                continue
            local = window.samples[max(0, start):end]
            if not len(local):
                continue
            candidate_path = self.preview_directory / (
                f"{stem}-candidate-{candidate_index:03d}.wav"
            )
            if _write_pcm16_wav(candidate_path, local, sample_rate=sample_rate) is not None:
                paths.append(str(candidate_path))

        return paths

    def _add_wav_hashes(
        self,
        candidate_result: dict[str, Any],
        preview_paths: list[str],
        window: PcmWindow,
    ) -> None:
        """Compute and add WAV file hashes to candidate records.

        The WAV hash is computed from the actual written WAV file, not from
        the in-memory PCM. This ensures the hash reflects the exact bytes that
        were written to disk.
        """
        if not preview_paths:
            return

        from hashlib import sha256

        window_start = int(window.global_start_sample)
        candidate_index = 0
        
        for candidate in candidate_result["candidates"]:
            start = int(candidate["start_sample"]) - window_start
            end = int(candidate["end_sample_exclusive"]) - window_start
            
            if end <= start:
                continue
            
            # Find the corresponding WAV file
            # File naming: subtitle-XXXXX-candidate-YYY.wav where YYY is candidate_index
            # But we need to match by path pattern since indices may not be contiguous
            candidate_wav_path = None
            for path in preview_paths:
                if f"-candidate-{candidate_index:03d}.wav" in path:
                    candidate_wav_path = path
                    break
            
            if candidate_wav_path and Path(candidate_wav_path).exists():
                try:
                    wav_bytes = Path(candidate_wav_path).read_bytes()
                    candidate["wav_sha256"] = sha256(wav_bytes).hexdigest()
                except OSError:
                    candidate["wav_sha256"] = None
            else:
                candidate["wav_sha256"] = None
            
            candidate_index += 1

    def _write_report(self, report: dict[str, Any]) -> Path | None:
        try:
            self.report_directory.mkdir(parents=True, exist_ok=True)
            report_path = self.report_directory / SHADOW_REPORT_FILE_NAME
            report_path.write_text(
                json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
            return report_path
        except OSError:
            # The report itself is optional output; a write failure must not
            # disturb the official result. The caller still receives the report
            # dict in memory.
            return None


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _flatten_sentences(document: Document) -> tuple[Sentence, ...]:
    """Same flattening order the production stages use.

    Mirrors ``phonetic_subtitle_tail_stage``: ``[s for seg in segments for s
    in seg.sentences]``. ``source_sentence_index`` is an index into exactly
    this list, so any other order would silently name the wrong sentence.
    """
    return tuple(
        sentence for segment in document.segments for sentence in segment.sentences
    )


def _write_pcm16_wav(path: Path, samples: Any, *, sample_rate: int) -> Path | None:
    """Write float32 mono samples as 16-bit PCM WAV at the file's own rate.
    
    Matches frozen Round 28D encoding: np.clip(pcm, -1, 1) * 32767 cast to <i2.
    Uses float32 input directly (not float64) to match the frozen contract.
    """
    import wave

    import numpy as np

    try:
        # Frozen Round 28D contract: operate on float32 directly
        pcm_array = np.asarray(samples, dtype=np.float32)
        clipped = np.clip(pcm_array, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype("<i2")
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(int(sample_rate))
            handle.writeframes(pcm16.tobytes())
        return path
    except (OSError, ValueError, wave.Error):
        return None


def _subtitle_identity(subtitle: Subtitle) -> dict[str, Any]:
    return {
        "index": subtitle.index,
        "text": _safe(subtitle.text),
        "source_sentence_index": subtitle.source_sentence_index,
        "start_char": subtitle.start_char,
        "end_char": subtitle.end_char,
    }


def _time_range_dict(time_range: Any) -> dict[str, float]:
    return {
        "start_seconds": float(time_range.start_seconds),
        "end_seconds": float(time_range.end_seconds),
        "duration_seconds": float(time_range.duration_seconds),
    }


def _record(
    *,
    subtitle: Subtitle,
    status: str,
    trigger_reason: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in VALID_STATUSES:
        raise AcousticShadowObserverError(f"Unknown shadow status: {status}")
    record: dict[str, Any] = {
        "identity": _subtitle_identity(subtitle),
        "status": status,
        "trigger_reason": trigger_reason,
        "anchor_source": ANCHOR_SOURCE_UNAVAILABLE,
        "candidate_ranges": [],
        "generation_basis": {"generator": "NOT_INVOKED"},
        "ranking": {"ranking_status": "NOT_PERFORMED", "action": AUTOMATIC_ACTION},
        "risk_status": RISK_UNKNOWN,
        "automatic_action": AUTOMATIC_ACTION,
    }
    if detail:
        record.update(detail)
    record["anchor_source"] = record.get("generation_basis", {}).get(
        "anchor_source", ANCHOR_SOURCE_UNAVAILABLE
    )
    return record


def _error_record(subtitle: Subtitle, *, stage: str, error: BaseException) -> dict[str, Any]:
    record = _record(
        subtitle=subtitle,
        status=STATUS_ERROR,
        trigger_reason=f"OBSERVER_{stage.upper()}",
    )
    record["error"] = {"error_type": type(error).__name__, "message": str(error)}
    return record


def _risk_status(candidate_result: dict[str, Any], ranking: dict[str, Any]) -> str:
    """Derive a review flag from frozen risk attributes only.

    No new threshold. Any flag comes from the frozen candidate's own
    ``anchor_coverage_risk`` / ``adjacent_region_risk`` / ``touches_window_edge``
    attributes, or from a missing ranking.
    """
    if ranking.get("ranking_status") in {
        "MISSING_BOUNDARY_EVIDENCE",
        "NO_CANDIDATES",
        "RANKER_REFUSED",
    }:
        return RISK_UNKNOWN

    for candidate in candidate_result.get("candidates", ()):
        if candidate.get("anchor_coverage_risk"):
            return RISK_ANCHOR_COVERAGE
        if candidate.get("adjacent_region_risk"):
            return RISK_ADJACENT_REGION
        if candidate.get("touches_window_edge"):
            return RISK_EDGE
    return RISK_NONE


def _safe(value: Any) -> Any:
    """Coerce a value for JSON serialization without altering data."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


__all__ = [
    "ANCHOR_SOURCE_UNAVAILABLE",
    "AUTOMATIC_ACTION",
    "BLOCKER_CTC_ANCHOR_UNAVAILABLE",
    "INTERPRETATION_RULES",
    "REPORT_SCHEMA_VERSION",
    "SHADOW_REPORT_FILE_NAME",
    "STATUS_ANALYZED",
    "STATUS_BLOCKED",
    "STATUS_ERROR",
    "STATUS_SKIPPED",
    "VALID_STATUSES",
    "AcousticShadowObservation",
    "AcousticShadowObserver",
    "AcousticShadowObserverError",
]
