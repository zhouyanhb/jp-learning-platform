"""Evaluate a labelled review table against saved independent shadow evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
from jp_learning_platform.infrastructure.dependency_homophone_verifier import item_dependency_state


class ReviewEvaluationError(ValueError):
    """Review rows or their provenance cannot be matched safely."""


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _target_key(position, sentence, start, surface):
    return (int(position), int(sentence), int(start), str(surface))


def _shadow_targets(report):
    cases = report.get('cases')
    if not isinstance(cases, list):
        raise ReviewEvaluationError('Expected a multi-target shadow sample with cases.')
    targets = {}
    for case in cases:
        audit = case['audit']
        key = _target_key(audit['segment_position'], audit['sentence_index'], audit['start'], audit['surface'])
        if key in targets:
            raise ReviewEvaluationError(f'Duplicate shadow target: {key}')
        targets[key] = (case, audit)
    return targets


READING_REVIEW_REQUIRED = 'review_required'
READING_CONTEXT_MATCH = 'context_match_no_audio'   # in-sentence readings agree; never confirmed against audio
READING_UNKNOWN = 'unknown'                        # not generated, not run, or an older report without reading evidence


def _reading_state(audit, surface):
    for item in audit.get('candidates', ()):
        if item.get('text') == surface:
            if item.get('review_required') is True:
                return READING_REVIEW_REQUIRED
            if isinstance(item.get('reading_evidence'), dict) and item.get('review_required') is False:
                return READING_CONTEXT_MATCH
    return READING_UNKNOWN


def _classify_candidate(audit, surface):
    if audit.get('status') == 'not_run':
        return 'target_not_run', 'not_checked', None
    if audit.get('status') == 'target_changed_by_formal_correction':
        return 'target_changed_by_formal_correction', 'not_checked', None
    candidates = [item for item in audit.get('candidates', ()) if item.get('text') == surface]
    if len(candidates) > 1:
        raise ReviewEvaluationError('Duplicate candidate in shadow audit.')
    if not candidates:
        generation = audit.get('candidate_generation', {})
        if generation.get('status') == 'compound_decomposition_needs_review':
            return 'decomposition_needs_review', 'not_checked', None
        if generation.get('status') == 'completed' and generation.get('unscored_due_to_candidate_limit') == 0:
            return 'not_generated', 'not_checked', None
        return 'generation_coverage_unknown', 'not_checked', None
    item = candidates[0]
    score_status = item.get('score_status')
    if score_status != 'scored':
        return str(score_status or 'score_status_unknown'), 'not_checked', None
    score = item.get('score')
    if not isinstance(score, (int, float)) or isinstance(score, bool) or not isfinite(score):
        return 'score_unavailable', 'not_checked', None
    dependency = item_dependency_state(item)
    reason = item.get('dependency_reason')
    if dependency in {'supported', 'inconclusive'}:
        ratio = item.get('dependency_ratio')
        if not isinstance(ratio, (int, float)) or isinstance(ratio, bool) or not isfinite(ratio):
            dependency = 'not_checked'
    return 'scored', dependency, reason


def _by_reading(rows):
    """Dependency status counts by reading evidence. No candidate is "confirmed":
    nothing here checks audio, so the groups are review-required, context-match
    without audio confirmation, and unknown."""
    return {state: dict(Counter(r['dependency_status'] for r in rows if r['reading_state'] == state))
            for state in (READING_REVIEW_REQUIRED, READING_CONTEXT_MATCH, READING_UNKNOWN)}


def evaluate_review_rows(rows, shadow_report, source_artifact, *, label_column='assistant_reference_label', root=Path('.')):
    """Match exact source coordinates and candidate evidence; never infer missing checks."""
    if label_column not in {'assistant_reference_label', 'human_label'}:
        raise ReviewEvaluationError('Unsupported label column.')
    targets = _shadow_targets(shadow_report)
    segments = {int(s['position']): s for s in source_artifact['context']['document']['segments']}
    labels = {'应替换': 'replace', '应保留': 'do_not_use_candidate', '不采用该候选': 'do_not_use_candidate',
              '可接受变体': 'acceptable_variant', '待确认': 'pending'}
    seen = set()
    results = []
    reference_cache = {}
    for line_number, row in enumerate(rows, 2):
        try:
            key = _target_key(row['segment'], row['sentence_index'], row['start_char'], row['target_surface'])
            candidate = row['candidate'].strip()
            segment = segments[key[0]]
            text = segment['sentences'][key[1]]['text']
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ReviewEvaluationError(f'Invalid row or source location at CSV line {line_number}.') from error
        if not candidate or (key, candidate) in seen:
            raise ReviewEvaluationError(f'Missing or duplicate candidate at CSV line {line_number}.')
        seen.add((key, candidate))
        if row['source_sentence'] != text or text[key[2]:key[2]+len(key[3])] != key[3]:
            raise ReviewEvaluationError(f'Source text or target mismatch at CSV line {line_number}.')
        reference_name = row.get('reference_source', '').strip()
        if label_column == 'assistant_reference_label' and row.get(label_column, '').strip() and not reference_name:
            raise ReviewEvaluationError(f'Missing reference source at CSV line {line_number}.')
        if reference_name:
            reference_path = (root / reference_name).resolve()
            root_path = root.resolve()
            if not reference_path.is_relative_to(root_path):
                raise ReviewEvaluationError(f'Reference outside workspace at CSV line {line_number}.')
            try:
                if reference_path not in reference_cache:
                    reference_cache[reference_path] = reference_path.read_text(encoding='utf-8').splitlines()
                ref_index = int(row['reference_line']) - 1
                if ref_index < 0 or reference_cache[reference_path][ref_index] != row['reference_text']:
                    raise ValueError('reference differs')
            except (OSError, ValueError, IndexError, KeyError) as error:
                raise ReviewEvaluationError(f'Reference file/line mismatch at CSV line {line_number}.') from error
        pair = targets.get(key)
        if pair is None:
            coverage, dependency, reason = 'target_not_audited', 'not_checked', None
            reading_state, unconfirmed = READING_UNKNOWN, False
        else:
            case, audit = pair
            if case.get('source_sentence') != text:
                raise ReviewEvaluationError(f'Shadow source mismatch at CSV line {line_number}.')
            if case.get('reference_text') is not None and case['reference_text'] != row.get('reference_text'):
                raise ReviewEvaluationError(f'Reference differs from shadow sample at CSV line {line_number}.')
            coverage, dependency, reason = _classify_candidate(audit, candidate)
            reading_state = _reading_state(audit, candidate)
            unconfirmed = reading_state == READING_REVIEW_REQUIRED
        label = row.get(label_column, '').strip()
        if label and label not in labels:
            raise ReviewEvaluationError(f'Unknown label at CSV line {line_number}: {label}')
        expectation = labels.get(label, 'unlabelled')
        # An inconclusive dependency result is abstention, not a semantic rejection.
        outcome = 'unassessable'
        if coverage == 'scored' and dependency == 'supported':
            if expectation == 'replace': outcome = 'supported_reference_replacement'
            elif expectation == 'do_not_use_candidate': outcome = 'supported_reference_disagreement'
            elif expectation == 'acceptable_variant': outcome = 'supported_acceptable_variant'
            if unconfirmed and outcome != 'unassessable':
                # A model score cannot confirm a dictionary reading: counted apart.
                outcome = 'unconfirmed_reading_' + outcome
        elif coverage == 'scored' and dependency == 'inconclusive':
            outcome = 'inconclusive_not_a_pass'
        elif coverage == 'scored' and dependency == 'structure_stopped':
            outcome = 'structure_stopped_not_scored'
        results.append({'csv_line': line_number, 'target_id': row['id'], 'segment': key[0],
                        'sentence_index': key[1], 'start_char': key[2], 'surface': key[3],
                        'candidate': candidate, 'label': label or None, 'label_source': label_column,
                        'expectation': expectation, 'coverage': coverage, 'dependency_status': dependency,
                        'dependency_reason': reason, 'reading_unconfirmed': unconfirmed, 'reading_state': reading_state, 'outcome': outcome})
    # Which review rows carry a label in the column being evaluated. A row with an
    # empty label is not labelled, and a candidate with no row at all is a
    # different case: both stay out of positives/negatives but are reported apart.
    row_state = {(_target_key(r['segment'], r['sentence_index'], r['start_char'], r['surface']), r['candidate']):
                 ('pending_review' if r['expectation'] == 'pending' else
                  'labelled' if r['label'] else 'row_without_label') for r in results}
    unlabelled = {'row_without_label': Counter(), 'pending_review': Counter(), 'no_review_row': Counter()}
    unlabelled_supported = []
    for key, (case, audit) in targets.items():
        for item in audit.get('candidates', ()):
            state_of_row = row_state.get((key, item.get('text')), 'no_review_row')
            if state_of_row == 'labelled':
                continue
            state = item_dependency_state(item) if item.get('score_status') == 'scored' else 'not_checked'
            unlabelled[state_of_row][state] += 1
            if state == 'supported':
                unlabelled_supported.append({'target_id': case.get('id'), 'segment': key[0], 'sentence_index': key[1],
                                             'start_char': key[2], 'surface': key[3], 'candidate': item['text'],
                                             'dependency_ratio': item.get('dependency_ratio'),
                                             'row_state': state_of_row,
                                             'reading_unconfirmed': item.get('review_required') is True})
    coverage = Counter(r['coverage'] for r in results)
    dependency = Counter(r['dependency_status'] for r in results)
    outcomes = Counter(r['outcome'] for r in results)
    by_expectation = {}
    for expectation in sorted({r['expectation'] for r in results}):
        selected = [r for r in results if r['expectation'] == expectation]
        by_expectation[expectation] = {
            'total': len(selected),
            'coverage': dict(Counter(r['coverage'] for r in selected)),
            'dependency_status': dict(Counter(r['dependency_status'] for r in selected)),
            'dependency_status_by_reading': _by_reading(selected),
            'outcomes': dict(Counter(r['outcome'] for r in selected)),
        }
    return {'label_column': label_column, 'total_rows': len(results), 'target_count': len({(r['segment'], r['sentence_index'], r['start_char'], r['surface']) for r in results}),
            'reference_labels': dict(Counter(r['expectation'] for r in results)),
            'coverage': dict(coverage), 'dependency_status': dict(dependency),
            'outcomes': dict(outcomes), 'by_expectation': by_expectation,
            # Audited candidates with no review row are neither positives nor negatives.
            'unlabelled_shadow_candidates': {
                'total': sum(sum(v.values()) for v in unlabelled.values()),
                'dependency_status': dict(sum(unlabelled.values(), Counter())),
                'by_row_state': {k: {'total': sum(v.values()), 'dependency_status': dict(v)} for k, v in unlabelled.items()},
                'supported_needing_review': unlabelled_supported},
            'dependency_status_by_reading': _by_reading(results),
            'rows': results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review_table', type=Path)
    parser.add_argument('shadow_report', type=Path)
    parser.add_argument('--input-artifact', type=Path, required=True)
    parser.add_argument('--homophone-artifact', type=Path, required=True)
    parser.add_argument('--label-column', choices=('assistant_reference_label', 'human_label'), default='assistant_reference_label')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('Output already exists; choose a new report path')
    source = json.loads(args.input_artifact.read_text(encoding='utf-8'))
    stage = json.loads(args.homophone_artifact.read_text(encoding='utf-8'))
    shadow = json.loads(args.shadow_report.read_text(encoding='utf-8'))
    if shadow.get('input_artifact_sha256') != _digest(args.input_artifact) or shadow.get('homophone_artifact_sha256') != _digest(args.homophone_artifact):
        parser.error('Shadow report provenance does not match the stage artifacts')
    if shadow.get('review_table_sha256') is not None and shadow['review_table_sha256'] != _digest(args.review_table):
        parser.error('Shadow report provenance does not match the review table')
    if source.get('run_name') != stage.get('run_name') or source.get('source_path') != stage.get('source_path'):
        parser.error('Stage artifacts must come from the same run and source')
    if source.get('status') != 'succeeded' or stage.get('status') != 'succeeded' or stage.get('stage') != 'homophone-resolution':
        parser.error('Expected successful input and homophone stage artifacts')
    try:
        _validate_input_matches_output(source, stage, allow_review_only=True)
        with args.review_table.open(encoding='utf-8-sig', newline='') as file:
            rows = list(csv.DictReader(file))
        report = evaluate_review_rows(rows, shadow, source, label_column=args.label_column)
    except (ReviewEvaluationError, ValueError) as error:
        parser.error(str(error))
    from jp_learning_platform.homophone_artifact_mode import artifact_application_view
    _, application = artifact_application_view(stage)
    report.update(application)
    report['evaluation_basis'] = 'labelled shadow evidence; not applied transcript correctness'
    report['provenance'] = {'review_table': str(args.review_table), 'review_table_sha256': _digest(args.review_table),
                            'shadow_report': str(args.shadow_report), 'shadow_report_sha256': _digest(args.shadow_report),
                            'input_artifact_sha256': _digest(args.input_artifact), 'homophone_artifact_sha256': _digest(args.homophone_artifact)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(f"Rows: {report['total_rows']}; targets: {report['target_count']}; label source: {report['label_column']}")
    print('Candidate coverage:', json.dumps(report['coverage'], ensure_ascii=False, sort_keys=True))
    print('Dependency status:', json.dumps(report['dependency_status'], ensure_ascii=False, sort_keys=True))
    print('Reference vs evidence (inconclusive and unassessable are not passes):', json.dumps(report['outcomes'], ensure_ascii=False, sort_keys=True))
    print('Unlabelled shadow candidates (not counted as positives or negatives):', json.dumps(report['unlabelled_shadow_candidates']['by_row_state'], ensure_ascii=False, sort_keys=True))
    print('Dependency status by reading confirmation:', json.dumps(report['dependency_status_by_reading'], ensure_ascii=False, sort_keys=True))
    print('Report generation completed; exit status does not indicate evaluation passed.')
    print(f'Wrote {args.output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
