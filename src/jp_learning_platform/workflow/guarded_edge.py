"""Opt-in Japanese edge retry. Keep the original MFA batches and their context."""
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from .runtime import StageResult
from .whisperx_alignment_stage import WhisperXAlignmentStage
from .phonetic_subtitle_tail_stage import PhoneticSubtitleTailStage
from .subtitle_validator_stage import SubtitleValidatorStage


@dataclass(slots=True)
class PairedAligner(WhisperXAlignerAdapter):
    """Share the original model pass. A failed optional retry cannot replace it."""
    _proposal: tuple = field(default=(), init=False, repr=False)
    _reason: str = field(default="no proposal", init=False)

    def align(self, request):
        self._proposal = ()
        self._reason = "no proposal"
        return WhisperXAlignerAdapter.align(self, request)

    def _retry_split_words(self, source, groups, aligned, align_spans, *, audio=None):
        retry = WhisperXAlignerAdapter._retry_split_words
        baseline = retry(self, source, groups, aligned, align_spans, audio=audio)
        try:
            events = []
            candidate = WhisperXAlignerAdapter(
                self.device, self.language_code, edge_retry=True, diagnostics=events)
            proposed = retry(candidate, source, groups, aligned, align_spans, audio=audio)
            if proposed != baseline and any(reason == "accepted" for _, reason in events):
                self._proposal = proposed
        except Exception as error:
            self._reason = type(error).__name__
        return baseline

    def cache_fingerprint_identity(self):
        candidate = WhisperXAlignerAdapter(self.device, self.language_code, edge_retry=True)
        return candidate.cache_fingerprint_identity() + ':' + sha256(Path(__file__).read_bytes()).hexdigest()


def protect(before, baseline, revised, missing=()):
    """Allow only adjacent text redistribution across an unmodified inner gap."""
    old = before.subtitles
    final = baseline.subtitles
    new = revised.subtitles
    if not (before.source_path == baseline.source_path == revised.source_path
            and len(old) == len(new) == len(final) and before.segments == baseline.segments):
        raise ValueError("layout or source changed")
    changed = []
    for i, (a, b, c) in enumerate(zip(old, final, new)):
        if replace(b, time_range=a.time_range) != a or a.index != c.index:
            raise ValueError("baseline identity changed")
        if a != c:
            changed.append(i)
    if not changed or len(changed) % 2:
        raise ValueError("unpaired change")
    result = list(final)
    for i, j in zip(changed[::2], changed[1::2]):
        if j != i + 1 or any(k in missing for k in (i-1, i, j)):
            raise ValueError("unpaired change or missing MFA evidence")
        left, right = old[i], old[j]
        x, y = new[i], new[j]
        if (left.index + 1 != right.index or left.text == x.text or right.text == y.text
                or left.text + right.text != x.text + y.text
                or left.source_sentence_index != x.source_sentence_index
                or right.source_sentence_index != y.source_sentence_index
                or left.time_range.start_seconds != x.time_range.start_seconds
                or right.time_range.end_seconds != y.time_range.end_seconds
                or left != final[i] or right != final[j]):
            raise ValueError("unsafe redistribution")
        # The existing tail stage can edit gaps below 1.75 s. Never bypass it
        # for an eligible or shared inner boundary.
        for a, b in ((left, right), (x, y)):
            if b.time_range.start_seconds - a.time_range.end_seconds < 1.75:
                raise ValueError("inner gap needs MFA")
        result[i:j+1] = [x, y]
    if any(a.time_range.end_seconds > b.time_range.start_seconds
           for a, b in zip(result, result[1:])):
        raise ValueError("overlap")
    return replace(revised, subtitles=tuple(result)), changed


@dataclass
class _Trace:
    before: object = None
    missing: set = field(default_factory=set)


@dataclass(frozen=True)
class _ObservedTiming:
    stage: object
    _trace: _Trace

    @property
    def name(self):
        return self.stage.name

    def run(self, context):
        if not self.stage.repair_shared_boundary:
            self._trace.before = context.document
            self._trace.missing.clear()
        result = self.stage.run(context)
        self._trace.missing.update(result.data.get("missing_windows", ()))
        return result


@dataclass(frozen=True)
class GuardedEdgeStage:
    paired: PairedAligner
    prefix: tuple
    validator: SubtitleValidatorStage
    _trace: _Trace
    name: str = "guarded-edge-retry"

    def run(self, context):
        def fallback(reason):
            return StageResult(self.name, context, {"applied": False, "reason": reason})

        if not self.paired._proposal:
            return fallback(self.paired._reason)
        try:
            with TemporaryDirectory(dir=context.working_directory) as temp:
                trial = replace(context, working_directory=Path(temp), document=replace(
                    context.document, segments=self.paired._proposal, subtitles=()))
                for stage in self.prefix:
                    trial = stage.run(trial).context
                document, changed = protect(self._trace.before, context.document,
                                            trial.document, self._trace.missing)
                accepted = replace(context, document=document)
                self.validator.run(accepted)
        except Exception as error:
            return fallback(str(error) if type(error) is ValueError else type(error).__name__)
        return StageResult(self.name, accepted, {"applied": True, "positions": changed})


def install_guard(stages, runner):
    if (type(runner.aligner) is not WhisperXAlignerAdapter
            or runner.aligner.language_code != 'ja' or runner.aligner.edge_retry
            or runner.repairer or runner.automatic_subtitle_onset
            or runner.reviewed_subtitle_timing_json is not None
            or runner.experimental_acoustic_boundary_extension
            or not (runner.phonetic_subtitle_tail and runner.phonetic_shared_boundary)
            or not isinstance(stages[-1], SubtitleValidatorStage)
            or getattr(runner.homophone_resolver, "apply_automatically", False)):
        raise ValueError("unsupported guarded edge configuration")
    aligned = next(i for i, s in enumerate(stages) if isinstance(s, WhisperXAlignmentStage))
    first = next(i for i, s in enumerate(stages) if isinstance(s, PhoneticSubtitleTailStage))
    paired = PairedAligner(runner.aligner.device, runner.aligner.language_code)
    stages[aligned] = WhisperXAlignmentStage(paired)
    trace = _Trace()
    # Review-only stages cannot change the transcript and should emit once.
    prefix = tuple(s for s in stages[aligned+1:first] if type(s).__name__ not in
                   {'TranscriptOmissionShadowStage', 'HomophoneResolutionStage'})
    for i in range(first, len(stages)-1):
        stages[i] = _ObservedTiming(stages[i], trace)
    stages.insert(-1, GuardedEdgeStage(paired, prefix, stages[-1], trace))
    return stages
