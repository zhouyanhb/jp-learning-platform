"""Replay review-table or all stage-artifact targets without transcription.

Default mode only checks candidate coverage (no model scoring). ``--score``
adds budgeted scoring and dependency checks; the budgets are shared across the
whole run, and targets that cannot be started once the global budget is spent
are recorded as ``not_run``, never as rejected.
"""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic

from jp_learning_platform.homophone_review_evaluation import evaluate_review_rows, ReviewEvaluationError
from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
from jp_learning_platform.infrastructure.analysis_environment import ginza_environment_identity, sudachi_environment_identity
from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyHomophoneVerifier
from jp_learning_platform.infrastructure.homophone_resolver import BertMaskedLanguageHomophoneCandidateGenerator
from jp_learning_platform.infrastructure.homophone_shadow_audit import (
    run_shadow_audit, ShadowSelectionError, resolve_target_call_limit, expand_rejected_decision_targets, expand_compound_noun_targets,
)
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit
from jp_learning_platform.infrastructure import homophone_compound_candidates, homophone_context_candidates, homophone_resolver, homophone_shadow_audit


def _read_targets(rows):
    targets = {}
    ids = {}
    for row in rows:
        key = (int(row['segment']), int(row['sentence_index']), int(row['start_char']), row['target_surface'])
        name = row['id'].strip()
        if not name or (name in ids and ids[name] != key):
            raise ValueError(f'Missing or ambiguous target id: {name!r}')
        if key in targets and targets[key]['id'] != name:
            raise ValueError(f'Multiple target ids for one location: {key}')
        ids[name] = key
        targets.setdefault(key, {'id': name, 'source_sentence': row['source_sentence']})
    return targets


def targets_from_audits(segments, audits):
    """Every formally unresolved inflected target, straight from the stage artifact."""
    texts = {(seg.position, i): sentence.text for seg in segments for i, sentence in enumerate(seg.sentences)}
    targets = {}
    for audit in audits:
        if audit.reason not in {'inflected_candidate_not_generated', 'formal_rejected_inflected_decision', 'compound_noun_shadow_target'}:
            continue
        key = (audit.segment_position, audit.sentence_index, audit.target_start, audit.surface)
        text = texts.get(key[:2])
        if text is None:
            raise ValueError(f'Audit target outside the input document: {key}')
        targets.setdefault(key, {'id': f'all-{key[0]}-{key[1]}-{key[2]}', 'source_sentence': text})
    return targets


def replay_table(segments, audits, rows, *, model_id, device, top_k, candidate_limit,
                 offset, limit, target_ids=(), generator=None, verifier=None,
                 score=False, model_call_limit=80, target_model_call_limit=None,
                 score_unconfirmed_readings=False, all_targets=False,
                 resolved_segments=None, decisions=()):
    """Return one case per requested location, sharing the generator and verifier."""
    targets = targets_from_audits(segments, audits) if all_targets else _read_targets(rows)
    wanted = set(target_ids)
    available = {value['id'] for value in targets.values()}
    if wanted - available:
        raise ValueError(f'Unknown target ids: {sorted(wanted - available)}')
    selected = [(key, value) for key, value in targets.items() if not wanted or value['id'] in wanted]
    if wanted and (offset or len(selected) > limit):
        raise ValueError('Explicit target ids must all fit within limit and cannot be combined with offset')
    selected = selected[offset:offset + limit]
    if not selected:
        raise ValueError('No review targets selected')
    generator = generator or BertMaskedLanguageHomophoneCandidateGenerator(model_id=model_id, device=device, top_k=top_k)
    verifier = verifier or DependencyHomophoneVerifier()
    cases = []
    started = monotonic()
    failures = 0
    decomposition_review_targets = 0
    not_run = 0
    budget_limited = 0
    global_budget_limited = 0
    target_budget_limited = 0
    counter = {'calls': 0}
    target_limit, target_limit_source = resolve_target_call_limit(
        target_model_call_limit, candidate_limit, model_call_limit)
    for (position, sentence, start, surface), info in selected:
        target_started = monotonic()
        remaining = model_call_limit - counter['calls']
        calls_before = counter['calls']
        if score and remaining < 1:
            not_run += 1
            audit = {'segment_position': position, 'sentence_index': sentence, 'start': start,
                     'surface': surface, 'status': 'not_run', 'budget_reason': 'global_budget_exhausted',
                     'budget_reasons': ['global_budget_exhausted'],
                     'candidate_generation': {'status': 'not_run'}, 'candidates': [], 'model_calls': 0}
            audit['elapsed_seconds'] = monotonic() - target_started
            cases.append({'id': info['id'], 'source_sentence': info['source_sentence'], 'audit': audit})
            continue
        try:
            # The shared counter is cumulative, so every audit compares it with the same
            # global ceiling; the per-target budget is capped separately by what is left.
            options = (dict(model_call_limit=model_call_limit, target_model_call_limit=min(target_limit, remaining))
                       if score else dict(model_call_limit=1, target_model_call_limit=1))
            report = run_shadow_audit(segments, audits, model_id=model_id, device=device, top_k=top_k,
                                      limit=1, positions=(position,), candidate_limit=candidate_limit,
                                      sentence_index=sentence, target_offset=start, target_surface=surface,
                                      generator=generator, verifier=verifier, coverage_only=not score,
                                      score_unconfirmed_readings=score_unconfirmed_readings,
                                      call_counter=counter, resolved_segments=resolved_segments,
                                      decisions=decisions, **options)
            audit = report['targets'][0]
            if audit.get('status') == 'compound_decomposition_needs_review':
                decomposition_review_targets += 1
            if audit.get('status') == 'partial_budget':
                budget_limited += 1
                reasons = audit['budget_reasons']
                if 'global_budget_exhausted' in reasons:
                    global_budget_limited += 1
                if 'target_budget_exhausted' in reasons:
                    target_budget_limited += 1
            if (audit.get('status') not in {'target_changed_by_formal_correction', 'compound_decomposition_needs_review'}
                    and audit.get('candidate_generation', {}).get('status') != 'completed'):
                failures += 1
        except Exception as error:
            failures += 1
            audit = {'segment_position': position, 'sentence_index': sentence, 'start': start,
                     'surface': surface, 'status': 'selection_error' if isinstance(error, ShadowSelectionError) else 'execution_error',
                     'error': {'type': type(error).__name__,
                               'message': str(error) if isinstance(error, ShadowSelectionError) else 'Shadow target replay failed'},
                     'candidate_generation': {'status': 'not_completed'}, 'candidates': [],
                     'budget_reasons': None,
                     # calls made before the failure are known from the shared counter
                     'model_calls': counter['calls'] - calls_before}
        audit['elapsed_seconds'] = monotonic() - target_started
        cases.append({'id': info['id'], 'source_sentence': info['source_sentence'], 'audit': audit})
    return {'status': ('partial_failure' if failures else
                       'global_budget_exhausted' if not_run or global_budget_limited else
                       'target_budget_exhausted' if target_budget_limited else 'completed'), 'mode': 'scored' if score else 'coverage_only',
            'total_table_targets': len(targets), 'selected_targets': len(cases), 'failed_targets': failures,
            'decomposition_review_targets': decomposition_review_targets,
            'not_run_targets': not_run, 'budget_limited_targets': budget_limited, 'target_source': 'stage_artifact' if all_targets else 'review_table',
            'global_budget_limited_targets': global_budget_limited,
            'target_budget_limited_targets': target_budget_limited,
            'model_calls': counter['calls'], 'elapsed_seconds': monotonic() - started,
            'config': {'offset': offset, 'limit': limit, 'target_ids': list(target_ids),
                       'candidate_limit': candidate_limit, 'model_id': model_id, 'device': device, 'top_k': top_k,
                       'score': score, 'model_call_limit': model_call_limit if score else 0,
                       'target_model_call_limit': target_limit if score else 0,
                       'target_model_call_limit_source': target_limit_source if score else None,
                       'score_unconfirmed_readings': score_unconfirmed_readings},
            'scoring_context': 'formal_output' if resolved_segments is not None else 'input_before_correction',
            'cases': cases}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path,
                        help='REVIEW_TABLE INPUT_ARTIFACT HOMOPHONE_ARTIFACT; with --all-targets the review table is optional')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--all-targets', action='store_true',
                        help='Use every formally unresolved inflected target from the homophone artifact')
    parser.add_argument('--include-rejected-decisions', action='store_true',
                        help='Also audit rejected inflected formal decisions; keeps the original 347-target prefix')
    parser.add_argument('--include-compound-nouns', action='store_true',
                        help='Also audit dictionary-decomposable nominal compounds')
    parser.add_argument('--score', action='store_true', help='Also score candidates and check dependencies (budgeted)')
    parser.add_argument('--model-calls', type=int, default=80, help='Global score-call budget for the whole run (with --score)')
    parser.add_argument('--target-model-calls', type=int, default=None,
                        help='Per-target budget (default: estimated 1+N*(1+2K), capped by --model-calls)')
    parser.add_argument('--score-unconfirmed-readings', action='store_true',
                        help='Shadow-only: score candidates whose reading is unconfirmed; they stay review-required and never authorise replacement')
    parser.add_argument('--offset', type=int, default=0, help='Skip this many unique targets')
    parser.add_argument('--limit', type=int, default=10, help='Maximum unique targets (default: 10)')
    parser.add_argument('--target-id', action='append', default=[], help='Limit to these target ids; repeatable')
    parser.add_argument('--candidates', type=int, default=100)
    parser.add_argument('--model-id', default='tohoku-nlp/bert-base-japanese-v3')
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--top-k', type=int, default=80)
    args = parser.parse_args(argv)
    if len(args.paths) == 3:
        table_path, input_path, stage_path = args.paths
    elif len(args.paths) == 2 and args.all_targets:
        table_path = None
        input_path, stage_path = args.paths
    else:
        parser.error('Expected REVIEW_TABLE INPUT_ARTIFACT HOMOPHONE_ARTIFACT (review table optional only with --all-targets)')
    if args.offset < 0 or min(args.limit, args.candidates, args.top_k, args.model_calls) < 1 or (
            args.target_model_calls is not None and args.target_model_calls < 1):
        parser.error('Offset must be non-negative and limits must be positive')
    if args.score_unconfirmed_readings and not args.score:
        parser.error('--score-unconfirmed-readings requires --score')
    if args.all_targets and table_path is None and args.target_id and not all(x.startswith('all-') for x in args.target_id):
        parser.error('Without a review table, target ids look like all-SEGMENT-SENTENCE-OFFSET')
    if args.output.exists():
        parser.error('Output already exists; choose a new report path')
    source_bytes = input_path.read_bytes()
    stage_bytes = stage_path.read_bytes()
    table_bytes = table_path.read_bytes() if table_path else None
    source, stage = json.loads(source_bytes), json.loads(stage_bytes)
    if source.get('run_name') != stage.get('run_name') or source.get('source_path') != stage.get('source_path'):
        parser.error('Artifacts must come from the same run and source')
    if source.get('status') != 'succeeded' or stage.get('status') != 'succeeded' or stage.get('stage') != 'homophone-resolution':
        parser.error('Expected successful input and homophone-resolution artifacts')
    if source.get('stage') not in {'whisper', 'reviewed-transcript-corrections', 'whisperx-alignment', 'qwen-repair'}:
        parser.error('Input must be the stage immediately before homophone resolution')
    try:
        _validate_input_matches_output(source, stage, allow_review_only=True)
        from jp_learning_platform.homophone_artifact_mode import artifact_application_view
        resolved_decisions, application = artifact_application_view(stage)
        rows = []
        if table_path:
            with table_path.open(encoding='utf-8-sig', newline='') as file:
                rows = list(csv.DictReader(file))
            # Check all source coordinates, labels and reference lines before loading models.
            evaluate_review_rows(rows, {'cases': []}, source)
        segments = _context_from_payload(source['context']).document.segments
        resolved_segments = _context_from_payload(stage['context']).document.segments
        audits = tuple(HomophoneCandidateGenerationAudit(**item) for item in stage['data']['candidate_generation_audits'])
        selection_diagnostics = None
        if args.include_rejected_decisions:
            from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
            audits, selection_diagnostics = expand_rejected_decision_targets(
                segments, audits, stage['data']['decisions'], SudachiReadingAnalyzer())
        compound_diagnostics = None
        if args.include_compound_nouns:
            from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
            audits, compound_diagnostics = expand_compound_noun_targets(segments, audits, SudachiReadingAnalyzer())
        report = replay_table(segments, audits, rows, model_id=args.model_id, device=args.device, top_k=args.top_k,
                              candidate_limit=args.candidates, offset=args.offset, limit=args.limit,
                              target_ids=tuple(args.target_id), score=args.score,
                              model_call_limit=args.model_calls, target_model_call_limit=args.target_model_calls,
                              score_unconfirmed_readings=args.score_unconfirmed_readings,
                              all_targets=args.all_targets, resolved_segments=resolved_segments,
                              decisions=resolved_decisions)
        report.update(application)
        report['evaluation_basis'] = 'shadow candidate evidence; not actual text application'
        report['target_selection'] = {'include_rejected_decisions': args.include_rejected_decisions,
                                      'rejected_decision_diagnostics': selection_diagnostics,
                                      'include_compound_nouns': args.include_compound_nouns,
                                      'compound_noun_diagnostics': compound_diagnostics}
    except (ReviewEvaluationError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    report.update(input_artifact_sha256=sha256(source_bytes).hexdigest(),
                  homophone_artifact_sha256=sha256(stage_bytes).hexdigest(),
                  review_table_sha256=sha256(table_bytes).hexdigest() if table_bytes is not None else None,
                  provenance={'run_name': source['run_name'], 'source_path': source['source_path'],
                              'input_artifact': str(input_path), 'homophone_artifact': str(stage_path),
                              'review_table': str(table_path) if table_path else None, 'sudachi_environment': sudachi_environment_identity(),
                              'ginza_environment': ginza_environment_identity(),
                              'implementation_sha256': {module.__name__: sha256(Path(module.__file__).read_bytes()).hexdigest()
                                                        for module in (homophone_compound_candidates, homophone_context_candidates, homophone_resolver, homophone_shadow_audit)}})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(f"Wrote {args.output}; selected {report['selected_targets']} targets; failed {report['failed_targets']}; not run {report['not_run_targets']}; budget-limited {report['budget_limited_targets']}; model scoring calls {report['model_calls']}")
    return 1 if report['failed_targets'] else 0


if __name__ == '__main__':
    sys.exit(main())
