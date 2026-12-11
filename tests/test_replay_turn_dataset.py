import json
from pathlib import Path

import pytest

from experiments.replay_turn_dataset import inspect_inputs


def write_artifact(path, source, audio=None):
    path.write_text(json.dumps({'status': 'succeeded', 'stage': 'transcript-omission-shadow',
                                'run_name': 'run', 'source_path': str(source),
                                'context': {'document': {'source_path': str(audio or source), 'segments': []}}}))


def test_audio_source_and_snapshot_are_hashed(tmp_path):
    source = tmp_path / 'audio.mp3'
    source.write_bytes(b'audio')
    stage = tmp_path / 'stage.json'
    write_artifact(stage, source)
    data, manifest = inspect_inputs(stage, source, None, None)
    assert data['run_name'] == 'run'
    assert manifest['artifact_source_check']['status'] == 'match'
    assert manifest['artifact_audio_check']['status'] == 'match'
    assert manifest['code']['snapshot'] is None
    assert len(manifest['input_stage']['sha256']) == 64


def test_video_needs_and_checks_extracted_audio(tmp_path):
    video, audio, stage = tmp_path / 'input.mp4', tmp_path / 'extracted.wav', tmp_path / 'stage.json'
    video.write_bytes(b'video')
    audio.write_bytes(b'audio')
    write_artifact(stage, video, audio)
    with pytest.raises(ValueError):
        inspect_inputs(stage, video, None, None)
    _, manifest = inspect_inputs(stage, video, audio, None)
    assert manifest['artifact_audio_check']['status'] == 'match'
    other = tmp_path / 'different.wav'
    other.write_bytes(b'other')
    with pytest.raises(ValueError, match='differs'):
        inspect_inputs(stage, video, other, None)


def test_unavailable_artifact_paths_are_unknown_and_failed_stages_rejected(tmp_path):
    source, stage = tmp_path / 'local.mp3', tmp_path / 'stage.json'
    source.write_bytes(b'audio')
    write_artifact(stage, tmp_path / 'missing.mp3')
    _, manifest = inspect_inputs(stage, source, None, None)
    assert manifest['artifact_source_check']['status'] == 'unknown'
    assert manifest['artifact_audio_check']['status'] == 'unknown'
    data = json.loads(stage.read_text())
    data['status'] = 'failed'
    stage.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='succeeded'):
        inspect_inputs(stage, source, None, None)


import sys
import zipfile
from dataclasses import dataclass
from unittest import mock

import experiments.replay_turn_dataset as replay_module
from experiments.replay_turn_dataset import (
    loaded_code_evidence, replay, snapshot_vs_loaded, stage_configuration_evidence)


def test_snapshot_is_hashed_and_marked_unverified(tmp_path):
    source, stage, snapshot = tmp_path / 'audio.mp3', tmp_path / 'stage.json', tmp_path / 'code.zip'
    source.write_bytes(b'audio')
    snapshot.write_bytes(b'not really a snapshot')
    write_artifact(stage, source)
    _, manifest = inspect_inputs(stage, source, None, snapshot)
    assert len(manifest['code']['snapshot']['sha256']) == 64
    assert 'not verified' in manifest['code']['snapshot_note']
    assert {'commit', 'working_tree', 'toplevel', 'working_directory'} <= set(manifest['code']['git'])


@pytest.mark.parametrize('recorded_audio_is_video', [True, False])
def test_any_video_source_needs_extracted_audio(tmp_path, recorded_audio_is_video):
    video, audio, stage = tmp_path / 'clip.mkv', tmp_path / 'extracted.mp3', tmp_path / 'stage.json'
    video.write_bytes(b'video')
    audio.write_bytes(b'audio')
    write_artifact(stage, video, video if recorded_audio_is_video else audio)
    with pytest.raises(ValueError, match='requires --audio'):
        inspect_inputs(stage, video, None, None)


def _replay_inputs(tmp_path):
    source, stage = tmp_path / 'audio.mp3', tmp_path / 'stage.json'
    source.write_bytes(b'audio')
    write_artifact(stage, source)
    return stage, source


def test_non_empty_output_is_rejected_before_any_stage_runs(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    output = tmp_path / 'out'
    output.mkdir()
    (output / 'keep.txt').write_text('x')
    with mock.patch.object(replay_module, 'run_stages', side_effect=AssertionError('must not run')):
        with pytest.raises(ValueError, match='not empty'):
            replay(stage, source, output)
    assert (output / 'keep.txt').read_text() == 'x'


def test_failed_run_is_recorded_with_loaded_code_and_reraised(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    with mock.patch.object(replay_module, 'run_stages', side_effect=RuntimeError('boom')):
        with pytest.raises(RuntimeError):
            replay(stage, source, tmp_path / 'out')
    manifest = json.loads((tmp_path / 'out' / 'replay-manifest.json').read_text())
    assert manifest['status'] == 'failed' and manifest['error'] == {'type': 'RuntimeError', 'message': 'boom'}
    assert manifest['code']['loaded']['collected_after_run'] is True
    assert manifest['code']['snapshot_vs_loaded_code'] == {'status': 'not_provided'}


def test_successful_run_records_loaded_code_after_the_run_and_lists_outputs(tmp_path):
    stage, source = _replay_inputs(tmp_path)

    def fake_run(data, source, audio, output, manifest):
        (output / 'result.json').write_text('{}')
        manifest['subtitle_count'] = 3

    with mock.patch.object(replay_module, 'run_stages', side_effect=fake_run):
        path = replay(stage, source, tmp_path / 'out')
    manifest = json.loads(path.read_text())
    assert manifest['status'] == 'succeeded' and manifest['subtitle_count'] == 3
    assert [Path(f['path']).name for f in manifest['output_files']] == ['result.json']
    assert manifest['code']['git']['loaded_package_inside_git_toplevel'] in (True, False, None)


def _package(tmp_path, name, body='VALUE = 1\n'):
    root = tmp_path / name
    root.mkdir()
    (root / '__init__.py').write_text('')
    (root / 'mod.py').write_text(body)
    sys.path.insert(0, str(tmp_path))
    try:
        __import__(f'{name}.mod')
    finally:
        sys.path.remove(str(tmp_path))
    return root


def test_loaded_code_evidence_hashes_the_files_that_were_imported(tmp_path):
    name = 'evidence_pkg_a'
    root = _package(tmp_path, name)
    try:
        evidence = loaded_code_evidence(name)
    finally:
        for key in [k for k in sys.modules if k == name or k.startswith(name + '.')]:
            del sys.modules[key]
    entry = evidence['modules'][f'{name}.mod']
    assert entry['relative'] == 'mod.py' and entry['path'] == str((root / 'mod.py').resolve())
    assert entry['sha256'] == replay_module.sha256(root / 'mod.py')
    assert evidence['module_count'] == 2 and len(evidence['aggregate_sha256']) == 64
    assert evidence['collected_at'] and evidence['limits']


def _snapshot(tmp_path, name, entries):
    archive = tmp_path / 'snapshot.zip'
    with zipfile.ZipFile(archive, 'w') as target:
        for entry, text in entries.items():
            target.writestr(entry, text)
    return archive


def test_snapshot_comparison_separates_match_difference_and_gaps(tmp_path):
    name = 'evidence_pkg_b'
    _package(tmp_path, name)
    try:
        evidence = loaded_code_evidence(name)
    finally:
        for key in [k for k in sys.modules if k == name or k.startswith(name + '.')]:
            del sys.modules[key]
    good = {f'repo/src/{name}/__init__.py': '', f'repo/src/{name}/mod.py': 'VALUE = 1\n'}
    assert snapshot_vs_loaded(evidence, _snapshot(tmp_path, name, good), name)['status'] == 'all_loaded_modules_match'
    changed = {**good, f'repo/src/{name}/mod.py': 'VALUE = 2\n'}
    result = snapshot_vs_loaded(evidence, _snapshot(tmp_path, name, changed), name)
    assert result['status'] == 'differs' and result['differing'] == [f'{name}.mod']
    missing = {f'repo/src/{name}/__init__.py': ''}
    result = snapshot_vs_loaded(evidence, _snapshot(tmp_path, name, missing), name)
    assert result['status'] == 'incomplete' and result['missing_in_snapshot'] == [f'{name}.mod']
    ambiguous = {**good, f'other/{name}/mod.py': 'VALUE = 9\n'}
    result = snapshot_vs_loaded(evidence, _snapshot(tmp_path, name, ambiguous), name)
    assert result['status'] == 'incomplete' and result['ambiguous_in_snapshot'] == [f'{name}.mod']
    patch = tmp_path / 'change.patch'
    patch.write_text('--- a\n+++ b\n')
    assert snapshot_vs_loaded(evidence, patch, name)['status'] == 'not_checked'
    assert snapshot_vs_loaded(evidence, None, name) == {'status': 'not_provided'}


class _Helper:
    pass


@dataclass(frozen=True)
class _Stage:
    name: str = 'demo'
    threshold: float = 1.0
    _hidden: int = 3
    names: tuple = ()
    items: list = None
    helper: object = None


def test_stage_configuration_records_fingerprints_and_lists_what_they_cannot_see():
    first = stage_configuration_evidence([_Stage(helper=_Helper(), items=[1])])
    second = stage_configuration_evidence([_Stage(threshold=2.0, helper=_Helper(), items=[1])])
    assert first['status'] == 'recorded' and first['comparable_to_production_fingerprints'] is False
    recorded = first['stages'][0]
    assert recorded['configuration']['threshold'] == 1.0
    assert recorded['cumulative_fingerprint'] != second['stages'][0]['cumulative_fingerprint']
    gaps = {(g['where'], g['reason']) for g in recorded['not_covered_by_fingerprint']}
    assert ('demo.items', 'collection field skipped') in gaps
    assert ('demo._hidden', 'field skipped by the name rule') in gaps
    assert any(where == 'demo.helper' and 'class source only' in reason for where, reason in gaps)
    assert first['known_limits']


def test_stage_wiring_builds_with_the_real_stage_classes():
    try:
        stages = replay_module.build_stages(mock.MagicMock(), Path('.'))
    except Exception as exc:  # real analysers may be required in this environment
        pytest.skip(f'stage classes need the real analyser here: {type(exc).__name__}')
    assert len(stages) == 12 and stages[0].name == 'sentence-boundary-resolution'


import warnings


def _loaded_package(tmp_path, name):
    _package(tmp_path, name)
    try:
        return loaded_code_evidence(name)
    finally:
        for key in [k for k in sys.modules if k == name or k.startswith(name + '.')]:
            del sys.modules[key]


def test_same_name_zip_entries_with_different_content_are_ambiguous_not_a_match(tmp_path):
    name = 'evidence_pkg_c'
    evidence = _loaded_package(tmp_path, name)
    archive = tmp_path / 'duplicate.zip'
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)  # zipfile warns about duplicate names
        with zipfile.ZipFile(archive, 'w') as target:
            target.writestr(f'src/{name}/__init__.py', '')
            target.writestr(f'src/{name}/mod.py', 'VALUE = 1\n')   # equals the loaded file
            target.writestr(f'src/{name}/mod.py', 'VALUE = 2\n')   # same name, different bytes, written last
    result = snapshot_vs_loaded(evidence, archive, name)
    assert result['status'] == 'incomplete' and result['ambiguous_in_snapshot'] == [f'{name}.mod']
    assert result['differing'] == [] and result['matching'] == 1


def test_identical_duplicate_entries_are_not_ambiguous(tmp_path):
    name = 'evidence_pkg_d'
    evidence = _loaded_package(tmp_path, name)
    archive = tmp_path / 'same.zip'
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        with zipfile.ZipFile(archive, 'w') as target:
            for _ in range(2):
                target.writestr(f'src/{name}/__init__.py', '')
                target.writestr(f'src/{name}/mod.py', 'VALUE = 1\n')
    assert snapshot_vs_loaded(evidence, archive, name)['status'] == 'all_loaded_modules_match'


def _corrupt_zip(tmp_path, name):
    archive = tmp_path / 'corrupt.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_STORED) as target:
        target.writestr(f'src/{name}/mod.py', 'VALUE = 1\n' * 20)
    data = bytearray(archive.read_bytes())
    position = data.index(b'VALUE = 1')
    data[position] ^= 0xFF  # content no longer matches the stored CRC
    archive.write_bytes(bytes(data))
    return archive


def test_unreadable_zip_is_reported_as_unavailable_not_raised(tmp_path):
    name = 'evidence_pkg_e'
    evidence = _loaded_package(tmp_path, name)
    result = snapshot_vs_loaded(evidence, _corrupt_zip(tmp_path, name), name)
    assert result['status'] == 'unavailable' and 'BadZipFile' in result['reason']


def test_evidence_errors_never_replace_the_runs_own_exception(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    snapshot = _corrupt_zip(tmp_path, 'jp_learning_platform')
    with mock.patch.object(replay_module, 'run_stages', side_effect=RuntimeError('pipeline failed')):
        with pytest.raises(RuntimeError, match='pipeline failed'):
            replay(stage, source, tmp_path / 'out', None, snapshot)
    manifest = json.loads((tmp_path / 'out' / 'replay-manifest.json').read_text())
    assert manifest['status'] == 'failed' and manifest['error']['message'] == 'pipeline failed'


def test_failure_collecting_loaded_code_is_recorded_and_the_original_error_survives(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    with mock.patch.object(replay_module, 'run_stages', side_effect=RuntimeError('pipeline failed')), \
            mock.patch.object(replay_module, 'loaded_code_evidence', side_effect=OSError('cannot read')):
        with pytest.raises(RuntimeError, match='pipeline failed'):
            replay(stage, source, tmp_path / 'out')
    manifest = json.loads((tmp_path / 'out' / 'replay-manifest.json').read_text())
    assert manifest['code']['loaded']['status'] == 'unavailable' and 'cannot read' in manifest['code']['loaded']['reason']
    assert manifest['code']['snapshot_vs_loaded_code']['status'] == 'unavailable'
    assert manifest['code']['git']['loaded_package_inside_git_toplevel'] is None


def test_evidence_failure_does_not_fail_a_successful_run(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    real_identity = replay_module.identity

    def identity(path):
        if Path(path).name == 'result.json':
            raise OSError('unreadable output')
        return real_identity(path)

    def fake_run(data, source, audio, output, manifest):
        (output / 'result.json').write_text('{}')

    with mock.patch.object(replay_module, 'run_stages', side_effect=fake_run), \
            mock.patch.object(replay_module, 'identity', side_effect=identity):
        path = replay(stage, source, tmp_path / 'out')
    manifest = json.loads(path.read_text())
    assert manifest['status'] == 'succeeded' and manifest['output_files'] == []
    assert manifest['output_files_status']['status'] == 'unavailable'


def test_interrupted_run_is_marked_interrupted(tmp_path):
    stage, source = _replay_inputs(tmp_path)
    with mock.patch.object(replay_module, 'run_stages', side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            replay(stage, source, tmp_path / 'out')
    assert json.loads((tmp_path / 'out' / 'replay-manifest.json').read_text())['status'] == 'interrupted'
