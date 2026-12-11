import json
import multiprocessing
import os
from pathlib import Path
import time
import sys
from types import SimpleNamespace

import pytest

from jp_learning_platform.workflow import _mfa_onset_worker as worker
from jp_learning_platform.workflow import automatic_subtitle_onset_stage as onset


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_each_alignment_inherits_pristine_parent_and_concurrency_is_bounded(tmp_path, monkeypatch):
    state = []
    context = multiprocessing.get_context("fork")
    active = context.Value("i", 0)
    maximum = context.Value("i", 0)

    def run(job, model_root, cli):
        state.append(job["id"])
        with active.get_lock():
            active.value += 1
            maximum.value = max(maximum.value, active.value)
        Path(job["result"]).write_text(json.dumps({"state": state, "pid": os.getpid()}))
        time.sleep(.03)
        with active.get_lock():
            active.value -= 1

    monkeypatch.setattr(worker, "_run_job", run)
    jobs = [dict(id=i, result=str(tmp_path / f"{i}.json")) for i in range(4)]
    worker._run_jobs(jobs, tmp_path, None)
    results = [json.loads(Path(job["result"]).read_text()) for job in jobs]
    assert [r["state"] for r in results] == [[i] for i in range(4)]
    assert len({r["pid"] for r in results}) == 4
    assert maximum.value <= 2
    assert state == []


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_worker_failure_stops_batch(tmp_path, monkeypatch):
    def fail(job, model_root, cli):
        raise RuntimeError("alignment failed")

    monkeypatch.setattr(worker, "_run_job", fail)
    with pytest.raises(RuntimeError, match="isolated check failed"):
        worker._run_jobs([{"id": 1}, {"id": 2}, {"id": 3}], tmp_path, None)


def _fake_mfa(tmp_path, monkeypatch, cli_body="pass", preload_body="pass"):
    """Install a fake montreal_forced_aligner package and a python/mfa pair beside each other."""
    package = tmp_path / "fake" / "montreal_forced_aligner" / "command_line"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").write_text("")
    (package / "__init__.py").write_text("")
    (package / "utils.py").write_text(
        "import os\n"
        "def validate_model_arg(name, kind):\n"
        "    with open(os.environ['FAKE_MFA_LOG'], 'a') as f: f.write('preload %d %s\\n' % (os.getpid(), os.environ.get('PYTHONHASHSEED')))\n"
        f"    {preload_body}\n"
    )
    (package / "mfa.py").write_text(
        "import os, json\n"
        "class Cli:\n"
        "    def main(self, args, standalone_mode):\n"
        "        with open(os.environ['FAKE_MFA_LOG'], 'a') as f: f.write('job %d %d\\n' % (os.getppid(), os.getpid()))\n"
        f"        {cli_body}\n"
        "        os.makedirs(args[4], exist_ok=True)\n"
        "        open(os.path.join(args[4], '1.json'), 'w').write(json.dumps({'corpus': args[1]}))\n"
        "mfa_cli = Cli()\n"
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    executable = bindir / "mfa"
    executable.touch()
    (bindir / "python").symlink_to(sys.executable)
    log = tmp_path / "fake.log"
    monkeypatch.setenv("FAKE_MFA_LOG", str(log))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake"))
    monkeypatch.setenv("MFA_ROOT_DIR", str(tmp_path / "root"))
    return str(executable), log


def _job(tmp_path, name):
    return dict(corpus=str(tmp_path / name / "corpus"), output=str(tmp_path / name / "out"),
                temporary=str(tmp_path / name / "mfa"))


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_batch_and_singletons_share_one_preloaded_worker_with_fresh_children(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONHASHSEED", "731")
    executable, log = _fake_mfa(tmp_path, monkeypatch)
    launches = []
    real_popen = onset.subprocess.Popen
    monkeypatch.setattr(onset.subprocess, "Popen", lambda *a, **kw: launches.append(a[0]) or real_popen(*a, **kw))
    monkeypatch.setattr(onset.subprocess, "run", lambda *a, **kw: pytest.fail("plain mfa must not run"))
    with onset._MfaSession(executable, tmp_path) as session:
        assert session.mode == "worker"
        session.align([_job(tmp_path, "batch")], "batch")
        session.align([_job(tmp_path, "a")], "singletons")      # a single job still uses the worker
        session.align([_job(tmp_path, "b"), _job(tmp_path, "c")], "again")
    assert len(launches) == 1
    lines = [line.split() for line in log.read_text().splitlines()]
    preloads = [l for l in lines if l[0] == "preload"]
    jobs = [l for l in lines if l[0] == "job"]
    assert len(preloads) == 3 and len({l[1] for l in preloads}) == 1          # one parent, three kinds
    assert len(jobs) == 4 and len({l[2] for l in jobs}) == 4                  # a new child per job
    assert {l[1] for l in jobs} == {preloads[0][1]}                           # all forked from that parent
    assert {line[2] for line in preloads} == {"0"}
    assert os.environ["PYTHONHASHSEED"] == "731"
    for name in ("batch", "a", "b", "c"):
        assert (tmp_path / name / "out" / "1.json").is_file()
    assert len(session.job_profiles) == 4
    assert all(row["profile"]["status"] == "succeeded" for row in session.job_profiles)
    assert all(row["profile"]["total_seconds"] >= 0 for row in session.job_profiles)
    assert set(session.timing) == {"worker_start", "batch", "singletons", "again"}


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_failed_job_reports_worker_message_and_log(tmp_path, monkeypatch):
    executable, _ = _fake_mfa(tmp_path, monkeypatch, cli_body="raise RuntimeError('model exploded')")
    with onset._MfaSession(executable, tmp_path) as session:
        with pytest.raises(RuntimeError, match="isolated onset alignment failed"):
            session.align([_job(tmp_path, "x")], "batch")


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_worker_that_cannot_start_falls_back_to_plain_mfa_per_job(tmp_path, monkeypatch):
    executable, _ = _fake_mfa(tmp_path, monkeypatch, preload_body="raise ImportError('no models')")
    commands = []
    monkeypatch.setattr(onset.subprocess, "run", lambda command, **kw:
                        commands.append(command) or SimpleNamespace(returncode=0))
    with onset._MfaSession(executable, tmp_path) as session:
        assert session.mode == "fallback" and "failed to start" in session.fallback_reason
        session.align([_job(tmp_path, "a"), _job(tmp_path, "b")], "singletons")
    assert [c[0] for c in commands] == [executable, executable]


def test_missing_interpreter_or_non_posix_uses_plain_mfa(tmp_path, monkeypatch):
    executable = tmp_path / "mfa"
    executable.touch()
    commands = []
    monkeypatch.setattr(onset.subprocess, "run", lambda command, **kw:
                        commands.append(command) or SimpleNamespace(returncode=0))
    with onset._MfaSession(str(executable), tmp_path) as session:
        assert session.fallback_reason == "no python beside mfa"
        session.align([_job(tmp_path, "a")], "batch")
    (tmp_path / "python").touch()
    monkeypatch.setattr(onset, "os", SimpleNamespace(name="nt", environ=os.environ))
    with onset._MfaSession(str(executable), tmp_path) as session:
        assert session.fallback_reason == "not posix"
    assert len(commands) == 1


def test_protocol_prefix_matches_between_stage_and_worker():
    assert onset._PREFIX == worker.PREFIX


def test_serve_replies_per_request_and_survives_a_failed_one(tmp_path, monkeypatch):
    import io
    calls = []

    def run_jobs(jobs, model_root, cli):
        calls.append(jobs)
        if jobs == "bad":
            raise RuntimeError("line one\nline two")

    monkeypatch.setattr(worker, "_run_jobs", run_jobs)
    reply = io.StringIO()
    worker.serve(tmp_path, None, io.StringIO('[1]\n\n"bad"\n[2]\n'), reply)
    assert reply.getvalue().splitlines() == [
        worker.PREFIX + "READY", worker.PREFIX + "DONE",
        worker.PREFIX + "FAIL line one line two", worker.PREFIX + "DONE",
    ]
    assert calls == [[1], "bad", [2]]


def test_worker_and_stage_sources_participate_in_cache_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(onset, "__file__", str(tmp_path / "stage.py"))
    worker_source = tmp_path / "_mfa_onset_worker.py"
    stage_source = tmp_path / "stage.py"
    worker_source.write_text("version one")
    stage_source.write_text("session one")
    before = onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
    worker_source.write_text("version two")
    after_worker = onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
    assert after_worker != before
    stage_source.write_text("session two")           # e.g. an edit to _MfaSession alone
    assert onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity() != after_worker


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_for(predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(.02)
    return False


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_unexecutable_interpreter_falls_back_and_closes_resources(tmp_path, monkeypatch):
    executable = tmp_path / "mfa"
    executable.touch()
    python = tmp_path / "python"
    python.write_text("not executable")
    python.chmod(0o644)
    commands = []
    monkeypatch.setattr(onset.subprocess, "run", lambda command, **kw:
                        commands.append(command) or SimpleNamespace(returncode=0))
    with onset._MfaSession(str(executable), tmp_path) as session:
        assert session.mode == "fallback" and "failed to start" in session.fallback_reason
        assert session.stderr is None and session.process is None
        session.align([_job(tmp_path, "a")], "batch")
    assert len(commands) == 1


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_start_wait_is_bounded_and_worker_is_removed(tmp_path, monkeypatch):
    executable, log = _fake_mfa(tmp_path, monkeypatch, preload_body="__import__('time').sleep(60)")
    monkeypatch.setattr(onset.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    started = time.monotonic()
    with onset._MfaSession(executable, tmp_path, start_timeout=.5) as session:
        assert session.mode == "fallback" and "timed out" in session.fallback_reason
        assert session.process is None and session.stderr is None
    assert time.monotonic() - started < 10
    pid = int(log.read_text().split()[1])
    assert _wait_for(lambda: not _alive(pid))


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_interruption_removes_worker_and_running_alignment_children(tmp_path, monkeypatch):
    import threading
    pids = tmp_path / "child.pid"
    executable, log = _fake_mfa(
        tmp_path, monkeypatch,
        cli_body=f"open({str(pids)!r}, 'w').write(str(os.getpid())); __import__('time').sleep(60)",
    )
    with pytest.raises(KeyboardInterrupt):
        with onset._MfaSession(executable, tmp_path) as session:
            thread = threading.Thread(
                target=lambda: pytest.raises(Exception, session.align, [_job(tmp_path, "slow")], "batch"),
                daemon=True)
            thread.start()
            assert _wait_for(pids.exists) and _wait_for(lambda: pids.read_text() != "")
            parent = int(next(l for l in log.read_text().splitlines() if l.startswith("preload")).split()[1])
            raise KeyboardInterrupt
    child = int(pids.read_text())
    assert _wait_for(lambda: not _alive(child)) and _wait_for(lambda: not _alive(parent))


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_failure_after_dispatch_raises_and_stops_worker(tmp_path, monkeypatch):
    executable, log = _fake_mfa(tmp_path, monkeypatch, cli_body="raise RuntimeError('boom')")
    with onset._MfaSession(executable, tmp_path) as session:
        with pytest.raises(RuntimeError, match="boom"):
            session.align([_job(tmp_path, "x")], "batch")
        assert session.process is None
    parent = int(next(l for l in log.read_text().splitlines() if l.startswith("preload")).split()[1])
    assert _wait_for(lambda: not _alive(parent))


def test_cli_alignment_pins_seed_without_changing_parent_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONHASHSEED", "731")
    monkeypatch.setenv("MFA_ROOT_DIR", str(tmp_path / "models"))
    calls = []

    def run(command, **kwargs):
        calls.append(kwargs["env"])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(onset.subprocess, "run", run)
    onset.AutomaticSubtitleOnsetStage._align("mfa", tmp_path, tmp_path / "out", tmp_path / "work")
    assert calls[0]["PYTHONHASHSEED"] == "0"
    assert calls[0]["MFA_ROOT_DIR"] == str(tmp_path / "models")
    assert os.environ["PYTHONHASHSEED"] == "731"


def test_hash_seed_participates_in_cache_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(onset, "__file__", str(tmp_path / "stage.py"))
    (tmp_path / "_mfa_onset_worker.py").write_text("worker")
    (tmp_path / "stage.py").write_text("stage")
    before = onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
    monkeypatch.setattr(onset, "MFA_PYTHON_HASH_SEED", "12")
    assert onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity() != before


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_worker_retains_one_shot_diagnostic_entry_point(tmp_path, monkeypatch):
    import subprocess

    _fake_mfa(tmp_path, monkeypatch)
    job = _job(tmp_path, "diagnostic")
    request = tmp_path / "jobs.json"
    request.write_text(json.dumps([job]))
    result = subprocess.run(
        [sys.executable, str(Path(worker.__file__)), str(request)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "MFA-ONSET" not in result.stdout
    assert (Path(job["output"]) / "1.json").is_file()


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_session_transmits_requests_larger_than_pipe_capacity(tmp_path, monkeypatch):
    executable, _ = _fake_mfa(tmp_path, monkeypatch)
    job = _job(tmp_path, "large")
    job["corpus"] = "corpus-" + "x" * 100000
    with onset._MfaSession(executable, tmp_path) as session:
        session.align([job], "batch")
    payload = json.loads((Path(job["output"]) / "1.json").read_text())
    assert payload["corpus"] == job["corpus"]


def test_profile_separates_nested_costs_restores_hooks_and_preserves_result(monkeypatch):
    import types
    module = types.ModuleType('montreal_forced_aligner.alignment')

    class Base:
        def generate_features(self):
            time.sleep(.005)
            return 'features'

    class Aligner(Base):
        def align(self):
            assert self.generate_features() == 'features'
            return 17

    module.PretrainedAligner = Aligner
    monkeypatch.setitem(sys.modules, 'montreal_forced_aligner.alignment', module)
    original = Aligner.align
    report = {}
    with worker._profile_alignment(report):
        assert Aligner().align() == 17
    assert Aligner.align is original
    assert 'generate_features' not in Aligner.__dict__
    rows = report['methods']
    assert rows['align']['calls'] == rows['generate_features']['calls'] == 1
    assert rows['align']['inclusive_seconds'] >= rows['generate_features']['inclusive_seconds']
    assert rows['align']['exclusive_seconds'] < rows['align']['inclusive_seconds']
    assert 'dictionary_setup' in report['unavailable_methods']
    with pytest.raises(ValueError):
        with worker._profile_alignment({}):
            raise ValueError('test')
    assert Aligner.align is original


def test_cpu_measurements_are_task_deltas(monkeypatch):
    monkeypatch.setattr(worker, '_cpu_snapshot', lambda: (12.5, 24.))
    assert worker._cpu_delta((10., 20.)) == (2.5, 4.)


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.skipif(os.name != 'posix', reason='Requires fork')
def test_optional_cprofile_and_cpu_diagnostics(tmp_path, monkeypatch, enabled):
    executable, _ = _fake_mfa(tmp_path, monkeypatch)
    if enabled:
        monkeypatch.setenv('JP_MFA_ONSET_PROFILE', '1')
    else:
        monkeypatch.delenv('JP_MFA_ONSET_PROFILE', raising=False)
    job = _job(tmp_path, 'a')
    with onset._MfaSession(executable, tmp_path) as session:
        session.align([job], 'singletons')
    report = session.job_profiles[0]['profile']
    assert report['cprofile_enabled'] is enabled
    assert report['self_cpu_seconds'] >= 0 and report['children_cpu_seconds'] >= 0
    assert (Path(job['temporary'])/'profile.pstats').exists() is enabled
    assert (Path(job['temporary'])/'profile-top.txt').exists() is enabled


@pytest.mark.skipif(os.name != 'posix', reason='Requires fork')
def test_failure_diagnostics_survive_cleanup_and_repeated_ids_do_not_overwrite(tmp_path, monkeypatch):
    import tempfile
    executable, _ = _fake_mfa(tmp_path, monkeypatch, cli_body="raise RuntimeError('original failure')")
    monkeypatch.setenv('JP_MFA_ONSET_DIAGNOSTICS', str(tmp_path/'kept'))
    directories = []
    for _ in range(2):
        with tempfile.TemporaryDirectory(dir=tmp_path) as directory:
            root = Path(directory)
            job = _job(root, 'same-id')
            with onset._MfaSession(executable, root) as session:
                with pytest.raises(RuntimeError, match='original failure'):
                    session.align([job], 'singletons')
            directories.append(Path(session.diagnostic_directory))
        assert not root.exists()
        assert len(list(directories[-1].rglob('timing.json'))) == 1
        assert list(directories[-1].rglob('worker.log'))
        state = json.loads((directories[-1]/'session.json').read_text())
        assert 'original failure' in state['error']
        assert state['profiles'][0]['profile']['status'] == 'failed'
    assert directories[0] != directories[1]


def test_diagnostic_copy_error_does_not_hide_alignment_failure(tmp_path, monkeypatch):
    session = onset._MfaSession('unused', tmp_path)
    monkeypatch.setenv('JP_MFA_ONSET_DIAGNOSTICS', str(tmp_path/'kept'))
    job = _job(tmp_path, 'a')
    Path(job['temporary']).mkdir(parents=True)
    (Path(job['temporary'])/'worker.log').write_text('original log')
    def fail(*args):
        raise RuntimeError('alignment error')
    monkeypatch.setattr(session, '_align_impl', fail)
    monkeypatch.setattr(onset.shutil, 'copyfile', lambda *args: (_ for _ in ()).throw(OSError('copy error')))
    with pytest.raises(RuntimeError, match='alignment error'):
        session.align([job], 'batch')
    assert session.diagnostic_errors == ['copy error']


def test_log_archive_preserves_relative_paths(tmp_path, monkeypatch):
    monkeypatch.setenv('JP_MFA_ONSET_DIAGNOSTICS', str(tmp_path/'kept'))
    session = onset._MfaSession('unused', tmp_path)
    job = _job(tmp_path, 'a')
    temporary = Path(job['temporary'])
    for directory in ('first/shared', 'second/shared'):
        path = temporary/directory/'align.log'
        path.parent.mkdir(parents=True)
        path.write_text(directory)
    session._collect_diagnostics([job], 'singletons')
    saved = list(Path(session.diagnostic_directory).glob('job-*'))[0]
    assert (saved/'first/shared/align.log').read_text() == 'first/shared'
    assert (saved/'second/shared/align.log').read_text() == 'second/shared'


def _timed_run(tmp_path, durations, fail=()):
    """Fake alignment bodies of the given durations; spans are written per job in job order."""
    def run(job, model_root, cli):
        started = time.monotonic()
        if job["id"] in fail:
            raise RuntimeError("alignment failed")
        time.sleep(durations[job["id"]])
        Path(job["result"]).write_text(json.dumps([started, time.monotonic()]))

    return run, [dict(id=i, result=str(tmp_path / f"{i}.json")) for i in range(len(durations))]


def _max_overlap(spans):
    events = sorted([(s, 1) for s, _ in spans] + [(e, -1) for _, e in spans])
    current = peak = 0
    for _, step in events:
        current += step
        peak = max(peak, current)
    return peak


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_a_slow_job_does_not_block_later_jobs_from_taking_a_free_slot(tmp_path, monkeypatch):
    run, jobs = _timed_run(tmp_path, [1.0, .05, .05, .05])
    monkeypatch.setattr(worker, "_run_job", run)
    worker._run_jobs(jobs, tmp_path, None, concurrency=2)
    spans = [json.loads(Path(job["result"]).read_text()) for job in jobs]
    assert spans[3][1] < spans[0][1]                    # the last job finished while the slow first one still ran
    assert _max_overlap(spans) == 2


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
@pytest.mark.parametrize("limit", [1, 2, 3, 4])
def test_concurrency_is_exactly_the_requested_bound(tmp_path, monkeypatch, limit):
    run, jobs = _timed_run(tmp_path, [.2] * 8)
    monkeypatch.setattr(worker, "_run_job", run)
    worker._run_jobs(jobs, tmp_path, None, concurrency=limit)
    spans = [json.loads(Path(job["result"]).read_text()) for job in jobs]
    assert _max_overlap(spans) == limit


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_a_failure_is_noticed_when_it_happens_and_stops_the_other_child(tmp_path, monkeypatch):
    run, jobs = _timed_run(tmp_path, [20.0, .05, .05], fail=(1,))
    pids = tmp_path / "slow.pid"

    def tracked(job, model_root, cli):
        if job["id"] == 0:
            pids.write_text(str(os.getpid()))
        run(job, model_root, cli)

    monkeypatch.setattr(worker, "_run_job", tracked)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="isolated check failed"):
        worker._run_jobs(jobs, tmp_path, None, concurrency=2)
    assert time.monotonic() - started < 10                # not held up by the 20 s job that was started first
    assert _wait_for(lambda: not _alive(int(pids.read_text())))


@pytest.mark.parametrize("value, expected", [(None, 2), ("", 2), ("1", 1), ("3", 3), ("16", 16)])
def test_concurrency_setting_default_and_range(value, expected):
    environ = {} if value is None else {worker.CONCURRENCY_VARIABLE: value}
    assert worker.concurrency_from(environ) == expected


@pytest.mark.parametrize("value", ["0", "-1", "17", "two", "2.5"])
def test_invalid_environment_concurrency_is_rejected_by_worker_and_stage_alike(value, monkeypatch):
    with pytest.raises(ValueError, match="1 to 16"):
        worker.concurrency_from({worker.CONCURRENCY_VARIABLE: value})
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, value)
    with pytest.raises(ValueError, match="1 to 16"):
        onset._mfa_concurrency()
    assert onset.CONCURRENCY_VARIABLE == worker.CONCURRENCY_VARIABLE


@pytest.mark.parametrize("value", [0, -1, 17, True, False, 2.0, "2"])
def test_explicit_concurrency_goes_through_the_same_check_before_anything_starts(tmp_path, monkeypatch, value):
    monkeypatch.setattr(worker.multiprocessing, "get_context", lambda *a: pytest.fail("nothing may start"))
    for jobs in ([], [{"id": 1}]):                                   # an empty job list must not hang either
        with pytest.raises(ValueError, match="1 to 16"):
            worker._run_jobs(jobs, tmp_path, None, concurrency=value)


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_empty_job_list_with_a_valid_bound_returns_immediately(tmp_path):
    worker._run_jobs([], tmp_path, None, concurrency=3)


@pytest.mark.skipif(os.name != "posix", reason="Requires isolated fork workers")
def test_environment_setting_reaches_the_worker_and_default_stays_two(tmp_path, monkeypatch):
    body = ("t0 = __import__('time').monotonic(); __import__('time').sleep(.4); "
            "open(os.environ['FAKE_MFA_LOG'], 'a').write('span %f %f' % (t0, __import__('time').monotonic()) + chr(10))")
    executable, log = _fake_mfa(tmp_path, monkeypatch, cli_body=body)
    for name, value, expected in (("default", None, 2), ("three", "3", 3)):
        if value is None:
            monkeypatch.delenv(worker.CONCURRENCY_VARIABLE, raising=False)
        else:
            monkeypatch.setenv(worker.CONCURRENCY_VARIABLE, value)
        log.write_text("")
        directory = tmp_path / name
        directory.mkdir()
        with onset._MfaSession(executable, directory) as session:
            session.align([_job(directory, f"j{i}") for i in range(6)], "singletons")
        spans = [tuple(map(float, line.split()[1:])) for line in log.read_text().splitlines() if line.startswith("span")]
        assert len(spans) == 6 and _max_overlap(spans) == expected


def test_stage_rejects_a_bad_concurrency_before_processing_any_audio(tmp_path, monkeypatch):
    from jp_learning_platform.domain import Document, PipelineContext, Subtitle, TimeRange
    source = tmp_path / "audio.wav"
    source.write_bytes(b"audio")
    cues = (Subtitle(1, "前", TimeRange(0, 1)), Subtitle(2, "次", TimeRange(2, 3)))
    context = PipelineContext("test", Document(source, (), cues), tmp_path)
    monkeypatch.setattr(onset, "check_automatic_subtitle_onset_dependencies", lambda: "/x/mfa")
    monkeypatch.setattr(onset.subprocess, "run", lambda *a, **k: pytest.fail("audio must not be processed"))
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "0")
    with pytest.raises(ValueError, match="1 to 16"):
        onset.AutomaticSubtitleOnsetStage().run(context)


def test_a_bad_concurrency_fails_even_when_there_are_no_candidate_pairs(tmp_path, monkeypatch):
    from jp_learning_platform.domain import Document, PipelineContext, Subtitle, TimeRange
    source = tmp_path / "audio.wav"
    source.write_bytes(b"audio")
    context = PipelineContext("test", Document(source, (), (Subtitle(1, "前", TimeRange(0, 1)),)), tmp_path)
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "99")
    with pytest.raises(ValueError, match="1 to 16"):
        onset.AutomaticSubtitleOnsetStage().run(context)
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "3")
    result = onset.AutomaticSubtitleOnsetStage().run(context)
    assert result.data["decisions"] == [] and result.data["pairs"] == 0


def test_parsed_concurrency_is_part_of_the_cache_identity(monkeypatch):
    monkeypatch.delenv(onset.CONCURRENCY_VARIABLE, raising=False)
    default = onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
    assert default["concurrency"] == 2
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "2")
    assert onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity() == default      # parsed, not raw text
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "")
    assert onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity() == default
    for value in ("3", "4"):
        monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, value)
        changed = onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
        assert changed != default and changed["concurrency"] == int(value)
    monkeypatch.setenv(onset.CONCURRENCY_VARIABLE, "0")
    with pytest.raises(ValueError, match="1 to 16"):
        onset.AutomaticSubtitleOnsetStage().cache_fingerprint_identity()
