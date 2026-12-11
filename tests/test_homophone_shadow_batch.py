from copy import deepcopy
import csv
import json
from types import SimpleNamespace

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange
from jp_learning_platform.homophone_review_evaluation import evaluate_review_rows, main as evaluate_main
from jp_learning_platform.homophone_shadow_batch import replay_table, main
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit
from test_homophone_review_evaluation import _fixture


class Generator:
    def __init__(self):
        self.targets = []
    def inflected_lexical_candidates_for(self, target):
        self.targets.append(target.text)
        return ('空け', '受け')
    def score_for(self, *args):
        pytest.fail('coverage-only replay must not score')


class Verifier:
    def verify(self, *args):
        pytest.fail('coverage-only replay must not run dependency checks')


def test_batch_deduplicates_targets_and_evaluator_distinguishes_coverage(tmp_path):
    source, _, rows = _fixture(tmp_path)
    text = rows[0]['source_sentence']
    sentence = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(0, text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    generator = Generator()
    report = replay_table((segment,), (audit,), rows, model_id='fake', device='cpu', top_k=3,
                          candidate_limit=10, offset=0, limit=10, generator=generator, verifier=Verifier())
    assert report['selected_targets'] == 1 and generator.targets == ['開け']
    assert report['model_calls'] == 0 and report['status'] == 'completed'
    result = evaluate_review_rows(rows, report, source, root=tmp_path)
    assert result['coverage']['coverage_only'] == 2
    assert result['coverage']['not_generated'] == 4
    assert result['dependency_status'] == {'not_checked': 6}
    assert result['outcomes'] == {'unassessable': 6}


def test_batch_selection_failures_are_visible_not_passed(tmp_path):
    source, _, rows = _fixture(tmp_path)
    text = rows[0]['source_sentence']
    sentence = Sentence(text, TimeRange(0, 2), ())
    report = replay_table((Segment(0, text, sentence.time_range, (sentence,)),), (), rows,
                          model_id='fake', device='cpu', top_k=3, candidate_limit=10,
                          offset=0, limit=10, generator=Generator(), verifier=Verifier())
    assert report['status'] == 'partial_failure'
    assert report['cases'][0]['audit']['status'] == 'selection_error'
    result = evaluate_review_rows(rows, report, source, root=tmp_path)
    assert result['coverage'] == {'generation_coverage_unknown': 6}
    assert result['outcomes'] == {'unassessable': 6}


def test_batch_rejects_ambiguous_ids_and_unknown_selection(tmp_path):
    _, _, rows = _fixture(tmp_path)
    args = dict(model_id='fake', device='cpu', top_k=3, candidate_limit=10, offset=0, limit=10,
                generator=Generator(), verifier=Verifier())
    with pytest.raises(ValueError, match='Unknown target ids'):
        replay_table((), (), rows, **args, target_ids=('missing',))
    bad = deepcopy(rows); bad[1]['id'] = 'different'
    with pytest.raises(ValueError, match='Multiple target ids'):
        replay_table((), (), bad, **args)


@pytest.mark.parametrize("mode", [None, "review_only", "automatic"])
def test_cli_batch_report_flows_directly_into_evaluator_and_checks_table_hash(tmp_path, monkeypatch, mode):
    import jp_learning_platform.homophone_shadow_batch as batch
    source, _, rows = _fixture(tmp_path)
    source.update(run_name='run', source_path='audio.mp3', status='succeeded', stage='whisperx-alignment')
    stage = deepcopy(source)
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    from dataclasses import asdict
    stage.update(stage='homophone-resolution', data={'decisions': [], 'candidate_generation_audits': [asdict(audit)]})
    if mode is not None:
        stage['data']['application_mode'] = mode
    input_path, stage_path = tmp_path / 'input.json', tmp_path / 'stage.json'
    input_path.write_text(json.dumps(source), encoding='utf-8')
    stage_path.write_text(json.dumps(stage), encoding='utf-8')
    table = tmp_path / 'labels.csv'
    with table.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys()); writer.writeheader(); writer.writerows(rows)
    sentence = Sentence(rows[0]['source_sentence'], TimeRange(0, 2), ())
    segments = (Segment(0, sentence.text, sentence.time_range, (sentence,)),)
    monkeypatch.setattr(batch, '_context_from_payload', lambda payload: SimpleNamespace(document=SimpleNamespace(segments=segments)))
    monkeypatch.setattr(batch, 'BertMaskedLanguageHomophoneCandidateGenerator', lambda **kwargs: Generator())
    monkeypatch.setattr(batch, 'DependencyHomophoneVerifier', lambda: Verifier())
    monkeypatch.setattr(batch, 'sudachi_environment_identity', lambda: 'test')
    monkeypatch.setattr(batch, 'ginza_environment_identity', lambda: 'test')
    monkeypatch.chdir(tmp_path)
    report, evaluation = tmp_path / 'batch.json', tmp_path / 'evaluation.json'
    assert main([str(table), str(input_path), str(stage_path), '--output', str(report)]) == 0
    args = [str(table), str(report), '--input-artifact', str(input_path), '--homophone-artifact', str(stage_path), '--output', str(evaluation)]
    assert evaluate_main(args) == 0
    assert json.loads(evaluation.read_text())['coverage']['coverage_only'] == 2
    with table.open('a') as file:
        file.write('\n')
    args[-1] = str(tmp_path / 'wrong.json')
    with pytest.raises(SystemExit):
        evaluate_main(args)


class ScoringGenerator:
    def inflected_lexical_candidates_for(self, target):
        return ('空け',)

    def score_for(self, text, target, replacement):
        return 0.1


class SupportingVerifier:
    def verify(self, text, target, candidate, generator):
        generator.score_for(text, target, candidate)
        return SimpleNamespace(accepted=True, reason='dependency_context_supported', evidence=(), context_ratio=1.6)


def _two_target_document():
    text = '席を開けて窓を開ける'
    sentence = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(0, text, sentence.time_range, (sentence,))
    one = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    two = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 7, 9, 'inflected_candidate_not_generated')
    return segment, (one, two)


def test_all_targets_come_from_the_stage_artifact_and_use_a_shared_global_budget():
    segment, audits = _two_target_document()
    report = replay_table((segment,), audits + (HomophoneCandidateGenerationAudit(0, 0, '窓', 'まど', ('名詞',), 5, 6, 'no_same_reading_candidate'),),
                          [], model_id='fake', device='cpu', top_k=3, candidate_limit=5, offset=0, limit=10,
                          generator=ScoringGenerator(), verifier=SupportingVerifier(), all_targets=True,
                          score=True, model_call_limit=3, target_model_call_limit=3)
    assert report['target_source'] == 'stage_artifact' and report['selected_targets'] == 2
    first, second = (case['audit'] for case in report['cases'])
    assert first['status'] == 'completed' and first['model_calls'] == 3
    assert second['status'] == 'not_run' and second['budget_reason'] == 'global_budget_exhausted'
    assert first['budget_reasons'] == []
    assert second['budget_reasons'] == ['global_budget_exhausted']
    assert report['not_run_targets'] == 1 and report['model_calls'] == 3
    assert report['status'] == 'global_budget_exhausted' and report['failed_targets'] == 0


def test_coverage_mode_remains_the_default_and_never_scores():
    segment, audits = _two_target_document()
    report = replay_table((segment,), audits, [], model_id='fake', device='cpu', top_k=3, candidate_limit=5,
                          offset=0, limit=10, generator=Generator(), verifier=Verifier(), all_targets=True)
    assert report['mode'] == 'coverage_only' and report['model_calls'] == 0


def test_unconfirmed_reading_scores_only_with_the_shadow_switch_and_never_authorises_replacement(monkeypatch):
    from jp_learning_platform.infrastructure.homophone_resolver import BertMaskedLanguageHomophoneCandidateGenerator
    from jp_learning_platform.infrastructure.homophone_shadow_audit import run_shadow_audit

    class Fake(BertMaskedLanguageHomophoneCandidateGenerator):
        __slots__ = ()
        def score_for(self, text, target, replacement):
            return 0.1

    def contextual(generator, text, target):
        found = [{'text': '空け', 'reading_evidence': {'review_required': True}, 'morphology_evidence': {}},
                 {'text': '飽け', 'reading_evidence': {'review_required': False}, 'morphology_evidence': {}}]
        return found, {'status': 'completed'}
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_context_candidates.contextual_candidates', contextual)
    segment, audits = _two_target_document()
    common = dict(model_id='fake', device='cpu', top_k=3, limit=1, positions=(), target_offset=2, candidate_limit=1,
                  model_call_limit=50, generator=Fake(), verifier=SupportingVerifier())
    off = run_shadow_audit((segment,), audits, **common)['targets'][0]
    assert [c['score_status'] for c in off['candidates']] == ['reading_review_required', 'scored']
    on = run_shadow_audit((segment,), audits, **common, score_unconfirmed_readings=True)['targets'][0]
    # The unconfirmed reading takes the only scoring slot, so the other candidate is truncated.
    assert [c['score_status'] for c in on['candidates']] == ['scored', 'candidate_limit']
    unconfirmed = on['candidates'][0]
    assert unconfirmed['review_required'] is True and unconfirmed['automatic_replacement_allowed'] is False
    assert unconfirmed['score_scope'] == 'shadow_only_unconfirmed_reading'
    assert on['candidate_generation']['unconfirmed_reading_scored'] == 1 and off['candidate_generation']['unconfirmed_reading_scored'] == 0


def test_unlabelled_and_unconfirmed_results_are_counted_apart(tmp_path):
    source, _, rows = _fixture(tmp_path)
    audit = {'segment_position': 0, 'sentence_index': 0, 'start': 2, 'surface': '開け', 'status': 'completed',
             'candidate_generation': {'status': 'completed', 'unscored_due_to_candidate_limit': 0},
             'candidates': [{'text': '新規', 'score': .3, 'score_status': 'scored', 'dependency_status': 'supported',
                             'dependency_reason': 'dependency_context_supported', 'dependency_accepted': True,
                             'dependency_ratio': 1.7, 'review_required': True}]}
    shadow = {'cases': [{'id': 't', 'source_sentence': rows[0]['source_sentence'], 'audit': audit}]}
    result = evaluate_review_rows([rows[0]], shadow, source, root=tmp_path)
    unlabelled = result['unlabelled_shadow_candidates']
    assert unlabelled['total'] == 1 and unlabelled['dependency_status'] == {'supported': 1}
    assert unlabelled['supported_needing_review'][0]['candidate'] == '新規'
    assert 'supported_reference_replacement' not in result['outcomes']
    assert result['reference_labels'] == {result['rows'][0]['expectation']: 1}
    audit['status'] = 'not_run'
    assert evaluate_review_rows([rows[0]], shadow, source, root=tmp_path)['rows'][0]['coverage'] == 'target_not_run'


def test_supported_unconfirmed_reading_has_its_own_outcome_category(tmp_path):
    source, _, rows = _fixture(tmp_path)
    row = rows[0]
    audit = {'segment_position': int(row['segment']), 'sentence_index': int(row['sentence_index']),
             'start': int(row['start_char']), 'surface': row['target_surface'], 'status': 'completed',
             'candidate_generation': {'status': 'completed', 'unscored_due_to_candidate_limit': 0},
             'candidates': [{'text': row['candidate'], 'score': .3, 'score_status': 'scored',
                             'dependency_status': 'supported', 'dependency_reason': 'dependency_context_supported',
                             'dependency_accepted': True, 'dependency_ratio': 1.7, 'review_required': True}]}
    shadow = {'cases': [{'id': 't', 'source_sentence': row['source_sentence'], 'audit': audit}]}
    for label in ('应替换', '应保留'):
        labelled = dict(row, assistant_reference_label=label)
        out = evaluate_review_rows([labelled], shadow, source, root=tmp_path)['rows'][0]
        assert out['reading_unconfirmed'] is True and out['outcome'].startswith('unconfirmed_reading_supported_')


@pytest.mark.parametrize("mode", [None, "review_only", "automatic"])
def test_cli_all_targets_without_a_review_table_and_flag_validation(tmp_path, monkeypatch, capsys, mode):
    import jp_learning_platform.homophone_shadow_batch as batch
    from dataclasses import asdict
    source, _, rows = _fixture(tmp_path)
    source.update(run_name='run', source_path='audio.mp3', status='succeeded', stage='whisperx-alignment')
    stage = deepcopy(source)
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    stage.update(stage='homophone-resolution', data={'decisions': [], 'candidate_generation_audits': [asdict(audit)]})
    if mode is not None:
        stage['data']['application_mode'] = mode
    input_path, stage_path = tmp_path / 'input.json', tmp_path / 'stage.json'
    input_path.write_text(json.dumps(source), encoding='utf-8')
    stage_path.write_text(json.dumps(stage), encoding='utf-8')
    sentence = Sentence(rows[0]['source_sentence'], TimeRange(0, 2), ())
    segments = (Segment(0, sentence.text, sentence.time_range, (sentence,)),)
    monkeypatch.setattr(batch, '_context_from_payload', lambda payload: SimpleNamespace(document=SimpleNamespace(segments=segments)))
    monkeypatch.setattr(batch, 'BertMaskedLanguageHomophoneCandidateGenerator', lambda **kwargs: Generator())
    monkeypatch.setattr(batch, 'DependencyHomophoneVerifier', lambda: Verifier())
    monkeypatch.setattr(batch, 'sudachi_environment_identity', lambda: 'test')
    monkeypatch.setattr(batch, 'ginza_environment_identity', lambda: 'test')
    out = tmp_path / 'all.json'
    assert main([str(input_path), str(stage_path), '--all-targets', '--output', str(out)]) == 0
    report = json.loads(out.read_text())
    assert report['target_source'] == 'stage_artifact' and report['review_table_sha256'] is None
    assert report['cases'][0]['id'] == 'all-0-0-2'
    with pytest.raises(SystemExit):
        main([str(input_path), str(stage_path), '--output', str(tmp_path / 'x.json')])  # no table, no --all-targets
    with pytest.raises(SystemExit):
        main([str(input_path), str(stage_path), '--all-targets', '--score-unconfirmed-readings', '--output', str(tmp_path / 'y.json')])
    assert '--score-unconfirmed-readings requires --score' in capsys.readouterr().err


def test_calls_made_before_an_exception_still_count_against_the_global_budget():
    raw = []

    class Flaky:
        def inflected_lexical_candidates_for(self, target):
            return ('空け', '明け')

        def score_for(self, text, target, replacement):
            raw.append(replacement)
            if len(raw) == 3:
                raise RuntimeError('model failed mid-scoring')
            return 0.1

    class TwoCalls:
        def verify(self, text, target, candidate, generator):
            generator.score_for(text, target, candidate)
            generator.score_for(text, target, candidate)
            return SimpleNamespace(accepted=False, reason='dependency_context_inconclusive', evidence=(), context_ratio=.5)

    segment, audits = _two_target_document()
    report = replay_table((segment,), audits, [], model_id='fake', device='cpu', top_k=3, candidate_limit=5,
                          offset=0, limit=10, generator=Flaky(), verifier=TwoCalls(), all_targets=True,
                          score=True, model_call_limit=4, target_model_call_limit=4)
    first, second = (case['audit'] for case in report['cases'])
    assert first['status'] == 'execution_error' and first['model_calls'] == 3   # not recorded as 0
    assert first['budget_reasons'] is None
    assert len(raw) <= 4 and report['model_calls'] == len(raw)                   # never above the budget
    assert second['model_calls'] == len(raw) - 3
    assert report['failed_targets'] == 1


def test_unconfirmed_reading_scored_counts_actual_scores_not_the_plan(monkeypatch):
    from jp_learning_platform.infrastructure.homophone_resolver import BertMaskedLanguageHomophoneCandidateGenerator
    from jp_learning_platform.infrastructure.homophone_shadow_audit import run_shadow_audit

    class Fake(BertMaskedLanguageHomophoneCandidateGenerator):
        __slots__ = ()
        def score_for(self, text, target, replacement):
            return 0.1

    def contextual(generator, text, target):
        item = lambda t: {'text': t, 'reading_evidence': {'review_required': True}, 'morphology_evidence': {}}
        return [item('空け'), item('明け')], {'status': 'completed'}
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_context_candidates.contextual_candidates', contextual)
    segment, audits = _two_target_document()
    row = run_shadow_audit((segment,), audits, model_id='fake', device='cpu', top_k=3, limit=1, positions=(),
                           target_offset=2, candidate_limit=2, model_call_limit=1, generator=Fake(),
                           verifier=SupportingVerifier(), score_unconfirmed_readings=True)['targets'][0]
    generation = row['candidate_generation']
    assert generation['unconfirmed_reading_selected'] == 2          # planned
    assert generation['unconfirmed_reading_scored'] == 0            # budget ended after the original-score call
    assert [c['score_status'] for c in row['candidates']] == ['global_budget_exhausted'] * 2


def test_rows_without_a_label_in_the_chosen_column_stay_in_the_review_list(tmp_path):
    source, _, rows = _fixture(tmp_path)
    row = dict(rows[0], human_label='', assistant_reference_label='应替换')
    audit = {'segment_position': int(row['segment']), 'sentence_index': int(row['sentence_index']),
             'start': int(row['start_char']), 'surface': row['target_surface'], 'status': 'completed',
             'candidate_generation': {'status': 'completed', 'unscored_due_to_candidate_limit': 0},
             'candidates': [{'text': row['candidate'], 'score': .3, 'score_status': 'scored',
                             'dependency_status': 'supported', 'dependency_reason': 'dependency_context_supported',
                             'dependency_accepted': True, 'dependency_ratio': 1.7, 'review_required': False,
                             'reading_evidence': {'review_required': False}},
                            {'text': '無関係', 'score': .3, 'score_status': 'scored', 'dependency_status': 'inconclusive',
                             'dependency_reason': 'dependency_context_inconclusive', 'dependency_accepted': False,
                             'dependency_ratio': .9, 'review_required': True}]}
    shadow = {'cases': [{'id': 't', 'source_sentence': row['source_sentence'], 'audit': audit}]}
    by_assistant = evaluate_review_rows([row], shadow, source, root=tmp_path)['unlabelled_shadow_candidates']
    assert by_assistant['by_row_state']['row_without_label']['total'] == 0   # labelled by the assistant column
    result = evaluate_review_rows([row], shadow, source, label_column='human_label', root=tmp_path)
    unlabelled = result['unlabelled_shadow_candidates']
    assert unlabelled['by_row_state']['row_without_label']['dependency_status'] == {'supported': 1}
    assert unlabelled['by_row_state']['no_review_row']['dependency_status'] == {'inconclusive': 1}
    assert unlabelled['supported_needing_review'][0]['row_state'] == 'row_without_label'
    assert 'supported_reference_replacement' not in result['outcomes']
    # Nothing is called confirmed: audio is never checked, so groups say what is known.
    assert result['dependency_status_by_reading'] == {
        'review_required': {}, 'context_match_no_audio': {'supported': 1}, 'unknown': {}}
    assert result['rows'][0]['reading_state'] == 'context_match_no_audio'


def test_unknown_reading_evidence_is_not_called_confirmed(tmp_path):
    source, _, rows = _fixture(tmp_path)
    result = evaluate_review_rows(rows, {'cases': []}, source, root=tmp_path)
    assert set(r['reading_state'] for r in result['rows']) == {'unknown'}
    assert result['dependency_status_by_reading']['unknown'] == {'not_checked': len(rows)}


def test_budget_remaining_across_many_targets_keeps_scoring_and_status_reflects_it():
    text = '席を開けて' * 5
    sentence = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(0, text, sentence.time_range, (sentence,))
    audits = tuple(HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 5 * i + 2, 5 * i + 4,
                                                     'inflected_candidate_not_generated') for i in range(5))
    calls = []

    class Counting:
        def inflected_lexical_candidates_for(self, target):
            return ('空け',)
        def score_for(self, text, target, replacement):
            calls.append(target.start)
            return 0.1

    class OneMore:
        def verify(self, text, target, candidate, generator):
            generator.score_for(text, target, candidate)
            return SimpleNamespace(accepted=False, reason='dependency_context_inconclusive', evidence=(), context_ratio=.5)

    # Each target needs 3 calls (original, candidate, one neighbour).
    report = replay_table((segment,), audits, [], model_id='fake', device='cpu', top_k=3, candidate_limit=5,
                          offset=0, limit=10, generator=Counting(), verifier=OneMore(), all_targets=True,
                          score=True, model_call_limit=10, target_model_call_limit=3)
    statuses = [c['audit']['status'] for c in report['cases']]
    assert statuses == ['completed', 'completed', 'completed', 'partial_budget', 'not_run']
    assert [c['audit']['budget_reasons'] for c in report['cases']] == [[], [], [], ['global_budget_exhausted'], ['global_budget_exhausted']]
    assert [c['audit']['model_calls'] for c in report['cases']] == [3, 3, 3, 1, 0]
    assert len(calls) == 10 == report['model_calls']
    assert report['status'] == 'global_budget_exhausted' and report['not_run_targets'] == 1 and report['budget_limited_targets'] == 1
    ample = replay_table((segment,), audits, [], model_id='fake', device='cpu', top_k=3, candidate_limit=5,
                         offset=0, limit=10, generator=Counting(), verifier=OneMore(), all_targets=True,
                         score=True, model_call_limit=15, target_model_call_limit=3)
    assert ample['status'] == 'completed' and ample['model_calls'] == 15 and ample['not_run_targets'] == 0


def test_per_target_budget_exhaustion_does_not_claim_global_exhaustion():
    segment, audits = _two_target_document()
    report = replay_table((segment,), audits, [], model_id='fake', device='cpu', top_k=3,
                          candidate_limit=5, offset=0, limit=10, generator=ScoringGenerator(),
                          verifier=SupportingVerifier(), all_targets=True, score=True,
                          model_call_limit=10, target_model_call_limit=1)
    assert report['status'] == 'target_budget_exhausted'
    assert report['model_calls'] == 2 and report['not_run_targets'] == 0
    assert report['target_budget_limited_targets'] == 2
    assert all(case['audit']['budget_reasons'] == ['target_budget_exhausted'] for case in report['cases'])
    assert report['global_budget_limited_targets'] == 0


def test_pending_label_keeps_supported_candidate_in_review_queue(tmp_path):
    source, shadow, rows = _fixture(tmp_path)
    row = dict(rows[0], assistant_reference_label='待确认')
    result = evaluate_review_rows([row], shadow, source, root=tmp_path)
    assert result['reference_labels'] == {'pending': 1}
    assert result['rows'][0]['outcome'] == 'unassessable'
    unlabelled = result['unlabelled_shadow_candidates']
    assert unlabelled['by_row_state']['pending_review']['dependency_status'] == {'supported': 1}
    assert unlabelled['supported_needing_review'][0]['row_state'] == 'pending_review'
