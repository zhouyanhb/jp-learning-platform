"""Consumers must distinguish policy selection, applied text and shadow evidence."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.audit_accepted_homophones import inventory
from jp_learning_platform.homophone_artifact_mode import artifact_application_view
from jp_learning_platform.homophone_dependency_evaluation import evaluate_cases
from jp_learning_platform.homophone_shadow_evaluation import _evaluate_sample
from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output


def pair(mode='review_only', applied=False):
    text = '前年の資料'
    sentence = {'text': text, 'time_range': {'start_seconds': 0., 'end_seconds': 2.}, 'words': []}
    source = {'status': 'succeeded', 'stage': 'whisperx-alignment', 'run_name': 'one', 'source_path': 'one.mp3',
              'context': {'document': {'segments': [{'position': 0, 'text': text, 'time_range': sentence['time_range'],
                                                    'sentences': [sentence]}]}}}
    stage = deepcopy(source)
    stage['stage'] = 'homophone-resolution'
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 0, 'target_end': 2,
                'original_text': '前年', 'selected_text': '全年分', 'accepted': True, 'applied': applied,
                'reason': 'accepted_same_reading_context'}
    stage['data'] = {'application_mode': mode, 'decisions': [decision], 'candidate_generation_audits': []}
    if applied:
        stage['context']['document']['segments'][0]['sentences'][0]['text'] = '全年分の資料'
    return source, stage


def case(expected='replace'):
    return {'id': 'x', 'sentence_contains': '前年の資料', 'surface': '前年', 'expected': expected,
            'expected_text': '全年分'}


def save_pair(tmp_path, source, stage):
    a, b = tmp_path/'02.json', tmp_path/'04.json'
    a.write_text(json.dumps(source, ensure_ascii=False))
    b.write_text(json.dumps(stage, ensure_ascii=False))
    return a, b


def test_dependency_separates_policy_agreement_from_application():
    source, stage = pair()
    selected = evaluate_cases(stage, [case()], source)[0]
    assert selected.policy_passed is True and selected.passed is False
    assert selected.accepted is True and selected.applied is False
    assert selected.stage == 'selected_not_applied'
    assert selected.application_mode == 'review_only'
    kept = evaluate_cases(stage, [case('keep')], source)[0]
    assert kept.passed is True and kept.policy_passed is False
    assert stage['data']['decisions'][0]['applied'] is False  # never mutate saved decisions


@pytest.mark.parametrize('mode', ['automatic', 'legacy'])
def test_dependency_automatic_and_legacy_keep_actual_semantics(mode):
    source, stage = pair('automatic', True)
    if mode == 'legacy':
        stage['data'].pop('application_mode')
        stage['data']['decisions'][0].pop('applied')
    result = evaluate_cases(stage, [case()], source)[0]
    assert result.passed and result.policy_passed and result.applied
    assert result.stage == 'replaced'
    assert result.application_mode == ('automatic' if mode == 'automatic' else 'legacy_unrecorded')


@pytest.mark.parametrize('mode,applied', [('review_only', False), ('automatic', False), ('automatic', True)])
def test_inventory_rebuilds_all_edits_and_labels_prospective_context(tmp_path, mode, applied):
    source, stage = pair(mode, applied)
    # Both edits refer to original coordinates, even though the first changes length.
    stage['data']['decisions'].append({**stage['data']['decisions'][0], 'target_start': 3, 'target_end': 5,
                                      'original_text': '資料', 'selected_text': '書類'})
    actual = '全年分の書類' if applied else '前年の資料'
    stage['context']['document']['segments'][0]['sentences'][0]['text'] = actual
    rows, meta = inventory(*save_pair(tmp_path, source, stage))
    assert len(rows) == 2
    assert all(r['expected_replacement_context'] == actual for r in rows)
    assert all(r['prospective_policy_context'] == '全年分の書類' for r in rows)
    assert all(r['applied'] is applied for r in rows)
    assert meta['applied_count'] == (2 if applied else 0)
    assert meta['application_mode'] == mode


def test_review_only_missing_applied_is_resolved_without_mutation(tmp_path):
    source, stage = pair()
    stage['data']['decisions'][0].pop('applied')
    rows, meta = inventory(*save_pair(tmp_path, source, stage))
    assert rows[0]['applied'] is False
    assert meta['decision_application_basis'] == {'recorded_mode': 1}
    assert 'applied' not in stage['data']['decisions'][0]


@pytest.mark.parametrize('broken', ['unknown_mode', 'contradiction', 'automatic_missing', 'nonboolean'])
def test_all_readers_reject_unknown_or_inconsistent_application(tmp_path, broken):
    source, stage = pair()
    if broken == 'unknown_mode':
        stage['data']['application_mode'] = 'future'
    elif broken == 'contradiction':
        stage['data']['decisions'][0]['applied'] = True
    elif broken == 'automatic_missing':
        stage['data']['application_mode'] = 'automatic'
        stage['data']['decisions'][0].pop('applied')
    else:
        stage['data']['decisions'][0]['applied'] = 'false'
    a, b = save_pair(tmp_path, source, stage)
    (tmp_path/'04_homophone_resolution.json').write_bytes(b.read_bytes())
    sample = {'id': 's', 'strategy': 'inflected', 'surface': '前年', 'time_range': {'start_seconds': 0, 'end_seconds': 2}}
    for read in [lambda: evaluate_cases(stage, [], source), lambda: inventory(a, b),
                 lambda: _validate_input_matches_output(source, stage, allow_review_only=True),
                 lambda: _evaluate_sample(sample, tmp_path)]:
        with pytest.raises(ValueError):
            read()


def test_mismatched_review_only_output_is_rejected(tmp_path):
    source, stage = pair()
    stage['context']['document']['segments'][0]['sentences'][0]['text'] = '全年分の資料'
    with pytest.raises(ValueError, match='Input is not'):
        inventory(*save_pair(tmp_path, source, stage))
    assert evaluate_cases(stage, [case()], source)[0].status == 'output_decision_mismatch'


def test_shadow_candidate_report_accepts_review_only_without_claiming_application(tmp_path):
    _, stage = pair()
    stage['data']['shadow_candidates'] = [{'segment_position': 0, 'strategy': 'inflected', 'surface': '前年',
                                          'candidates': ['全年分'], 'relative_acceptance_status': 'accepted',
                                          'accepted_candidate': '全年分'}]
    (tmp_path/'04_homophone_resolution.json').write_text(json.dumps(stage))
    sample = {'id': 'x', 'strategy': 'inflected', 'surface': '前年', 'expected_candidate': '全年分', 'time_range': {'start_seconds': 0, 'end_seconds': 2}}
    result = _evaluate_sample(sample, tmp_path)
    assert result['status'] == 'generated'
    assert result['application_mode'] == 'review_only'
    assert 'not applied text' in result['evaluation_basis']


def test_replay_entrypoint_passes_resolved_unapplied_decisions(tmp_path, monkeypatch):
    from jp_learning_platform import homophone_shadow_replay as replay
    source, stage = pair()
    stage['data']['decisions'][0].pop('applied')
    a, b = save_pair(tmp_path, source, stage)
    monkeypatch.setattr(replay, '_context_from_payload', lambda _: SimpleNamespace(document=SimpleNamespace(segments=())))
    observed = []
    def run(*args, **kwargs):
        observed.extend(kwargs['decisions'])
        return {'targets': [], 'selected_targets': 0, 'model_calls': 0}
    monkeypatch.setattr(replay, 'run_shadow_audit', run)
    dest = tmp_path/'report.json'
    assert replay.main([str(a), str(b), '--segment', '0', '--output', str(dest)]) == 0
    assert observed[0]['applied'] is False
    assert json.loads(dest.read_text())['application_mode'] == 'review_only'


def test_review_only_output_offset_does_not_shift_for_unapplied_selection():
    source, stage = pair()
    stage['data']['decisions'].append({**stage['data']['decisions'][0], 'target_start': 3, 'target_end': 5,
                                      'original_text': '資料', 'selected_text': '書類'})
    target = {'id': 'second', 'sentence_contains': '前年の資料', 'surface': '資料',
              'expected': 'replace', 'expected_text': '書類'}
    result = evaluate_cases(stage, [target])[0]
    assert result.policy_passed and not result.passed
    assert result.selected_text == '書類'
