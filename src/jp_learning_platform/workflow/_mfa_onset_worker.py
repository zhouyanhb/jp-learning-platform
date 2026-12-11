"""Serve isolated MFA alignments from a pristine, preloaded parent interpreter.

Executed with the Python interpreter belonging to the local MFA installation.
The parent imports MFA and preloads the model arguments once, then answers
requests on stdin: one JSON list of jobs per line, one reply line per request
(``MFA-ONSET\tREADY`` after start, then ``MFA-ONSET\tDONE`` or
``MFA-ONSET\tFAIL <message>``). Each job still runs in a freshly forked child,
so MFA and native-library state cannot carry over from an earlier alignment.
Only the parent holds reusable model templates.
Passing a job-list JSON filename keeps the one-shot diagnostic entry point.
"""
from contextlib import contextmanager
import time
import resource
import cProfile
import pstats
import functools
import json
import multiprocessing
import multiprocessing.connection
import os
from pathlib import Path
import shutil
import sys


def _preload_models():
    from montreal_forced_aligner.command_line import utils
    from montreal_forced_aligner.command_line.mfa import mfa_cli

    utils.validate_model_arg = functools.lru_cache(maxsize=None)(utils.validate_model_arg)
    for kind in ("dictionary", "acoustic", "g2p"):
        utils.validate_model_arg("japanese_mfa", kind)
    return mfa_cli


@contextmanager
def _profile_alignment(report):
    """Time original MFA methods without changing their arguments or return values.

    Exclusive seconds subtract nested instrumented calls; inclusive seconds must
    not be summed. Missing hooks are explicit for other MFA versions.
    """
    from montreal_forced_aligner.alignment import PretrainedAligner

    names = ("setup", "setup_acoustic_model", "initialize_database", "load_corpus",
             "dictionary_setup", "normalize_text", "write_lexicon_information",
             "generate_features", "align", "analyze_alignments", "export_files")
    stack, originals = [], {}
    report.update(methods={}, unavailable_methods=[], timing_basis="wall_clock",
                  note="Inclusive times overlap; sum exclusive times only. Parallel jobs overlap too.")

    def wrap(name, original):
        @functools.wraps(original)
        def measured(*args, **kwargs):
            frame = [time.perf_counter(), 0.0]
            stack.append(frame)
            try:
                return original(*args, **kwargs)
            finally:
                elapsed = time.perf_counter() - frame[0]
                stack.pop()
                if stack:
                    stack[-1][1] += elapsed
                row = report["methods"].setdefault(name, dict(calls=0, inclusive_seconds=0., exclusive_seconds=0.))
                row["calls"] += 1
                row["inclusive_seconds"] += elapsed
                row["exclusive_seconds"] += max(0., elapsed - frame[1])
        return measured

    try:
        for name in names:
            original = getattr(PretrainedAligner, name, None)
            if original is None:
                report["unavailable_methods"].append(name)
                continue
            originals[name] = (name in PretrainedAligner.__dict__, original)
            setattr(PretrainedAligner, name, wrap(name, original))
        yield
    finally:
        for name, (owned, original) in originals.items():
            if owned:
                setattr(PretrainedAligner, name, original)
            else:
                delattr(PretrainedAligner, name)


def _cpu_snapshot():
    own = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime, children.ru_utime + children.ru_stime


def _cpu_delta(before):
    after = _cpu_snapshot()
    return tuple(max(0., end - start) for start, end in zip(before, after))


def _run_job(job, model_root, cli):
    temporary = Path(job["temporary"])
    temporary.mkdir(parents=True)
    local_root = temporary / "model-root"
    local_root.mkdir()
    config = model_root / "global_config.yaml"
    if config.is_file():
        shutil.copyfile(config, local_root / config.name)
    os.environ["MFA_ROOT_DIR"] = str(local_root)
    with (temporary / "worker.log").open("w", encoding="utf-8") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        profile = {}
        started = time.perf_counter()
        cpu_before = _cpu_snapshot()
        function_profile = cProfile.Profile() if os.environ.get("JP_MFA_ONSET_PROFILE") == "1" else None
        profile["cprofile_enabled"] = function_profile is not None
        from contextlib import nullcontext
        try:
            import montreal_forced_aligner.alignment
            profiling = _profile_alignment(profile)
        except ImportError:
            profile["unavailable_reason"] = "alignment module unavailable"
            profiling = nullcontext()
        try:
            with profiling:
                if function_profile is not None:
                    function_profile.enable()
                cli.main(args=[
                    "align", job["corpus"], "japanese_mfa", "japanese_mfa", job["output"],
                    "--g2p_model_path", "japanese_mfa", "--output_format", "json",
                    "--temporary_directory", str(temporary / "alignment"), "--num_jobs", "1",
                    "--no_use_mp", "--no_tokenization", "--single_speaker", "--clean",
                ], standalone_mode=False)
            profile["status"] = "succeeded"
        except BaseException as error:
            profile["status"] = "failed"
            profile["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            # Diagnostics are best effort: never replace an alignment failure.
            if function_profile is not None:
                function_profile.disable()
            profile["total_seconds"] = time.perf_counter() - started
            own_cpu, child_cpu = _cpu_delta(cpu_before)
            profile["self_cpu_seconds"] = own_cpu
            profile["children_cpu_seconds"] = child_cpu
            profile["cpu_scope"] = "process CPU delta; children are reaped subprocesses only"
            profile["job_id"] = Path(job["corpus"]).parent.name
            try:
                if function_profile is not None:
                    function_profile.dump_stats(str(temporary / "profile.pstats"))
                    with (temporary / "profile-top.txt").open("w", encoding="utf-8") as handle:
                        pstats.Stats(function_profile, stream=handle).sort_stats("cumulative").print_stats(60)
            except Exception as error:
                profile["profile_write_error"] = str(error)
            try:
                (temporary / "timing.json").write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
            except Exception as error:
                print(f"MFA diagnostic write failed: {error}", file=sys.stderr)



CONCURRENCY_VARIABLE = "JP_MFA_ONSET_CONCURRENCY"
DEFAULT_CONCURRENCY = 2
MAX_CONCURRENCY = 16


def _validated_concurrency(value, source):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_CONCURRENCY:
        raise ValueError(f"{source} must be an integer from 1 to {MAX_CONCURRENCY}, got {value!r}")
    return value


def concurrency_from(environ=None):
    """Alignment children running at once: JP_MFA_ONSET_CONCURRENCY, default 2, accepted range 1-16."""
    raw = (os.environ if environ is None else environ).get(CONCURRENCY_VARIABLE)
    if raw is None or raw == "":
        return DEFAULT_CONCURRENCY
    try:
        value = int(raw)
    except ValueError:
        value = raw                      # not an integer: the shared check rejects it
    return _validated_concurrency(value, CONCURRENCY_VARIABLE)


def _reap(running):
    """Wait until at least one child has finished, drop the finished ones, fail on a bad exit status."""
    ready = multiprocessing.connection.wait([process.sentinel for process in running])
    for process in list(running):
        if process.sentinel in ready:
            process.join()
            running.remove(process)
            if process.exitcode:
                raise RuntimeError(f"MFA isolated check failed with status {process.exitcode}")


def _run_jobs(jobs, model_root, cli, concurrency=None):
    limit = concurrency_from() if concurrency is None else _validated_concurrency(concurrency, "concurrency")
    context = multiprocessing.get_context("fork")
    running = []
    try:
        for job in jobs:
            while len(running) >= limit:
                _reap(running)
            process = context.Process(target=_run_job, args=(job, model_root, cli))
            process.start()
            running.append(process)
        while running:
            _reap(running)
    finally:
        for process in running:
            if process.is_alive():
                process.terminate()
            process.join()


PREFIX = "MFA-ONSET\t"


def serve(model_root, cli, requests, reply):
    reply.write(PREFIX + "READY\n")
    reply.flush()
    for line in requests:
        if not line.strip():
            continue
        try:
            _run_jobs(json.loads(line), model_root, cli)
            message = "DONE"
        except Exception as error:
            message = "FAIL " + " ".join(str(error).split())
        reply.write(PREFIX + message + "\n")
        reply.flush()


def main():
    # Preserve the one-shot entry point used by diagnostic scripts.
    if len(sys.argv) > 1:
        jobs = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        if jobs:
            model_root = Path(os.environ.get("MFA_ROOT_DIR") or "~/Documents/MFA").expanduser()
            _run_jobs(jobs, model_root, _preload_models())
        return
    model_root = Path(os.environ.get("MFA_ROOT_DIR") or "~/Documents/MFA").expanduser()
    # Keep stdout for the protocol; anything MFA prints at import time goes to stderr.
    reply = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    cli = _preload_models()
    serve(model_root, cli, sys.stdin, reply)


if __name__ == "__main__":
    main()
