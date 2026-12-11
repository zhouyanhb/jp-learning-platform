from copy import deepcopy

import pytest

from jp_learning_platform.homophone_review_evaluation import ReviewEvaluationError, evaluate_review_rows


def _fixture(tmp_path):
    (tmp_path / 'ref.md').write_text('席を空けてください\n', encoding='utf-8')
    text = '席を開けてください'
    source = {'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': text}]}]}}}
    audit = {'segment_position': 0, 'sentence_index': 0, 'start': 2, 'surface': '開け',
             'candidate_generation': {'status': 'completed', 'unscored_due_to_candidate_limit': 0},
             'candidates': [
                 {'text': '空け', 'score_status': 'scored', 'score': .2, 'dependency_status': 'supported',
                  'dependency_accepted': True, 'dependency_reason': 'dependency_context_supported', 'dependency_ratio': 1.5},
                 {'text': '受け', 'score_status': 'scored', 'score': .01, 'dependency_status': 'inconclusive',
                  'dependency_accepted': False, 'dependency_reason': 'dependency_context_inconclusive', 'dependency_ratio': .8},
                 {'text': '避け', 'score_status': 'candidate_limit', 'dependency_status': 'not_checked'},
                 {'text': '分け', 'score_status': 'scored', 'score': .01, 'dependency_status': 'analysis_unavailable',
                  'dependency_reason': 'dependency_analysis_unavailable'},
                 {'text': '向け', 'score_status': 'scored', 'score': .01, 'dependency_status': 'structure_stopped',
                  'dependency_reason': 'dependency_context_changed'},
             ]}
    shadow = {'cases': [{'source_sentence': text, 'reference_text': '席を空けてください', 'audit': audit}]}
    base = {'id': 'target', 'segment': '0', 'sentence_index': '0', 'start_char': '2',
            'source_sentence': text, 'target_surface': '開け', 'reference_source': 'ref.md',
            'reference_line': '1', 'reference_text': '席を空けてください', 'human_label': '',
            'assistant_reference_label': '不采用该候选'}
    rows = [{**base, 'candidate': c['text']} for c in audit['candidates']]
    rows[0]['assistant_reference_label'] = '应替换'
    rows.append({**base, 'candidate': '明け'})
    return source, shadow, rows


def test_coverage_and_reference_outcomes_are_separate(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    result = evaluate_review_rows(rows, shadow, source, root=tmp_path)
    assert result['coverage'] == {'scored': 4, 'candidate_limit': 1, 'not_generated': 1}
    assert result['dependency_status'] == {'supported': 1, 'inconclusive': 1,
                                           'not_checked': 2, 'analysis_unavailable': 1,
                                           'structure_stopped': 1}
    outcomes = {x['candidate']: x['outcome'] for x in result['rows']}
    assert outcomes == {'空け': 'supported_reference_replacement', '受け': 'inconclusive_not_a_pass',
                        '避け': 'unassessable', '分け': 'unassessable',
                        '向け': 'structure_stopped_not_scored', '明け': 'unassessable'}


def test_human_labels_are_not_inferred_from_assistant(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    report = evaluate_review_rows(rows, shadow, source, label_column='human_label', root=tmp_path)
    assert report['reference_labels'] == {'unlabelled': 6}
    assert not any(x['outcome'].startswith('supported_reference_') for x in report['rows'])
    rows[0]['human_label'] = '应保留'
    report = evaluate_review_rows(rows, shadow, source, label_column='human_label', root=tmp_path)
    assert report['rows'][0]['outcome'] == 'supported_reference_disagreement'


def test_missing_candidate_with_truncation_is_unknown_not_not_generated(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    shadow['cases'][0]['audit']['candidate_generation']['unscored_due_to_candidate_limit'] = 2
    result = evaluate_review_rows([rows[-1]], shadow, source, root=tmp_path)
    assert result['rows'][0]['coverage'] == 'generation_coverage_unknown'
    assert result['rows'][0]['outcome'] == 'unassessable'


def test_unavailable_score_and_unverified_support_are_not_passes(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    item = shadow['cases'][0]['audit']['candidates'][0]
    item['score'] = None
    row = evaluate_review_rows([rows[0]], shadow, source, root=tmp_path)['rows'][0]
    assert row['coverage'] == 'score_unavailable' and row['outcome'] == 'unassessable'
    item['score'] = .2
    item['dependency_reason'] = 'dependency_analysis_unavailable'
    row = evaluate_review_rows([rows[0]], shadow, source, root=tmp_path)['rows'][0]
    assert row['dependency_status'] == 'not_checked' and row['outcome'] == 'unassessable'


def test_mismatch_or_duplicate_fails_instead_of_guessing(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    bad = deepcopy(rows[0]); bad['start_char'] = '1'
    with pytest.raises(ReviewEvaluationError, match='target mismatch'):
        evaluate_review_rows([bad], shadow, source, root=tmp_path)
    with pytest.raises(ReviewEvaluationError, match='duplicate candidate'):
        evaluate_review_rows([rows[0], rows[0]], shadow, source, root=tmp_path)
    bad = deepcopy(rows[0]); bad['reference_text'] = '別の文'
    with pytest.raises(ReviewEvaluationError, match='Reference file/line mismatch'):
        evaluate_review_rows([bad], shadow, source, root=tmp_path)


@pytest.mark.parametrize("mode", [None, "review_only", "automatic"])
def test_cli_reads_review_table_and_checks_artifact_hashes(tmp_path, monkeypatch, mode):
    import csv
    import hashlib
    import json
    from jp_learning_platform.homophone_review_evaluation import main
    source, shadow, rows = _fixture(tmp_path)
    source.update(run_name='run', source_path='audio.mp3', status='succeeded')
    stage = deepcopy(source)
    stage.update(stage='homophone-resolution', data={'decisions': []})
    if mode is not None:
        stage['data']['application_mode'] = mode
    source_path, stage_path = tmp_path / 'input.json', tmp_path / 'stage.json'
    source_path.write_text(json.dumps(source), encoding='utf-8')
    stage_path.write_text(json.dumps(stage), encoding='utf-8')
    shadow['input_artifact_sha256'] = hashlib.sha256(source_path.read_bytes()).hexdigest()
    shadow['homophone_artifact_sha256'] = hashlib.sha256(stage_path.read_bytes()).hexdigest()
    shadow_path = tmp_path / 'shadow.json'
    shadow_path.write_text(json.dumps(shadow), encoding='utf-8')
    table = tmp_path / 'labels.csv'
    with table.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    output = tmp_path / 'report.json'
    monkeypatch.chdir(tmp_path)
    args = [str(table), str(shadow_path), '--input-artifact', str(source_path),
            '--homophone-artifact', str(stage_path), '--output', str(output)]
    assert main(args) == 0
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['coverage']['not_generated'] == 1
    assert report['outcomes']['supported_reference_replacement'] == 1
    shadow['input_artifact_sha256'] = 'wrong'
    shadow_path.write_text(json.dumps(shadow), encoding='utf-8')
    args[-1] = str(tmp_path / 'bad.json')
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2 and not (tmp_path / 'bad.json').exists()
