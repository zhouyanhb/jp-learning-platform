"""Estimate earlier playback starts using paired local Japanese phoneme alignment."""
from dataclasses import dataclass, replace
import json
import hashlib
import math
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import time
from tempfile import TemporaryDirectory, mkdtemp

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage
from jp_learning_platform.workflow.runtime import StageResult


MFA_PYTHON_HASH_SEED = "0"


CONCURRENCY_VARIABLE = "JP_MFA_ONSET_CONCURRENCY"


def _mfa_concurrency():
    raw = os.environ.get(CONCURRENCY_VARIABLE)
    if raw is None or raw == "":
        return 2
    try:
        value = int(raw)
    except ValueError:
        value = raw
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 16:
        raise ValueError(f"{CONCURRENCY_VARIABLE} must be an integer from 1 to 16, got {raw!r}")
    return value


def check_automatic_subtitle_onset_dependencies() -> str:
    executable = shutil.which("mfa")
    if executable is None:
        raise RuntimeError("Automatic subtitle onset requires mfa on PATH.")
    root = Path(os.environ.get("MFA_ROOT_DIR") or "~/Documents/MFA").expanduser()
    models = root / "pretrained_models"
    missing = [str(models / file) for file in (
        "acoustic/japanese_mfa.zip", "dictionary/japanese_mfa.dict", "g2p/japanese_mfa.zip"
    ) if not (models / file).is_file()]
    if missing:
        raise RuntimeError("Automatic subtitle onset is missing local MFA models:\n" + "\n".join(missing))
    return executable


_PREFIX = "MFA-ONSET\t"
_START_TIMEOUT_SECONDS = 600.0


class _MfaSession:
    """One preloaded MFA worker serving the batch and the singleton alignments.

    Falls back to a plain ``mfa align`` per job when the worker cannot be used
    (non-POSIX, no usable interpreter beside the mfa executable, failure or timeout
    while starting). The worker runs in its own process group so that it and any
    alignment children are removed together on exit or interruption.
    """

    def __init__(self, executable, root, start_timeout=_START_TIMEOUT_SECONDS):
        self.executable = executable
        self.root = Path(root)
        self.start_timeout = start_timeout
        self.process = None
        self.stderr = None
        self.fallback_reason = None
        self.timing = {}
        self.job_profiles = []
        self.diagnostic_directory = None
        self.diagnostic_errors = []
        self.alignment_error = None
        self._buffer = b""

    def __enter__(self):
        started = time.perf_counter()
        try:
            self._start()
        except BaseException:
            self._stop(kill=True)
            raise
        self.timing["worker_start"] = round(time.perf_counter() - started, 3)
        return self

    def __exit__(self, kind, *_):
        self._stop(kill=kind is not None)

    @property
    def mode(self):
        return "fallback" if self.fallback_reason else "worker"

    def _start(self):
        python = Path(self.executable).resolve().with_name("python")
        if os.name != "posix":
            self.fallback_reason = "not posix"
            return
        if not python.is_file():
            self.fallback_reason = "no python beside mfa"
            return
        worker = Path(__file__).with_name("_mfa_onset_worker.py")
        try:
            self.stderr = (self.root / "worker-stderr.log").open("w+", encoding="utf-8")
            self.process = subprocess.Popen(
                [str(python), str(worker)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self.stderr, start_new_session=True,
                env={**os.environ, "PYTHONHASHSEED": MFA_PYTHON_HASH_SEED},
            )
        except OSError as error:
            self._stop(kill=True)
            self.fallback_reason = f"worker failed to start: {error}"
            return
        if self._reply(self.start_timeout) != "READY":
            reason = "timed out" if self.process.poll() is None else "exited"
            self.fallback_reason = f"worker failed to start ({reason}): " + self._stderr_tail()
            self._stop(kill=True)

    def align(self, jobs, label):
        if not jobs:
            return
        try:
            return self._align_impl(jobs, label)
        except BaseException as error:
            self.alignment_error = f"{type(error).__name__}: {error}"
            self._stop(kill=True)
            raise
        finally:
            # Includes failed and interrupted tasks before TemporaryDirectory cleanup.
            self._collect_diagnostics(jobs, label)

    def _collect_diagnostics(self, jobs, label):
        try:
            keep = os.environ.get("JP_MFA_ONSET_DIAGNOSTICS")
            if keep and self.diagnostic_directory is None:
                parent = Path(keep)
                parent.mkdir(parents=True, exist_ok=True)
                self.diagnostic_directory = mkdtemp(prefix="onset-", dir=parent)
            for index, job in enumerate(jobs):
                temporary = Path(job["temporary"])
                path = temporary / "timing.json"
                profile = (json.loads(path.read_text(encoding="utf-8")) if path.is_file()
                           else {"status": "unavailable", "reason": "no task timing; failed, interrupted, unstarted or CLI fallback"})
                row = dict(label=label, corpus_id=Path(job["corpus"]).parent.name, profile=profile)
                self.job_profiles.append(row)
                if self.diagnostic_directory is not None:
                    # A unique session and task directory prevents cross-recording overwrite.
                    target = Path(mkdtemp(prefix=f"job-{index}-", dir=self.diagnostic_directory))
                    (target / "job.json").write_text(json.dumps(dict(job=job, report=row)), encoding="utf-8")
                    if temporary.is_dir():
                        for source in temporary.rglob("*"):
                            if source.is_file() and (source.suffix == ".log" or source.name in
                                                     ("timing.json", "profile.pstats", "profile-top.txt")):
                                dest = target / source.relative_to(temporary)
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copyfile(source, dest)
            if self.diagnostic_directory:
                destination = Path(self.diagnostic_directory)
                (destination / "session.json").write_text(json.dumps(dict(
                    error=self.alignment_error, mode=self.mode, profiles=self.job_profiles,
                    diagnostic_errors=self.diagnostic_errors)), encoding="utf-8")
                stderr_log = self.root / "worker-stderr.log"
                if stderr_log.is_file():
                    shutil.copyfile(stderr_log, destination / "worker-stderr.log")
                print(f"MFA onset diagnostics: {self.diagnostic_directory}", file=sys.stderr)
        except Exception as error:
            self.diagnostic_errors.append(str(error))
            print(f"MFA onset diagnostic collection failed: {error}", file=sys.stderr)

    def _align_impl(self, jobs, label):
        if not jobs:
            return
        started = time.perf_counter()
        if self.process is None:
            for job in jobs:
                AutomaticSubtitleOnsetStage._align(
                    self.executable, Path(job["corpus"]), Path(job["output"]), Path(job["temporary"]),
                )
        else:
            try:
                self.process.stdin.write((json.dumps(jobs) + "\n").encode("utf-8"))
                self.process.stdin.flush()
                reply = self._reply(None)      # a job may legitimately run for a long time
            except OSError:
                reply = None
            if reply != "DONE":
                logs = []
                for job in jobs:
                    log = Path(job["temporary"]) / "worker.log"
                    if log.is_file():
                        logs.append(log.read_text(encoding="utf-8", errors="replace")[-4000:])
                tail = self._stderr_tail()
                self._stop(kill=True)
                raise RuntimeError(
                    "MFA isolated onset alignment failed:\n" + (reply or "worker exited") + "\n"
                    + tail + "\n".join(logs)
                )
        self.timing[label] = round(time.perf_counter() - started, 3)

    def _reply(self, timeout):
        """Next protocol line, or None on EOF or timeout (``timeout=None`` waits indefinitely)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        fd = self.process.stdout.fileno()
        while True:
            while b"\n" in self._buffer:
                line, self._buffer = self._buffer.split(b"\n", 1)
                text = line.decode("utf-8", errors="replace")
                if text.startswith(_PREFIX):
                    return text[len(_PREFIX):]
            wait = None if deadline is None else deadline - time.monotonic()
            if wait is not None and wait <= 0:
                return None
            if not select.select([fd], [], [], wait)[0]:
                return None
            chunk = os.read(fd, 65536)
            if not chunk:
                return None
            self._buffer += chunk

    def _stderr_tail(self):
        if self.stderr is None or self.stderr.closed:
            return ""
        self.stderr.flush()
        self.stderr.seek(0)
        return self.stderr.read()[-4000:]

    def _stop(self, kill):
        process, self.process = self.process, None
        if process is not None:
            try:
                if not kill:
                    try:
                        process.stdin.close()
                        process.wait(timeout=30)
                    except (OSError, subprocess.TimeoutExpired):
                        kill = True
            finally:
                # The group holds the worker and every forked alignment child.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                process.wait()
                for stream in (process.stdin, process.stdout):
                    if stream is not None:
                        stream.close()
        if self.stderr is not None:
            self.stderr.close()
            self.stderr = None


@dataclass(frozen=True)
class AutomaticSubtitleOnsetStage:
    reviewed_timing: ReviewedSubtitleTimingStage | None = None
    name: str = "automatic-subtitle-onset"

    def run(self, context):
        concurrency = _mfa_concurrency()
        document = context.document
        subtitles = list(document.subtitles)
        protected = (self.reviewed_timing.protected_cue_positions(document)
                     if self.reviewed_timing is not None else set())
        pairs = [
            (i, left, right) for i, (left, right) in enumerate(zip(subtitles, subtitles[1:]), 1)
            if right.index == left.index + 1 and i - 1 not in protected and i not in protected
            and right.time_range.start_seconds - left.time_range.end_seconds >= .199999
        ]
        decisions = []
        if not pairs:
            return StageResult(self.name, context, {"decisions": decisions, "pairs": 0,
                                                     "mfa_python_hash_seed": MFA_PYTHON_HASH_SEED})
        executable = check_automatic_subtitle_onset_dependencies()

        from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer

        analyzer = SudachiMorphologicalAnalyzer()
        with TemporaryDirectory(prefix="jp-subtitle-onset-") as temporary:
            root = Path(temporary)
            corpus = root / "corpus"
            corpus.mkdir()
            pending = {}
            session = None
            for i, left, right in pairs:
                tokens = [
                    [m.surface for m in analyzer.analyze(cue.text)
                     if m.surface.strip() and m.part_of_speech[0] not in ("補助記号", "空白")]
                    for cue in (left, right)
                ]
                if not all(tokens):
                    continue
                origin = round(max(0., left.time_range.start_seconds - .35), 6)
                stop = round(right.time_range.end_seconds + .35, 6)
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "error", "-n", "-ss", str(origin),
                     "-i", str(document.source_path), "-t", str(stop - origin),
                     "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(corpus / f"{i}.wav")],
                    check=True, capture_output=True,
                )
                (corpus / f"{i}.lab").write_text(" ".join(tokens[0] + tokens[1]) + "\n", encoding="utf-8")
                pending[i] = (origin, *tokens)
            if pending:
                with _MfaSession(executable, root) as session:
                    output = root / "aligned"
                    session.align([dict(corpus=str(corpus), output=str(output), temporary=str(root / "mfa"))], "batch")
                    checks = {}
                    jobs = []
                    for i, (origin, left_tokens, right_tokens) in pending.items():
                        aligned = output / f"{i}.json"
                        if not aligned.is_file():
                            continue
                        onset = self._onset(json.loads(aligned.read_text(encoding="utf-8")), left_tokens, right_tokens)
                        if onset is None:
                            continue
                        revised = round(origin + onset, 6)
                        right = subtitles[i]
                        old = right.time_range.start_seconds
                        previous_end = subtitles[i - 1].time_range.end_seconds
                        if not self._eligible(revised, old, previous_end):
                            continue
                        batch_start = revised
                        singleton_root = root / f"singleton-{i}"
                        singleton_corpus = singleton_root / "corpus"
                        singleton_corpus.mkdir(parents=True)
                        for suffix in (".wav", ".lab"):
                            source = corpus / f"{i}{suffix}"
                            shutil.copyfile(source, singleton_corpus / source.name)
                        singleton_output = singleton_root / "aligned"
                        jobs.append(dict(corpus=str(singleton_corpus), output=str(singleton_output),
                                         temporary=str(singleton_root / "mfa")))
                        checks[i] = (batch_start, singleton_output)

                    session.align(jobs, "singletons")
                    for i, (batch_start, singleton_output) in checks.items():
                        origin, left_tokens, right_tokens = pending[i]
                        right = subtitles[i]
                        old = right.time_range.start_seconds
                        previous_end = subtitles[i - 1].time_range.end_seconds
                        singleton_file = singleton_output / f"{i}.json"
                        if not singleton_file.is_file():
                            continue
                        singleton_onset = self._onset(
                            json.loads(singleton_file.read_text(encoding="utf-8")), left_tokens, right_tokens,
                        )
                        if singleton_onset is None:
                            continue
                        singleton_start = round(origin + singleton_onset, 6)
                        if not self._eligible(singleton_start, old, previous_end):
                            continue
                        revised = max(batch_start, singleton_start)
                        advance_ms = round((old - revised) * 1000)
                        if any(j != i and revised < cue.time_range.end_seconds
                               and old > cue.time_range.start_seconds for j, cue in enumerate(subtitles)):
                            continue
                        subtitles[i] = replace(right, time_range=TimeRange(revised, right.time_range.end_seconds))
                        decisions.append(dict(subtitle_index=right.index, original_start_seconds=old,
                                              revised_start_seconds=revised, advance_ms=advance_ms,
                                              batch_start_seconds=batch_start, singleton_start_seconds=singleton_start))
        data = {"decisions": decisions, "pairs": len(pairs), "submitted": len(pending),
                "mfa_python_hash_seed": MFA_PYTHON_HASH_SEED}
        if session is not None:
            data["mfa"] = dict(mode=session.mode, fallback_reason=session.fallback_reason,
                               concurrency=concurrency, timing_seconds=session.timing, job_profiles=session.job_profiles,
                               diagnostic_directory=session.diagnostic_directory,
                               diagnostic_errors=session.diagnostic_errors)
        return StageResult(
            self.name, replace(context, document=replace(document, subtitles=tuple(subtitles))), data,
        )

    def cache_fingerprint_identity(self):
        # Both files shape the alignment path (the session class lives in this module).
        worker = Path(__file__).with_name("_mfa_onset_worker.py")
        return {"worker_sha256": hashlib.sha256(worker.read_bytes()).hexdigest(),
                "stage_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "mfa_python_hash_seed": MFA_PYTHON_HASH_SEED,
                "concurrency": _mfa_concurrency()}

    @staticmethod
    def _eligible(start, original, previous_end):
        return (100 <= round((original - start) * 1000) <= 450
                and round((start - previous_end) * 1000) >= 100)

    @staticmethod
    def _align(executable, corpus, output, temporary):
        command = [
            executable, "align", str(corpus), "japanese_mfa", "japanese_mfa", str(output),
            "--g2p_model_path", "japanese_mfa", "--output_format", "json",
            "--temporary_directory", str(temporary), "--num_jobs", "1",
            "--no_use_mp", "--no_tokenization", "--single_speaker", "--clean",
        ]
        result = subprocess.run(command, capture_output=True, text=True,
                                env={**os.environ, "PYTHONHASHSEED": MFA_PYTHON_HASH_SEED})
        if result.returncode:
            raise RuntimeError(f"MFA subtitle onset alignment failed:\n{result.stderr or result.stdout}")

    @staticmethod
    def _onset(payload, left_tokens, right_tokens):
        tiers = payload.get("tiers", {})
        words = [entry for entry in tiers.get("words", {}).get("entries", []) if entry[2]]
        if [w[2] for w in words] != left_tokens + right_tokens:
            return None
        start, end, _ = words[len(left_tokens)]
        for lo, hi, label in tiers.get("phones", {}).get("entries", []):
            if not label or lo < start - 1e-5 or hi > end + 1e-5:
                continue
            if label.partition("_")[0] in {"spn", "sil", "<unk>"} or not math.isfinite(lo):
                return None
            return lo
        return None
