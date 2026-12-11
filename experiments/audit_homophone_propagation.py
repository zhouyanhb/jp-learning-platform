"""Read-only audit of document-consistency propagation in saved homophone artifacts.

For each propagated decision it lists every possible anchor and every other
decision for the same original surface. Fields that the artifact cannot show
(the rejection reason before propagation, which anchor actually triggered it,
the run's configuration) are written as `not_recoverable_from_artifact`; a
controlled replay would be needed. Counter-evidence uses the resolver's own
definition: a non-accepted decision whose original score clearly beats the
mapped candidate. These are candidates for review, not error counts. Only
recorded decisions are checked, and anchors are judged by this checkout's
default thresholds; `none_found` may mean the run used different ones.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from jp_learning_platform.homophone_artifact_mode import artifact_mode, decision_applied
from jp_learning_platform.infrastructure.homophone_resolver import (
    DEFAULT_HOMOPHONE_MIN_CANDIDATE_SCORE, DEFAULT_HOMOPHONE_SCORE_MARGIN)
from jp_learning_platform.infrastructure.pipeline_config import DEFAULT_HOMOPHONE_CONFIDENCE_POLICY_CONFIG as POLICY

PROPAGATED = 'accepted_document_consistency'
UNKNOWN = 'not_recoverable_from_artifact'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _where(decision):
    return {'segment_position': decision['segment_position'], 'sentence_index': decision['sentence_index'],
            'target_start': decision['target_start']}


def _candidate_score(decision, text):
    return next((c['score'] for c in decision['candidates'] if c['text'] == text), None)


def _counter_evidence(other, mapped_score, min_score, margin):
    """True / False / None (cannot judge): the resolver's definition, three-valued.

    Accepted decisions are not counter-evidence. For a non-accepted decision a
    missing original or mapped-candidate score makes the question unanswerable,
    which must not be reported as "not counter-evidence".
    """
    if other['accepted']:
        return False
    if other['original_score'] is None or mapped_score is None:
        return None
    return other['original_score'] >= min_score and other['original_score'] > mapped_score + margin


def audit(artifact, *, anchor_ratio=None, min_score=DEFAULT_HOMOPHONE_MIN_CANDIDATE_SCORE,
          margin=DEFAULT_HOMOPHONE_SCORE_MARGIN):
    if artifact.get('stage') != 'homophone-resolution':
        raise ValueError('Expected a homophone-resolution artifact')
    mode, _ = artifact_mode(artifact)
    anchor_ratio = POLICY.high_confidence_min_score_ratio if anchor_ratio is None else anchor_ratio
    by_original = defaultdict(list)
    for decision in artifact['data']['decisions']:
        decision_applied(decision, mode)
        by_original[decision['original_text']].append(decision)
    findings = []
    for original, decisions in sorted(by_original.items()):
        propagated = [d for d in decisions if d['accepted'] and d['reason'] == PROPAGATED]
        if not propagated:
            continue
        for decision in propagated:
            selected = decision['selected_text']
            anchors = [d for d in decisions if d['accepted'] and d['reason'] != PROPAGATED
                       and d['selected_text'] == selected and d['score_ratio'] is not None
                       and d['score_ratio'] >= anchor_ratio]
            others = []
            for other in decisions:
                if other is decision:
                    continue
                score = _candidate_score(other, selected)
                counter = _counter_evidence(other, score, min_score, margin)
                others.append({**_where(other), 'accepted': other['accepted'], 'reason': other['reason'],
                               'selected_text': other['selected_text'], 'original_score': other['original_score'],
                               'mapped_candidate_score': score, 'score_ratio': other['score_ratio'],
                               'asr_confidence': other['asr_confidence'],
                               'role': ('propagated' if other['reason'] == PROPAGATED else
                                        'anchor_candidate' if other in anchors else 'other'),
                               'counter_evidence_candidate': counter})
            own = _candidate_score(decision, selected)
            findings.append({
                **_where(decision), 'original': original, 'selected': selected,
                'asr_confidence': decision['asr_confidence'], 'score_ratio': decision['score_ratio'],
                'original_score': decision['original_score'], 'mapped_candidate_score': own,
                'conditions_visible_in_artifact': {
                    'candidate_above_original_plus_margin': (
                        None if own is None or decision['original_score'] is None
                        else own > decision['original_score'] + margin),
                    'candidate_at_least_min_score': None if own is None else own >= min_score},
                'anchor_candidates': [_where(a) for a in anchors], 'anchor_count': len(anchors),
                'anchor_status': ('none_found' if not anchors else 'unique' if len(anchors) == 1 else 'multiple'),
                'triggering_anchor': UNKNOWN, 'rejection_reason_before_propagation': UNKNOWN,
                'other_decisions_for_same_original': others,
                'counter_evidence_candidates': sum(o['counter_evidence_candidate'] is True for o in others),
                'counter_evidence_not_judgeable': sum(o['counter_evidence_candidate'] is None for o in others)})
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifact', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    artifact = json.loads(args.artifact.read_text(encoding='utf-8'))
    mode, mode_basis = artifact_mode(artifact)  # refuses unknown recorded modes
    findings = audit(artifact)
    result = {
        'scope': 'Propagated decisions in one saved artifact. Candidates for review, not error counts.',
        'run_name': artifact.get('run_name'), 'source_path': artifact.get('source_path'),
        'application_mode': mode, 'application_mode_basis': mode_basis,
        'mode_note': ('Describes the acceptance policy. In review_only artifacts the propagated '
                      'decisions were selected but not written into the transcript.'),
        'input_sha256': sha256(args.artifact), 'script_sha256': sha256(Path(__file__)),
        'thresholds_in_this_checkout': {'anchor_min_score_ratio': POLICY.high_confidence_min_score_ratio,
                                        'min_candidate_score': DEFAULT_HOMOPHONE_MIN_CANDIDATE_SCORE,
                                        'score_margin': DEFAULT_HOMOPHONE_SCORE_MARGIN,
                                        'note': 'Code defaults here; the run configuration is not recorded.'},
        'not_in_artifact': ['dependency verifier mode (enforce skips propagation)', 'rejection reason before propagation',
                            'which anchor triggered each propagation'],
        'propagated_decisions': len(findings),
        'anchor_status_counts': {status: sum(f['anchor_status'] == status for f in findings)
                                 for status in ('none_found', 'unique', 'multiple')},
        'with_counter_evidence_candidate': sum(bool(f['counter_evidence_candidates']) for f in findings),
        'with_counter_evidence_not_judgeable': sum(bool(f['counter_evidence_not_judgeable']) for f in findings),
        'findings': findings}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('propagated_decisions', 'anchor_status_counts',
                                             'with_counter_evidence_candidate',
                                             'with_counter_evidence_not_judgeable')}))


if __name__ == '__main__':
    main()
