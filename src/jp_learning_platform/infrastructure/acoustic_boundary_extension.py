"""Apply the frozen one-sided acoustic boundary extension algorithm as an
opt-in, failure-protected pipeline hook.

This module wires the validated Round 31B / 31C / 32A "non-shared boundary
one-sided extension" algorithm into the production pipeline behind the CLI flag
``--experimental-acoustic-boundary-extension`` (default OFF).

The hook is intentionally NOT a pipeline stage: it runs after every existing
subtitle-processing stage and immediately before the writer stage, on a
per-run copy of the context. Cache fingerprints, stage order and cache
formats are unaffected; cached contexts are never written back with adjusted
subtitles.

Algorithm order is frozen and must not be reordered or pre-filtered:

0. R32A hull-blocked eligibility gate (``LocalWindowBuilder.build_window``);
   only subtitles that exactly reproduce the R32A WINDOW_BLOCK error proceed.
1. R31B ``plan_window`` builds the decode window.
2. Real CTC anchors via the frozen evidence path
   (``evidence(..., control=False, old=None, geometry=(400, 320))``).
3. Frozen candidate generator (``observer._generate_candidates``).
4. R31C full 4-direction comparison (``plan_row`` + ``score_once``) — the
   original subtitle participates in the same ranking group; nothing is
   pre-filtered and TARGET_MATCH is never required.
5. Frozen V2-A ranker (``observer._rank``).
6. R32A post-ranking extension filter (``extension_allowed``), followed by
   the batch conflict check (``conflicts``) over all accepted adjustments per
   recording: two overlapping resulting ranges veto BOTH, with no order
   preference.

Only HEAD_EXTEND / TAIL_EXTEND on non-shared boundaries may ever be applied.
Trims, shared-boundary joint adjustments, simultaneous head+tail changes, text
changes, numbering changes, splits and speaker changes are forbidden. The ranker
always wins: if the frozen ranker selected something the filter does not accept,
the original subtitle is kept — no substitution is ever picked.

Failure protection: any anomaly (missing anchors, CTC inference failure, model
load failure, missing evidence, ranking failure, identity/time inconsistency,
adjacent conflict, PCM anomaly, ...) keeps the original subtitle and is recorded
in the JSON audit report. The hook never raises out to the pipeline.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import math
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

from jp_learning_platform.domain.models import Document, PipelineContext, Subtitle
from jp_learning_platform.infrastructure.acoustic_shadow_observer import (
    AcousticShadowObserver,
    LOCAL_WINDOW_EXPAND_MS,
    MAX_WINDOW_DURATION_MS,
)
from jp_learning_platform.infrastructure.acoustic_shadow_pcm import (
    PcmEvidenceReader,
    SHADOW_PCM_SAMPLE_RATE,
    SHADOW_PCM_CHANNELS,
    SHADOW_PCM_SAMPLE_WIDTH_BYTES,
)
from jp_learning_platform.infrastructure.acoustic_shadow_sources import (
    FrozenAcousticModules,
)
from jp_learning_platform.infrastructure.pipeline_cache import FFmpegAudioNormalizer

SWITCH_NAME = "--experimental-acoustic-boundary-extension"

FROZEN_ROUND31B_SHA = "67ee5c656e6239638abc1d49379ff10791b050d15360855177604e6d012d0f24"
FROZEN_ROUND31C_SHA = "20b2e44f38b0d9bf23c46ec98b290d8ffd17492bb2223ebcfd0640704b8e3407"
FROZEN_ROUND32A_SHA = "cec87cccd6a3ce419379039ebe88edd198f7e0ee07a9a5401499757385f896e6"

_MODEL_GEOMETRY = (400, 320)
_RATE = 16_000  # Frozen R31B constant; used for sample<->seconds conversion
_R32A_MODEL_NAME = "jonatasgrosman/wav2vec2-large-xlsr-53-japanese"
_R32A_DICTIONARY_SHA = (
    "0350bd644be059159e5df4c3f13f15a2c1e877e6ceb189f883a3513c0d8d41b3"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    """ISO-8601 UTC timestamp for audit metadata."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _safe_int(x: Any) -> int:
    """Convert to int, returning 0 for None or non-numeric values."""
    if x is None:
        return 0
    try:
        return int(x)
    except (ValueError, TypeError):
        return 0


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SubtitleMirror:
    """Dict mirror of a Subtitle with the identity keys the frozen code reads.

    The frozen ``span()`` helper indexes subtitles with ``obj[k]`` and R32A's
    identity fields use ``item["field"]``, so frozen helpers are fed plain
    dicts built from the production domain objects. Production ``Subtitle``
    objects are never modified in place.
    """

    index: int
    text: str
    start_seconds: float
    end_seconds: float
    source_sentence_index: int | None
    start_char: int | None
    end_char: int | None

    def as_dict(self) -> dict[str, Any]:
        """Flat seconds dict matching frozen round31b ``span()`` contract.

        Frozen ``span()`` reads ``obj["start_seconds"]``/``obj["end_seconds"]``
        directly (float seconds).  No nesting, no millisecond conversion.
        """
        return {
            "index": self.index,
            "text": self.text,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "source_sentence_index": self.source_sentence_index,
            "start_char": self.start_char,
            "end_char": self.end_char,
        }


@dataclass(slots=True)
class _Row:
    """One candidate row flowing through the frozen R31B/R31C/R32A chain."""

    item_id: str
    recording: str
    year: str
    identity: dict[str, Any]
    subtitle: _SubtitleMirror
    status: str = "NOT_ATTEMPTED"
    detail: str = ""
    plan: dict[str, Any] | None = None
    evidence: dict[str, Any] | None = None
    comparison: dict[str, Any] | None = None
    proposal: dict[str, Any] | None = None
    rejected_reason: str | None = None


@dataclass(slots=True)
class _AuditRecord:
    """One per-subtitle audit record accumulated while a recording is processed."""

    item_id: str
    index: int
    kept_original: bool = True
    outcome: str = "KEEP_ORIGINAL"
    reason: str = ""
    old_samples: list[int] | None = None
    new_samples: list[int] | None = None
    evidence_status: str | None = None
    candidates_generated: int | None = None
    ranking_status: str | None = None
    ranking_chosen: str | None = None
    ranking_reason: str | None = None
    conflict_with: list[str] = field(default_factory=list)
    applied: bool = False
    proven_correct: bool = False

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass(slots=True)
class _RunAudit:
    """Aggregated audit state for one recording inside one run."""

    recording: str
    rows: list[_Row] = field(default_factory=list)
    records: list[_AuditRecord] = field(default_factory=list)
    model_load_count: int = 0
    pcm_decode_count: int = 0
    attempted: int = 0
    applied: int = 0
    kept: int = 0
    rejections: dict[str, int] = field(default_factory=dict)

    def bump(self, key: str) -> None:
        self.rejections[key] = self.rejections.get(key, 0) + 1


# ---------------------------------------------------------------------------
# Acoustic Boundary Extension Hook
# ---------------------------------------------------------------------------


class AcousticBoundaryExtensionHook:
    """Optional pre-writer hook applying frozen R31B/R31C/R32A one-sided extension.

    Contract:
    - Default OFF: caller must not instantiate or invoke when flag is absent.
    - On any failure, keeps original subtitle and records reason in audit.
    - Never modifies cache; operates only on per-run context copy.
    - Reuses existing observer + PCM reader; at most one decode per recording.
    - Batch conflict check: if two resulting ranges overlap, veto BOTH.
    """

    def __init__(
        self,
        *,
        observer: AcousticShadowObserver,
        pcm_reader: PcmEvidenceReader,
        frozen_modules: FrozenAcousticModules,
        audit_report_path: Path | None = None,
    ) -> None:
        self._observer = observer
        self._pcm_reader = pcm_reader
        self._frozen = frozen_modules
        self._audit_report_path = audit_report_path
        self._run_audits: dict[str, _RunAudit] = {}  # keyed by recording name
        self._frozen_shas: dict[str, str] = {
            "round31b": FROZEN_ROUND31B_SHA,
            "round31c": FROZEN_ROUND31C_SHA,
            "round32a": FROZEN_ROUND32A_SHA,
        }

    def run(self, document: Document, source_path: Path) -> Document:
        """Apply extension adjustments; returns a new Document or the original.

        All adjustments use ``dataclasses.replace`` on a per-run copy. On any
        error, the original document object is returned unchanged.
        """
        recording_name = source_path.stem
        audit = _RunAudit(recording=recording_name)
        self._run_audits[recording_name] = audit

        try:
            adjusted = self._process_document(document, source_path, audit)
        except Exception as exc:
            # Failure protection: keep all originals, record exception
            audit.bump("EXCEPTION_IN_HOOK")
            logger.warning(
                "Acoustic boundary extension hook failed for %s: %s",
                recording_name,
                exc,
                exc_info=True,
            )
            adjusted = document

        # Track PCM decode count
        try:
            audit.pcm_decode_count = self._pcm_reader.decode_count
        except Exception:
            pass

        # Track model load count (observer._model_load.count)
        try:
            count = getattr(self._observer, "_model_load", None)
            if count is not None:
                count_val = getattr(count, "count", None)
                if isinstance(count_val, int):
                    audit.model_load_count = count_val
        except Exception:
            pass

        self._write_audit_report()
        return adjusted

    def _process_document(
        self,
        document: Document,
        source_path: Path,
        audit: _RunAudit,
    ) -> Document:
        """Main processing loop with batch conflict resolution.

        Returns a new Document if any adjustments were applied, otherwise
        the original.
        """
        # ---- Fix 1: PCM standardization (mirrors observer _prepare_pcm_source) ----
        audio_path = self._observer._resolve_audio_path(source_path)
        if audio_path is None:
            logger.debug("No audio file resolved for %s; skipping", source_path)
            return document

        pcm_path = self._standardize_pcm(audio_path, source_path, audit)
        if pcm_path is None:
            logger.debug("PCM standardization failed for %s; skipping", source_path)
            return document

        # Read full PCM once (single decode per recording)
        pcm_window = self._pcm_reader.read(pcm_path)
        if pcm_window is None:
            logger.debug("PCM decode failed for %s; skipping", source_path)
            audit.bump("PCM_DECODE_FAILED")
            return document

        total_duration_samples = pcm_window.duration_samples
        if total_duration_samples <= 0:
            logger.debug("PCM has zero duration for %s; skipping", source_path)
            audit.bump("PCM_EMPTY")
            return document

        # ---- Fix 4: model/dictionary/geometry verification (BLOCKS on mismatch) ----
        if not self._verify_model_provenance(audit):
            logger.warning(
                "Model provenance verification failed for %s; blocking extension",
                source_path.stem,
            )
            audit.bump("PROVENANCE_BLOCKED")
            return document

        # Bind observer to this document
        object.__setattr__(self._observer, "_bound_document_path", source_path)
        object.__setattr__(self._observer, "_pcm_resolutions", {})
        object.__setattr__(self._observer, "_pcm_input", {})

        # Flatten sentences for source_sentence_index resolution
        sentences = [s for seg in document.segments for s in seg.sentences]

        # Build sentence dicts for frozen plan_window (needs start/end_seconds)
        sentence_dicts: list[dict[str, Any]] = []
        for s in sentences:
            sentence_dicts.append(
                {
                    "text": s.text,
                    "start_seconds": s.time_range.start_seconds,
                    "end_seconds": s.time_range.end_seconds,
                    "words": (
                        [
                            {
                                "text": w.text,
                                "start_seconds": w.time_range.start_seconds,
                                "end_seconds": w.time_range.end_seconds,
                            }
                            for w in s.words
                        ]
                        if hasattr(s, "words") and s.words
                        else None
                    ),
                }
            )

        # ---- Fix 4: R32A hull-blocked eligibility gate ----
        r32a = self._frozen.round32a()
        b = self._frozen.acoustic_core()  # For WINDOW_BLOCK constant
        builder = b.LocalWindowBuilder(
            sample_rate=_RATE,
            expand_ms=LOCAL_WINDOW_EXPAND_MS,
            max_window_duration_ms=MAX_WINDOW_DURATION_MS,
        )

        # Build rows from all subtitles, checking hull-blocked eligibility
        rows: list[_Row] = []
        for subtitle in document.subtitles:
            if subtitle.source_sentence_index is None:
                continue
            if subtitle.source_sentence_index >= len(sentences):
                continue

            mirror = _SubtitleMirror(
                index=subtitle.index,
                text=subtitle.text,
                start_seconds=subtitle.time_range.start_seconds,
                end_seconds=subtitle.time_range.end_seconds,
                source_sentence_index=subtitle.source_sentence_index,
                start_char=subtitle.start_char,
                end_char=subtitle.end_char,
            )

            row = _Row(
                item_id=f"sub_{subtitle.index:04d}",
                recording=source_path.stem,
                year="unknown",  # Production doesn't track year
                identity={
                    "index": subtitle.index,
                    "text": subtitle.text,
                    "source_sentence_index": subtitle.source_sentence_index,
                    "start_char": subtitle.start_char,
                    "end_char": subtitle.end_char,
                },
                subtitle=mirror,
            )

            # ---- Fix 4: R32A hull-blocked eligibility gate ----
            # Replicate R32A population() L102-109 pattern exactly:
            # start=min(sub_start, sentence_start), end=max(sub_end, sentence_end)
            sentence = sentences[subtitle.source_sentence_index]
            start = min(
                subtitle.time_range.start_seconds,
                sentence.time_range.start_seconds,
            )
            end = max(
                subtitle.time_range.end_seconds,
                sentence.time_range.end_seconds,
            )
            try:
                builder.build_window(
                    target_start_time=start,
                    target_end_time=end,
                    repeat_start_time=start,
                    repeat_end_time=end,
                    total_audio_duration=total_duration_samples / _RATE,
                )
                # Not blocked: skip (R32A only processes hull-blocked)
                audit.bump("NOT_HULL_BLOCKED")
                continue
            except Exception as exc:
                # Must exactly match R32A L106 construction: "Frozen window builder refused the range: " + str(err)
                expected_msg = self._frozen.round31b().WINDOW_BLOCK
                actual_msg = "Frozen window builder refused the range: " + str(exc)
                if actual_msg != expected_msg:
                    audit.bump("HULL_GATE_ERROR")
                    continue

            rows.append(row)

        audit.rows = rows
        audit.attempted = len(rows)

        if not rows:
            logger.debug("No eligible subtitles in %s", source_path.stem)
            return document

        # Process each row through frozen chain
        accepted_proposals: list[dict[str, Any]] = []  # For batch conflict check

        for row in rows:
            try:
                proposal = self._process_row(
                    row,
                    document,
                    source_path,
                    sentences,
                    sentence_dicts,
                    pcm_path,
                    total_duration_samples,
                    audit,
                )
                if proposal is not None:
                    accepted_proposals.append(proposal)
            except Exception as exc:
                row.status = "FAILED"
                row.detail = f"{type(exc).__name__}: {exc}"
                audit.bump("ROW_PROCESSING_EXCEPTION")
                audit.records.append(
                    _AuditRecord(
                        item_id=row.item_id,
                        index=row.subtitle.index,
                        outcome="KEEP_ORIGINAL",
                        reason=f"EXCEPTION: {type(exc).__name__}: {exc}",
                    )
                )
                logger.debug(
                    "Row %s failed: %s",
                    row.item_id,
                    exc,
                    exc_info=True,
                )

        # Batch conflict check (R32A conflicts())
        conflicting_ids = r32a.conflicts(accepted_proposals)

        # ---- Fix 6: collect adjustments, never mutate frozen Document ----
        adjustments: list[tuple[int, Subtitle]] = []  # (sub_idx, new_sub)

        # Apply accepted proposals (excluding conflicts)
        for proposal in accepted_proposals:
            if proposal["item_id"] in conflicting_ids:
                # Veto both overlapping proposals
                audit.bump("CONFLICT_VETO")
                # Record conflict in audit for both items
                for row in rows:
                    if row.item_id == proposal["item_id"]:
                        audit.records.append(
                            _AuditRecord(
                                item_id=row.item_id,
                                index=row.subtitle.index,
                                outcome="KEEP_ORIGINAL",
                                reason="CONFLICT_VETO",
                                conflict_with=[c for c in conflicting_ids],
                            )
                        )
                continue

            # Find the row and apply
            for row in rows:
                if row.item_id == proposal["item_id"]:
                    new_sub = self._apply_proposal(
                        row,
                        proposal,
                        document,
                        audit,
                    )
                    if new_sub is not None:
                        adjustments.append(new_sub)
                    break

        # Rebuild document if any adjustments applied
        if adjustments:
            new_subs = list(document.subtitles)
            for sub_idx, new_sub in adjustments:
                new_subs[sub_idx] = new_sub
            document = dataclasses.replace(document, subtitles=tuple(new_subs))

        # Update audit counters
        audit.applied = sum(1 for r in audit.records if r.applied)
        audit.kept = audit.attempted - audit.applied

        logger.info(
            "Acoustic boundary extension: %d attempted, %d applied, %d kept original",
            audit.attempted,
            audit.applied,
            audit.kept,
        )
        return document

    def _standardize_pcm(
        self,
        audio_path: Path,
        source_path: Path,
        audit: _RunAudit,
    ) -> Path | None:
        """Mirror observer _prepare_pcm_source() for Round 29G MP3 standardization.

        Detects .mp3, computes SHA-256, normalizes via FFmpegAudioNormalizer into
        a fresh temp dir under report_directory/normalized-audio, validates via
        pcm_reader.read() + evidence_for() with
        (sample_rate==16000, channels==1, sample_width_bytes==2, total_samples>0).

        Returns the normalized WAV Path, or None on failure.
        """
        # Detect if source is MP3 (needs normalization)
        if audio_path.suffix.lower() != ".mp3":
            # Non-MP3: use as-is (already standardized by production)
            return audio_path

        # Compute SHA-256 for provenance
        try:
            sha = _sha256_file(audio_path)
        except Exception as exc:
            logger.warning("Failed to compute SHA-256 for %s: %s", audio_path, exc)
            audit.bump("PCM_SHA_FAILED")
            return None

        # Normalize via FFmpegAudioNormalizer into fresh temp dir
        try:
            report_dir = (
                self._audit_report_path.parent
                if self._audit_report_path
                else source_path.parent
            )
            norm_dir = report_dir / "normalized-audio"
            norm_dir.mkdir(parents=True, exist_ok=True)

            normalizer = FFmpegAudioNormalizer()
            # Pass the bare 64-hex SHA-256 without .wav suffix (observer pattern L572)
            normalized_path = normalizer.normalize(audio_path, norm_dir, sha)

            # Verify the normalizer returned a path in our allocated directory
            if normalized_path.resolve().parent != norm_dir.resolve():
                logger.warning(
                    "Normalizer returned path outside allocated directory: %s",
                    normalized_path,
                )
                audit.bump("PCM_OUTPUT_PATH_INVALID")
                return None
        except Exception as exc:
            logger.warning("Failed to normalize %s: %s", audio_path, exc)
            audit.bump("PCM_NORMALIZE_FAILED")
            return None

        # Validate via pcm_reader.read() + evidence_for()
        try:
            pcm_window = self._pcm_reader.read(normalized_path)
            if pcm_window is None:
                audit.bump("PCM_READ_FAILED")
                return None

            evidence = self._pcm_reader.evidence_for(normalized_path)
            if evidence is None:
                audit.bump("PCM_EVIDENCE_FAILED")
                return None

            # Verify format matches frozen contract
            if (
                evidence.sample_rate != SHADOW_PCM_SAMPLE_RATE
                or evidence.channels != SHADOW_PCM_CHANNELS
                or evidence.sample_width_bytes != SHADOW_PCM_SAMPLE_WIDTH_BYTES
                or evidence.total_samples <= 0
            ):
                logger.warning(
                    "Normalized PCM format mismatch for %s: sr=%d, ch=%d, width=%d, samples=%d",
                    normalized_path,
                    evidence.sample_rate,
                    evidence.channels,
                    evidence.sample_width_bytes,
                    evidence.total_samples,
                )
                audit.bump("PCM_FORMAT_MISMATCH")
                return None

        except Exception as exc:
            logger.warning("PCM validation failed for %s: %s", normalized_path, exc)
            audit.bump("PCM_VALIDATION_FAILED")
            return None

        return normalized_path

    def _verify_model_provenance(self, audit: _RunAudit) -> bool:
        """Verify model, dictionary, geometry, and frozen SHAs match R32A contract.

        Mirrors R32A L264-268 verification pattern.

        Returns True if all provenance checks pass, False if any mismatch blocks
        automatic adjustment. On BLOCK, the caller must keep original subtitles.
        """
        try:
            # Ensure model is loaded (at most once per run)
            self._observer.ensure_model_loaded("acoustic_boundary_extension_hook")
            self._observer._ensure_ctc_state()

            # Verify model load count is exactly 1
            count = getattr(self._observer, "_model_load", None)
            if count is not None:
                count_val = getattr(count, "count", None)
                if isinstance(count_val, int) and count_val != 1:
                    logger.warning("Model load count is %d, expected 1", count_val)
                    audit.bump("MODEL_LOAD_COUNT_MISMATCH")
                    return False

            # Verify model name via observer._ctc_state["model"].config (R32A L266-267)
            ctc_state = getattr(self._observer, "_ctc_state", None)
            if not ctc_state or "model" not in ctc_state:
                logger.warning("CTC state unavailable: cannot verify model name")
                audit.bump("CTC_STATE_UNAVAILABLE")
                return False

            model = ctc_state["model"]
            cfg = getattr(model, "config", None)
            if cfg is None:
                logger.warning("Model config unavailable: cannot verify name/geometry")
                audit.bump("MODEL_CONFIG_UNAVAILABLE")
                return False

            name_or_path = getattr(cfg, "_name_or_path", None)
            if name_or_path is None:
                name_or_path = getattr(cfg, "name_or_path", None)
            if name_or_path != _R32A_MODEL_NAME:
                logger.warning(
                    "Model name mismatch: %s != %s", name_or_path, _R32A_MODEL_NAME
                )
                audit.bump("MODEL_NAME_MISMATCH")
                return False

            # Verify dictionary SHA via observer._ctc_state["dictionary"] (R32A L268)
            dictionary = ctc_state.get("dictionary")
            if dictionary is None:
                logger.warning("Dictionary unavailable: cannot verify SHA")
                audit.bump("DICTIONARY_UNAVAILABLE")
                return False

            import json as json_module

            dict_sha = hashlib.sha256(
                json_module.dumps(
                    dictionary, sort_keys=True, ensure_ascii=False
                ).encode()
            ).hexdigest()
            if dict_sha != _R32A_DICTIONARY_SHA:
                logger.warning(
                    "Dictionary SHA mismatch: %s != %s", dict_sha, _R32A_DICTIONARY_SHA
                )
                audit.bump("DICTIONARY_SHA_MISMATCH")
                return False

            # Verify model geometry via frozen model_geometry (R32A L267)
            r31b = self._frozen.round31b()
            geometry_fn = getattr(r31b, "model_geometry", None)
            if geometry_fn is None:
                logger.warning("model_geometry function unavailable")
                audit.bump("MODEL_GEOMETRY_FN_UNAVAILABLE")
                return False

            try:
                geometry = geometry_fn(cfg)
            except Exception as geo_exc:
                logger.warning("Model geometry computation failed: %s", geo_exc)
                audit.bump("MODEL_GEOMETRY_COMPUTATION_FAILED")
                return False

            if geometry != _MODEL_GEOMETRY:
                logger.warning(
                    "Model geometry mismatch: %s != %s", geometry, _MODEL_GEOMETRY
                )
                audit.bump("MODEL_GEOMETRY_MISMATCH")
                return False

            # Verify frozen module SHAs
            for module_name, expected_sha in self._frozen_shas.items():
                source = self._frozen.source(module_name)
                if source.sha256 != expected_sha:
                    logger.warning(
                        "Frozen %s SHA mismatch: %s != %s",
                        module_name,
                        source.sha256,
                        expected_sha,
                    )
                    audit.bump(f"FROZEN_{module_name.upper()}_SHA_MISMATCH")
                    return False

        except Exception as exc:
            logger.warning(
                "Model provenance verification failed: %s", exc, exc_info=True
            )
            audit.bump("MODEL_PROVENANCE_FAILED")
            return False

        return True

    def _process_row(
        self,
        row: _Row,
        document: Document,
        source_path: Path,
        sentences: list[Any],
        sentence_dicts: list[dict[str, Any]],
        pcm_path: Path,
        total_duration_samples: int,
        audit: _RunAudit,
    ) -> dict[str, Any] | None:
        """Process single row through R31B -> R31C -> R32A chain.

        Returns proposal dict if accepted, None otherwise.
        """
        r31b = self._frozen.round31b()
        r31c = self._frozen.round31c()

        # Get the sentence for this subtitle
        si = row.identity["source_sentence_index"]
        if si is None or si >= len(sentence_dicts):
            row.status = "NO_SENTENCE"
            audit.bump("NO_SENTENCE")
            return None
        sentence = sentence_dicts[si]

        # Step 1: R31B plan_window
        sub_dict = row.subtitle.as_dict()
        try:
            plan_result = r31b.plan_window(
                sub_dict,
                sentence,
                total_duration_samples,
            )
        except (ValueError, KeyError, TypeError) as exc:
            row.status = "PLAN_WINDOW_FAILED"
            row.detail = str(exc)
            audit.bump("PLAN_WINDOW_FAILED")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"PLAN_WINDOW_FAILED: {exc}",
                )
            )
            return None

        if plan_result["status"] != "WINDOW_READY":
            row.status = plan_result["status"]
            row.detail = plan_result.get("message", "")
            audit.bump(f"PLAN_{plan_result['status']}")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"PLAN_{plan_result['status']}",
                )
            )
            return None

        row.plan = plan_result
        row.status = "PLANNED"

        # Step 2: R31B evidence (CTC anchors + candidates)
        try:
            evidence_result = r31b.evidence(
                observer=self._observer,
                reader=self._pcm_reader,
                pcm=pcm_path,
                plan=plan_result,
                old=None,  # No control needed
                control=False,
                geometry=_MODEL_GEOMETRY,
            )
        except (ValueError, KeyError, TypeError) as exc:
            row.status = "EVIDENCE_FAILED"
            row.detail = str(exc)
            audit.bump("EVIDENCE_FAILED")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"EVIDENCE_FAILED: {exc}",
                )
            )
            return None

        if evidence_result["status"] not in (
            "CANDIDATES_GENERATED_NOT_RANKED",
            "ANCHORS_MEASURED",
        ):
            row.status = evidence_result["status"]
            row.detail = evidence_result.get("message", "")
            audit.bump(f"EVIDENCE_{evidence_result['status']}")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"EVIDENCE_{evidence_result['status']}",
                    evidence_status=evidence_result["status"],
                )
            )
            return None

        row.evidence = evidence_result
        row.status = "EVIDENCED"

        # Build the row dict that R31C plan_row expects
        r31c_row = {
            "plan": plan_result,
            "evidence": evidence_result,
            "identity": row.identity,
            "item_id": row.item_id,
            "year": row.year,
        }

        # Step 3: R31C plan_row
        try:
            # Build subs list for plan_row (needs index, text, start/end_seconds)
            subs_for_plan = []
            for sub in document.subtitles:
                subs_for_plan.append(
                    {
                        "index": sub.index,
                        "text": sub.text,
                        "start_seconds": sub.time_range.start_seconds,
                        "end_seconds": sub.time_range.end_seconds,
                        "source_sentence_index": sub.source_sentence_index,
                        "start_char": sub.start_char,
                        "end_char": sub.end_char,
                    }
                )

            comparison_plan = r31c.plan_row(
                r31c_row,
                subs_for_plan,
                total_duration_samples,
            )
        except (ValueError, KeyError, TypeError) as exc:
            row.status = "COMPARISON_PLAN_FAILED"
            row.detail = str(exc)
            audit.bump("COMPARISON_PLAN_FAILED")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"COMPARISON_PLAN_FAILED: {exc}",
                )
            )
            return None

        if not comparison_plan or not comparison_plan.get("options"):
            row.status = "NO_GEOMETRIC_OPTION"
            row.detail = "No comparison options generated"
            audit.bump("NO_GEOMETRIC_OPTION")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason="NO_GEOMETRIC_OPTION",
                )
            )
            return None

        # Step 4: R31C score_once (includes ranking)
        try:
            score_result = r31c.score_once(
                observer=self._observer,
                reader=self._pcm_reader,
                pcm=pcm_path,
                p=comparison_plan,
                r=r31c_row,
            )
        except (ValueError, KeyError, TypeError) as exc:
            row.status = "SCORE_ONCE_FAILED"
            row.detail = str(exc)
            audit.bump("SCORE_ONCE_FAILED")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"SCORE_ONCE_FAILED: {exc}",
                )
            )
            return None

        if score_result["status"] != "PROPOSAL_REVIEW_ONLY":
            row.status = score_result["status"]
            row.detail = score_result.get("automatic_action", "")
            audit.bump(f"SCORE_{score_result['status']}")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason=f"SCORE_{score_result['status']}",
                    ranking_status=score_result["status"],
                )
            )
            return None

        row.comparison = score_result
        proposal = score_result.get("proposal")
        if proposal is None:
            row.status = "NO_PROPOSAL"
            audit.bump("NO_PROPOSAL")
            return None

        row.proposal = proposal

        # Step 5: R32A extension_allowed filter
        r32a = self._frozen.round32a()
        if not r32a.extension_allowed(proposal):
            row.status = "VETO_NOT_INDEPENDENT_EXTENSION"
            row.detail = "Proposal is not an independent one-sided extension"
            audit.bump("VETO_NOT_EXTENSION")
            audit.records.append(
                _AuditRecord(
                    item_id=row.item_id,
                    index=row.subtitle.index,
                    outcome="KEEP_ORIGINAL",
                    reason="VETO_NOT_EXTENSION",
                )
            )
            return None

        row.status = "ACCEPTED_PENDING_BATCH"

        # Record for batch conflict check
        return {
            "recording": row.recording,
            "item_id": row.item_id,
            "proposal": proposal,
        }

    def _apply_proposal(
        self,
        row: _Row,
        wrapper: dict[str, Any],
        document: Document,
        audit: _RunAudit,
    ) -> tuple[int, Subtitle] | None:
        """Apply accepted proposal; returns (sub_idx, new_sub) or None.

        Fix 3: unwraps the batch wrapper ``{"recording","item_id","proposal"}``
        to get the inner proposal dict with "new"/"old"/"direction".
        Fix 6: never mutates the frozen Document; returns (index, new_sub).
        Fix 7: one-sided extension preserves the untouched side's timestamps
        exactly (no re-quantization).
        """
        from jp_learning_platform.domain.models import TimeRange

        # Fix 3: unwrap the batch wrapper
        proposal = wrapper.get("proposal", wrapper)
        if proposal is None or "new" not in proposal:
            logger.warning("Invalid proposal wrapper for %s", row.item_id)
            return None

        new_range = proposal["new"]  # [start_sample, end_sample]
        old_range = proposal.get("old")  # [start_sample, end_sample]
        direction = proposal.get("direction", "UNKNOWN")

        # Fix 7: one-sided extension preserves untouched side exactly
        old_start_sec = row.subtitle.start_seconds
        old_end_sec = row.subtitle.end_seconds

        if direction == "HEAD_EXTEND":
            # Only start changes; end must be preserved exactly
            new_start_sec = _safe_int(new_range[0]) / _RATE
            new_end_sec = old_end_sec  # Preserve untouched side
        elif direction == "TAIL_EXTEND":
            # Only end changes; start must be preserved exactly
            new_start_sec = old_start_sec  # Preserve untouched side
            new_end_sec = _safe_int(new_range[1]) / _RATE
        else:
            # Unexpected direction (should not reach here after R32A filter)
            logger.warning(
                "Unexpected direction %s for %s; skipping", direction, row.item_id
            )
            return None

        # Find subtitle index
        sub_idx = None
        for idx, sub in enumerate(document.subtitles):
            if sub.index == row.subtitle.index:
                sub_idx = idx
                break

        if sub_idx is None:
            logger.warning(
                "Subtitle index %d not found in document", row.subtitle.index
            )
            return None

        old_sub = document.subtitles[sub_idx]
        new_time_range = TimeRange(
            start_seconds=new_start_sec,
            end_seconds=new_end_sec,
        )

        # Fix 6: create modified copy, never mutate frozen Document
        modified_sub = dataclasses.replace(old_sub, time_range=new_time_range)

        # Record in audit
        old_samples = row.plan["original_range_samples"] if row.plan else None
        new_samples = list(new_range)

        record = _AuditRecord(
            item_id=row.item_id,
            index=row.subtitle.index,
            kept_original=False,
            outcome="APPLIED",
            reason="Frozen ranker selected one-sided extension",
            old_samples=[_safe_int(x) for x in old_samples] if old_samples else None,
            new_samples=[_safe_int(x) for x in new_samples],
            evidence_status=row.evidence["status"] if row.evidence else None,
            candidates_generated=(
                len(row.evidence.get("candidates", [])) if row.evidence else None
            ),
            ranking_status=row.comparison["status"] if row.comparison else None,
            ranking_chosen=(
                row.comparison.get("proposal", {}).get("direction")
                if row.comparison
                else None
            ),
            ranking_reason=(
                row.comparison.get("ranking", {}).get("review_candidate")
                if row.comparison
                else None
            ),
            applied=True,
            proven_correct=False,  # Never mark auto-adjustment as human-confirmed
        )
        audit.records.append(record)

        logger.info(
            "Applied %s extension to subtitle %d: samples %s -> %s",
            direction,
            row.subtitle.index,
            old_samples,
            new_samples,
        )

        return (sub_idx, modified_sub)

    def _write_audit_report(self) -> None:
        """Write JSON audit report if path configured."""
        if self._audit_report_path is None:
            return

        report: dict[str, Any] = {
            "schema": "acoustic-boundary-extension-audit-v1",
            "generated_at": _utc_now(),
            "switch_state": "ENABLED",
            "frozen_module_shas": self._frozen_shas,
            "recordings": [],
        }

        for recording_name, audit in self._run_audits.items():
            rec_report: dict[str, Any] = {
                "recording": recording_name,
                "total_subtitles": len(audit.rows),
                "attempted": audit.attempted,
                "applied": audit.applied,
                "kept_original": audit.kept,
                "rejection_stats": audit.rejections,
                "model_load_count": audit.model_load_count,
                "pcm_decode_count": audit.pcm_decode_count,
                "records": [rec.as_dict() for rec in audit.records],
            }
            report["recordings"].append(rec_report)

        self._audit_report_path.parent.mkdir(parents=True, exist_ok=True)
        self._audit_report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info(
            "Wrote acoustic boundary extension audit report to %s",
            self._audit_report_path,
        )
