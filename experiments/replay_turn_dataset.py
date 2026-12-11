"""Replay saved pre-boundary segments through the subtitle pipeline.

This is a diagnostic replay, not an exact reproduction of the original run:
its stage configuration is listed in the manifest, and source/media identity
checks do not prove that an artifact was generated from the supplied media.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

VIDEO_SUFFIXES = {'.mp4', '.mkv', '.mov', '.webm', '.m4v', '.avi'}
PACKAGE = 'jp_learning_platform'


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def installed_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def identity(path: Path) -> dict:
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f'Expected a file: {path}')
    return {'path': str(path), 'sha256': sha256(path)}


def compare_recorded_path(recorded: str | None, supplied: Path) -> dict:
    """Compare content when the recorded local path exists; otherwise say unknown."""
    if not recorded:
        return {'status': 'unknown', 'reason': 'artifact path missing'}
    recorded_path = Path(recorded).expanduser()
    if not recorded_path.is_file():
        return {'status': 'unknown', 'reason': 'artifact path unavailable', 'recorded_path': recorded}
    expected = sha256(recorded_path)
    actual = sha256(supplied)
    return {'status': 'match' if expected == actual else 'mismatch',
            'recorded_path': recorded, 'recorded_sha256': expected}


def _git(*arguments: str) -> str | None:
    try:
        return subprocess.run(['git', *arguments], check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def git_information() -> dict:
    """Git state of the working directory only; it need not describe the code that is imported."""
    commit = _git('rev-parse', 'HEAD')
    status = _git('status', '--porcelain', '--untracked-files=all')
    return {'working_directory': str(Path.cwd()), 'toplevel': _git('rev-parse', '--show-toplevel'),
            'commit': commit, 'working_tree': 'unknown' if status is None else 'dirty' if status else 'clean',
            'note': 'Describes the working directory, not necessarily the imported package; see code.loaded. '
                     'loaded_package_inside_git_toplevel true only says the package path lies inside that repository; '
                     'it does not show the files equal the commit or a supplied snapshot.'}


def loaded_code_evidence(package: str = PACKAGE) -> dict:
    """Source files of the package modules that are loaded now.

    Run evidence, not a proof: it cannot show that the bytes on disk equal the
    bytes loaded, and it does not cover unloaded code, native libraries, model
    files, or files replaced while the process ran.
    """
    root_module = sys.modules.get(package)
    root_file = getattr(root_module, '__file__', None)
    root = Path(root_file).resolve().parent if root_file else None
    modules = {}
    for name, module in sorted(sys.modules.items()):
        file = getattr(module, '__file__', None)
        if not (name == package or name.startswith(package + '.')) or not file or not file.endswith('.py'):
            continue
        path = Path(file).resolve()
        entry = {'path': str(path), 'relative': str(path.relative_to(root)) if root and path.is_relative_to(root) else None}
        try:
            entry['sha256'] = sha256(path)
        except OSError as exc:
            entry['sha256'] = None
            entry['error'] = f'{type(exc).__name__}: {exc}'
        modules[name] = entry
    aggregate = hashlib.sha256('\n'.join(f"{n}:{m['sha256']}" for n, m in modules.items()).encode()).hexdigest()
    return {'package_root': str(root) if root else None, 'module_count': len(modules), 'modules': modules,
            'aggregate_sha256': aggregate, 'collected_at': datetime.now(timezone.utc).isoformat(),
            'collected_after_run': True, 'pythonpath': os.environ.get('PYTHONPATH'),
            'limits': ['Only files still in sys.modules when collected; not a complete record of the run.',
                       'Not proof that disk bytes equal the bytes loaded.',
                       'Does not cover unloaded code, native libraries, model files or files replaced during the run.']}


def snapshot_vs_loaded(evidence: dict, snapshot: Path | None, package: str = PACKAGE) -> dict:
    """Compare a zip snapshot with the loaded module files; other formats are not compared."""
    if snapshot is None:
        return {'status': 'not_provided'}
    try:
        if not zipfile.is_zipfile(snapshot):
            return {'status': 'not_checked', 'reason': 'only zip snapshots are compared; patches are not'}
        entries = []  # every entry is kept: a name may occur more than once with different content
        with zipfile.ZipFile(snapshot) as archive:
            for info in archive.infolist():
                if info.filename.endswith('.py'):
                    with archive.open(info) as stream:  # by entry, never by name (a name returns the last duplicate)
                        entries.append((info.filename, hashlib.sha256(stream.read()).hexdigest()))
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
    matching, differing, missing, ambiguous = [], [], [], []
    for name, module in evidence['modules'].items():
        if not module.get('relative') or not module.get('sha256'):
            missing.append(name)
            continue
        suffix = f'{package}/{module["relative"]}'
        candidates = {digest for entry, digest in entries if entry == suffix or entry.endswith('/' + suffix)}
        if not candidates:
            missing.append(name)
        elif len(candidates) > 1:
            ambiguous.append(name)
        elif module['sha256'] in candidates:
            matching.append(name)
        else:
            differing.append(name)
    status = ('differs' if differing else 'incomplete' if missing or ambiguous or not matching
              else 'all_loaded_modules_match')
    return {'status': status, 'matching': len(matching), 'differing': differing, 'missing_in_snapshot': missing,
            'ambiguous_in_snapshot': ambiguous,
            'note': 'Compares loaded module files only; configuration, unloaded code and dependencies are not compared.'}


def _uncovered_state(value, path: str, seen: set, gaps: list) -> None:
    """Mirror the cache-fingerprint walk and list what it cannot see."""
    if value is None or isinstance(value, (str, int, float, bool, Path, Enum)) or id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, tuple):
        for index, item in enumerate(value):
            _uncovered_state(item, f'{path}[{index}]', seen, gaps)
        return
    if isinstance(value, (list, dict, set)):
        return
    if is_dataclass(value) and not isinstance(value, type):
        for item in fields(value):
            name = f'{path}.{item.name}'
            field_value = getattr(value, item.name)
            if item.name.startswith('_') or 'token' in item.name.lower():
                gaps.append({'where': name, 'reason': 'field skipped by the name rule'})
            elif isinstance(field_value, (list, dict, set)):
                gaps.append({'where': name, 'reason': 'collection field skipped'})
            else:
                _uncovered_state(field_value, name, seen, gaps)
    elif not callable(getattr(value, 'cache_fingerprint_identity', None)):
        gaps.append({'where': path, 'reason': 'instance state and module-level helpers not covered (class source only)'})


def stage_configuration_evidence(stages) -> dict:
    """Serializable stage configuration and fingerprints from the pipeline's own mechanism."""
    try:
        from jp_learning_platform.workflow.subtitle_pipeline_runner import (
            _cumulative_stage_fingerprints, _stable_configuration)
    except ImportError as exc:
        return {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}'}
    stages = tuple(stages)
    fingerprints = _cumulative_stage_fingerprints('replay-diagnostic', stages, audio_normalizer=None)
    recorded = []
    for stage, fingerprint in zip(stages, fingerprints):
        gaps: list = []
        _uncovered_state(stage, stage.name, set(), gaps)
        recorded.append({'name': stage.name, 'cumulative_fingerprint': fingerprint,
                         'configuration': _stable_configuration(stage), 'not_covered_by_fingerprint': gaps})
    return {'status': 'recorded', 'namespace': 'replay-diagnostic', 'comparable_to_production_fingerprints': False,
            'stages': recorded,
            'known_limits': ['The fingerprint mechanism hashes class source and dataclass field values; module-level '
                             'helpers and function-typed fields are visible only through cache_fingerprint_identity.',
                             'Listed gaps are what this walk could detect; absence of a gap is not proof of coverage.']}


def inspect_inputs(stage: Path, source: Path, audio: Path | None, snapshot: Path | None) -> tuple[dict, dict]:
    if audio is None and source.suffix.lower() in VIDEO_SUFFIXES:
        raise ValueError('Video replay requires --audio for the extracted audio used by the artifact')
    stage_identity, source_identity = identity(stage), identity(source)
    data = json.loads(stage.read_text(encoding='utf-8'))
    if data.get('status') != 'succeeded' or data.get('stage') not in {
        'transcript-anomaly-analysis', 'transcript-omission-shadow'
    }:
        raise ValueError('Expected a succeeded, supported pre-boundary stage artifact')
    document = data.get('context', {}).get('document', {})
    if not isinstance(document.get('segments'), list):
        raise ValueError('Artifact does not contain document segments')
    recorded_audio = document.get('source_path')
    playback_audio = audio or source
    audio_identity = identity(playback_audio)
    source_check = compare_recorded_path(data.get('source_path'), source)
    audio_check = compare_recorded_path(recorded_audio, playback_audio)
    if source_check['status'] == 'mismatch' or audio_check['status'] == 'mismatch':
        raise ValueError('Supplied source or audio content differs from the artifact path')
    git = git_information()
    manifest = {
        'scope': 'Diagnostic replay; media checks do not prove original artifact lineage.',
        'input_stage': {**stage_identity, 'stage': data['stage'], 'run_name': data.get('run_name')},
        'source': source_identity, 'playback_audio': audio_identity,
        'artifact_source_check': source_check, 'artifact_audio_check': audio_check,
        'code': {'git_commit': git['commit'], 'working_tree': git['working_tree'], 'git': git,
                 'snapshot': identity(snapshot) if snapshot else None,
                 'snapshot_note': 'Snapshot supplied; its completeness is not verified, see snapshot_vs_loaded_code.' if snapshot else 'not provided'},
        'environment': {'python': sys.version, 'packages': {
            name: installed_version(name) for name in
            ('sudachipy', 'sudachidict-core', 'spacy', 'ginza', 'ja-ginza')
        }},
    }
    return data, manifest


def build_stages(analyzer, output: Path):
    """The diagnostic stage list (built-in defaults; no homophone or reviewed-timing stage)."""
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.japanese_punctuation_restorer import PauseAwareJapaneseCommaRestorer
    from jp_learning_platform.infrastructure.japanese_question_punctuation_candidate_detector import ConservativeJapaneseQuestionCandidateDetector
    from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer
    from jp_learning_platform.infrastructure.transcript_anomaly_detector import ConservativeTranscriptAnomalyDetector
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, LocalReadabilityOptimizer, DomainSubtitleValidator
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
    from jp_learning_platform.workflow.punctuation_attribution_stage import PunctuationAttributionStage
    from jp_learning_platform.workflow.question_punctuation_candidate_stage import QuestionPunctuationCandidateStage
    from jp_learning_platform.workflow.alignment_tail_stage import AlignmentTailRepairStage
    from jp_learning_platform.workflow.transcript_anomaly_stage import TranscriptAnomalyIsolationStage
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage

    return (SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)),
            PunctuationAttributionStage(PauseAwareJapaneseCommaRestorer(analyzer)),
            QuestionPunctuationCandidateStage(ConservativeJapaneseQuestionCandidateDetector(analyzer)),
            AlignmentTailRepairStage(AudioAlignmentTailRepairer()),
            TranscriptAnomalyIsolationStage(ConservativeTranscriptAnomalyDetector()),
            WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
            SubtitleBuilderStage(WordSubtitleBuilder(analyzer=analyzer)), SubtitleDisplayNormalizationStage(),
            SubtitleMergerStage(ConservativeSubtitleMerger()), ReadabilityOptimizerStage(LocalReadabilityOptimizer()),
            SubtitleValidatorStage(DomainSubtitleValidator()), SubtitleWriterStage(ListeningJsonWriter(output)))


def run_stages(data: dict, source: Path, audio: Path | None, output: Path, manifest: dict) -> None:
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage

    analyzer = SudachiMorphologicalAnalyzer()
    segments = tuple(_segment_from_payload(s) for s in data['context']['document']['segments'])
    # Audio-dependent stages must see the actual extracted audio, including for videos.
    context = PipelineContext(run_id='reconstruction-review', working_directory=output,
                              document=Document(audio or source, segments))
    stages = build_stages(analyzer, output)
    manifest['stage_names'] = [stage.name for stage in stages] + ['srt-writer']
    manifest['stage_configuration'] = stage_configuration_evidence(stages)
    # The input media stem controls output filenames. Video replay uses audio for processing;
    # writer output may therefore use the extracted audio stem and is recorded explicitly.
    for stage in stages:
        print(stage.name, flush=True)
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(output)).run(context)
    manifest['subtitle_count'] = len(context.document.subtitles)


def _guarded(action, description: str):
    try:
        return action()
    except Exception as exc:  # evidence is best effort; the caller keeps the run's own outcome
        return {'status': 'unavailable', 'step': description, 'reason': f'{type(exc).__name__}: {exc}'}


def collect_run_evidence(manifest: dict, snapshot: Path | None, output: Path, manifest_path: Path) -> None:
    """Add post-run evidence to the manifest without ever raising."""
    code = manifest['code']
    code['loaded'] = _guarded(loaded_code_evidence, 'loaded code')
    if 'modules' in code['loaded']:
        code['snapshot_vs_loaded_code'] = _guarded(lambda: snapshot_vs_loaded(code['loaded'], snapshot), 'snapshot comparison')
        root, toplevel = code['loaded']['package_root'], code['git']['toplevel']
        code['git']['loaded_package_inside_git_toplevel'] = (
            None if not root or not toplevel else Path(root).is_relative_to(toplevel))
    else:
        code['snapshot_vs_loaded_code'] = {'status': 'unavailable', 'reason': 'loaded code evidence unavailable'}
        code['git']['loaded_package_inside_git_toplevel'] = None
    listed = _guarded(lambda: [identity(p) for p in sorted(output.glob('*')) if p.is_file() and p != manifest_path],
                      'output files')
    manifest['output_files'] = listed if isinstance(listed, list) else []
    if not isinstance(listed, list):
        manifest['output_files_status'] = listed


def replay(stage_path: Path, source: Path, output: Path, audio: Path | None = None,
           snapshot: Path | None = None) -> Path:
    data, manifest = inspect_inputs(stage_path, source, audio, snapshot)
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / 'replay-manifest.json'
    if any(output.iterdir()):
        raise ValueError('Output directory is not empty; choose a new output directory')
    manifest['parameters'] = {'input_stage': str(stage_path), 'source': str(source),
                              'audio': str(audio) if audio else None, 'output': str(output),
                              'code_snapshot': str(snapshot) if snapshot else None,
                              'configuration': 'built-in stage defaults from the loaded code; see stage_configuration for what is serialized and what is not; no homophone or reviewed timing stage'}

    def write_manifest() -> None:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')

    manifest['status'] = 'running'
    write_manifest()
    succeeded = False
    try:
        run_stages(data, source, audio, output, manifest)
        manifest['status'] = 'succeeded'
        succeeded = True
    except Exception as exc:
        manifest['status'] = 'failed'
        manifest['error'] = {'type': type(exc).__name__, 'message': str(exc)}
        raise
    except BaseException:
        manifest['status'] = 'interrupted'
        raise
    finally:
        # Evidence is collected after the run so that every imported module is included. Each part is
        # guarded: a failure here is recorded as unavailable and must never replace the run's own error.
        collect_run_evidence(manifest, snapshot, output, manifest_path)
        try:
            write_manifest()
        except OSError:
            if succeeded:
                raise
    return manifest_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-stage', type=Path, required=True, help='Saved successful pre-boundary stage JSON')
    parser.add_argument('--source', type=Path, required=True, help='Original audio or video')
    parser.add_argument('--audio', type=Path, help='Extracted audio used by the stage artifact (required for video)')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--code-snapshot', type=Path, help='Reproducible code snapshot archive or patch; completeness is not checked')
    args = parser.parse_args(argv)
    try:
        result = replay(args.input_stage, args.source, args.output_dir, args.audio, args.code_snapshot)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'error: {exc}\n')
    print(f'Wrote {result}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
