from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange
from jp_learning_platform.infrastructure.homophone_shadow_audit import run_shadow_audit
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit, HomophoneResolutionRequest
from test_homophone_resolver import FakeAnalyzer, FakeCandidateGenerator
from jp_learning_platform.infrastructure.homophone_resolver import BertHomophoneResolver


def test_bounded_shadow_audit_records_budget_and_selection():
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ('空け', '明け', '飽け')
        def score_for(self, text, target, replacement):
            return 0.2
    class Verifier:
        def verify(self, text, target, candidate, generator):
            generator.score_for(text, target, candidate)
            generator.score_for(text, target, candidate)
            return SimpleNamespace(accepted=True, reason='supported', evidence=(), context_ratio=2.0)
    sentence = Sentence('席を開けて', TimeRange(0, 2), ())
    seg = Segment(0, sentence.text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    result = run_shadow_audit((seg,), (audit, replace(audit, segment_position=1)),
                              model_id='fake', device='cpu', top_k=3, limit=1,
                              positions=(0,), candidate_limit=2, model_call_limit=3,
                              generator=Generator(), verifier=Verifier())
    assert result['model_calls'] == 3
    assert result['targets'][0]['candidates'][0]['dependency_status'] == 'not_checked'
    assert result['targets'][0]['candidates'][0]['dependency_budget_reason'] == 'global_budget_exhausted'
    assert result['targets'][0]['budget_reasons'] == ['global_budget_exhausted']
    assert result['targets'][0]['candidates'][1]['score_status'] == 'global_budget_exhausted'
    assert result['target_counts']['not_selected'] == 1


def test_shadow_audit_runs_after_formal_result_without_changing_it(monkeypatch):
    import random
    called = []
    def audit(*args, **kwargs):
        random.random()
        called.append(True)
        return {'targets': [], 'model_calls': 0}
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_shadow_audit.run_shadow_audit', audit)
    sentence = Sentence('席です', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    request = HomophoneResolutionRequest(Path('audio.mp3'), Path('.'), 'test', (segment,))
    def resolver(limit):
        return BertHomophoneResolver(analyzer=FakeAnalyzer({}, {}), candidate_generator=FakeCandidateGenerator({}, {}), independent_shadow_limit=limit)
    before = resolver(0).resolve(request)
    state = random.getstate()
    after = resolver(1).resolve(request)
    assert random.getstate() == state
    assert called and after.independent_shadow_audit is not None
    assert before.segments == after.segments
    assert before.decisions == after.decisions
    assert before.candidate_generation_audits == after.candidate_generation_audits
    assert before.shadow_candidates == after.shadow_candidates


def test_shadow_arguments_require_resolver_and_positive_target_limit(tmp_path, capsys):
    from jp_learning_platform.__main__ import main
    assert main(['transcribe', str(tmp_path / 'missing.mp3'), '--homophone-shadow-audit-limit', '1']) == 1
    assert 'requires --enable-homophone-resolver' in capsys.readouterr().err
    assert main(['transcribe', str(tmp_path / 'missing.mp3'), '--enable-homophone-resolver', '--homophone-shadow-audit-segment', '1']) == 1
    assert 'positive target limit' in capsys.readouterr().err


def test_exact_shadow_selectors_prevent_first_target_misidentification():
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ()

    sentence = Sentence('席を開けて窓を開ける', TimeRange(0, 3), ())
    seg = Segment(218, sentence.text, sentence.time_range, (sentence,))
    first = HomophoneCandidateGenerationAudit(218, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    second = replace(first, target_start=7, target_end=9)
    options = dict(model_id='fake', device='cpu', top_k=3, limit=1, positions=(218,),
                   candidate_limit=2, model_call_limit=3, generator=Generator())
    result = run_shadow_audit((seg,), (first, second), **options, target_offset=7, target_surface='開け', sentence_index=0)
    assert len(result['targets']) == 1
    assert result['targets'][0]['status'] == 'no_candidates_after_reading_filter'
    assert result['targets'][0]['start'] == 7
    with pytest.raises(ValueError, match='match 2 targets'):
        run_shadow_audit((seg,), (first, second), **options, target_surface='開け')
    with pytest.raises(ValueError, match='No shadow target'):
        run_shadow_audit((seg,), (first, second), **options, target_offset=8)


def test_replay_rejects_mismatched_input_context():
    from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
    source = {'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': '席を開ける'}]}]}}}
    output = {'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': '席を空ける'}]}]}},
              'data': {'decisions': [{'segment_position': 0, 'sentence_index': 0, 'accepted': True,
                                      'target_start': 2, 'target_end': 4, 'original_text': '開け', 'selected_text': '空け'}]}}
    _validate_input_matches_output(source, output)
    source['context']['document']['segments'][0]['sentences'][0]['text'] = '窓を開ける'
    with pytest.raises(ValueError, match='not the homophone stage input'):
        _validate_input_matches_output(source, output)


def test_audit_error_preserves_formal_result_and_records_warning(monkeypatch, caplog):
    import random
    import numpy as np
    import torch
    from jp_learning_platform.infrastructure.homophone_shadow_audit import ShadowSelectionError

    def fail(*args, **kwargs):
        random.random()
        np.random.random()
        torch.rand(1)
        raise ShadowSelectionError('No shadow target matches the supplied selectors.')

    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_shadow_audit.run_shadow_audit', fail)
    sentence = Sentence('席です', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    request = HomophoneResolutionRequest(Path('audio.mp3'), Path('.'), 'test', (segment,))
    def resolver(limit):
        return BertHomophoneResolver(analyzer=FakeAnalyzer({}, {}), candidate_generator=FakeCandidateGenerator({}, {}), independent_shadow_limit=limit)
    baseline = resolver(0).resolve(request)
    random_state = random.getstate()
    numpy_state = np.random.get_state()
    torch_state = torch.random.get_rng_state().clone()
    result = resolver(1).resolve(request)
    assert random.getstate() == random_state
    assert np.array_equal(np.random.get_state()[1], numpy_state[1])
    assert torch.equal(torch.random.get_rng_state(), torch_state)
    assert result.segments == baseline.segments
    assert result.decisions == baseline.decisions
    assert result.candidate_generation_audits == baseline.candidate_generation_audits
    assert result.shadow_candidates == baseline.shadow_candidates
    assert result.independent_shadow_audit['status'] == 'selection_error'
    assert result.independent_shadow_audit['error']['type'] == 'ShadowSelectionError'
    assert 'shadow audit: selection_error' in caplog.text


def test_each_target_has_its_own_budget_and_unavailable_is_not_rejection():
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ('空け',)
        def score_for(self, text, target, replacement):
            return 0.1
    class Verifier:
        def verify(self, text, target, candidate, generator):
            generator.score_for(text, target, candidate)
            generator.score_for(text, target, candidate)
            return SimpleNamespace(accepted=False, reason='dependency_analysis_unavailable', evidence=(), context_ratio=None)
    sentence = Sentence('席を開けて窓を開ける', TimeRange(0, 3), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    one = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    two = replace(one, target_start=7, target_end=9)
    common = dict(model_id='fake', device='cpu', top_k=3, limit=2, positions=(), candidate_limit=1,
                  model_call_limit=10, generator=Generator(), verifier=Verifier())
    limited = run_shadow_audit((segment,), (one, two), **common, target_model_call_limit=3)
    assert [row['model_calls'] for row in limited['targets']] == [3, 3]
    assert all(row['candidates'][0]['dependency_budget_reason'] == 'target_budget_exhausted' for row in limited['targets'])
    assert all(row['candidates'][0]['dependency_accepted'] is None for row in limited['targets'])
    complete = run_shadow_audit((segment,), (one,), **common, target_model_call_limit=5)
    candidate = complete['targets'][0]['candidates'][0]
    assert candidate['dependency_status'] == 'analysis_unavailable'
    assert candidate['dependency_accepted'] is None


def test_execution_error_is_sanitized_recorded_and_formal_output_unchanged(monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise RuntimeError('sensitive/path/model unavailable')
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_shadow_audit.run_shadow_audit', fail)
    sentence = Sentence('席です', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    request = HomophoneResolutionRequest(Path('audio.mp3'), Path('.'), 'test', (segment,))
    def resolver(limit):
        return BertHomophoneResolver(analyzer=FakeAnalyzer({}, {}), candidate_generator=FakeCandidateGenerator({}, {}), independent_shadow_limit=limit)
    baseline, result = resolver(0).resolve(request), resolver(1).resolve(request)
    assert result.segments == baseline.segments and result.decisions == baseline.decisions
    assert result.independent_shadow_audit['status'] == 'execution_error'
    assert result.independent_shadow_audit['error']['type'] == 'RuntimeError'
    assert 'sensitive/path' not in str(result.independent_shadow_audit)
    assert 'execution_error' in caplog.text


def test_global_budget_and_candidate_truncation_are_explicit():
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ('空け', '明け', '飽け')
        def score_for(self, text, target, replacement):
            return 0.1
    class Verifier:
        def verify(self, text, target, candidate, generator):
            return SimpleNamespace(accepted=False, reason='dependency_context_inconclusive', evidence=(), context_ratio=0.5)
    sentence = Sentence('席を開けて窓を開ける', TimeRange(0, 3), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    one = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    two = replace(one, target_start=7, target_end=9)
    result = run_shadow_audit((segment,), (one, two), model_id='fake', device='cpu', top_k=3,
                              limit=2, positions=(), candidate_limit=1, model_call_limit=2,
                              target_model_call_limit=10, generator=Generator(), verifier=Verifier())
    assert result['model_calls'] == 2
    assert result['targets'][0]['candidates'][1]['score_status'] == 'candidate_limit'
    assert result['targets'][1]['candidates'][0]['score_status'] == 'global_budget_exhausted'
    assert result['targets'][1]['candidates'][0]['dependency_status'] == 'not_checked'


def test_offline_replay_selection_error_exits_nonzero(tmp_path, capsys):
    import json
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _context_payload
    from jp_learning_platform.homophone_shadow_replay import main
    sentence = Sentence('席を開けて', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    context = _context_payload(PipelineContext('test', Document(Path('audio.mp3'), (segment,), ()), tmp_path))
    source = {'stage': 'whisperx-alignment', 'status': 'succeeded', 'run_name': 'r', 'source_path': 'audio.mp3', 'context': context}
    stage = {'stage': 'homophone-resolution', 'status': 'succeeded', 'run_name': 'r', 'source_path': 'audio.mp3', 'context': context,
             'data': {'decisions': [], 'candidate_generation_audits': []}}
    a, b, output = tmp_path / 'input.json', tmp_path / 'stage.json', tmp_path / 'out.json'
    a.write_text(json.dumps(source), encoding='utf-8')
    b.write_text(json.dumps(stage), encoding='utf-8')
    with pytest.raises(SystemExit) as error:
        main([str(a), str(b), '--output', str(output), '--segment', '0', '--surface', '不存在'])
    assert error.value.code == 2 and not output.exists()
    assert 'No shadow target' in capsys.readouterr().err


@pytest.mark.parametrize(('reason', 'accepted', 'status', 'recorded'), [
    ('dependency_analysis_unavailable', False, 'analysis_unavailable', None),
    ('dependency_context_changed', False, 'structure_stopped', None),
    ('dependency_context_inconclusive', False, 'inconclusive', False),
    ('dependency_context_supported', True, 'supported', True),
    ('missing_dependency_context_score', False, 'score_unavailable', None),
    ('missing_lexical_dependency_context', False, 'structure_stopped', None),
])
def test_dependency_outcomes_are_not_conflated(reason, accepted, status, recorded):
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ('空け',)
        def score_for(self, text, target, replacement):
            return 0.1
    class Verifier:
        def verify(self, text, target, candidate, generator):
            return SimpleNamespace(accepted=accepted, reason=reason, evidence=(), context_ratio=None)
    sentence = Sentence('席を開けて', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    result = run_shadow_audit((segment,), (audit,), model_id='fake', device='cpu', top_k=3,
                              limit=1, positions=(), candidate_limit=1, model_call_limit=5,
                              generator=Generator(), verifier=Verifier())
    row = result['targets'][0]['candidates'][0]
    assert row['dependency_status'] == status
    assert row['dependency_accepted'] is recorded


def _fake_bert_generator(scores=None):
    from jp_learning_platform.infrastructure.homophone_resolver import BertMaskedLanguageHomophoneCandidateGenerator

    class Fake(BertMaskedLanguageHomophoneCandidateGenerator):
        __slots__ = ()

        def score_for(self, text, target, replacement):
            return 0.1

    return Fake()


def test_unconfirmed_readings_do_not_consume_the_scoring_candidate_limit(monkeypatch):
    def contextual(generator, text, target):
        def item(surface, review):
            return {'text': surface, 'reading_evidence': {'review_required': review}, 'morphology_evidence': {}}
        found = (item('空け', True), item('明け', True), item('飽け', False), item('厭け', False), item('欠け', False))
        return found, {'status': 'completed'}
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_context_candidates.contextual_candidates', contextual)
    class Verifier:
        def verify(self, text, target, candidate, generator):
            return SimpleNamespace(accepted=False, reason='dependency_context_inconclusive', evidence=(), context_ratio=0.5)
    sentence = Sentence('席を開けて', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    result = run_shadow_audit((segment,), (audit,), model_id='fake', device='cpu', top_k=3, limit=1, positions=(),
                              candidate_limit=2, model_call_limit=50, generator=_fake_bert_generator(), verifier=Verifier())
    row = result['targets'][0]
    assert [c['text'] for c in row['candidates']] == ['空け', '明け', '飽け', '厭け', '欠け']
    assert [c['score_status'] for c in row['candidates']] == [
        'reading_review_required', 'reading_review_required', 'scored', 'scored', 'candidate_limit']
    generation = row['candidate_generation']
    assert generation['unscored_due_to_candidate_limit'] == 1 and generation['unconfirmed_reading_candidates'] == 2
    assert row['status'] == 'completed_with_truncation'
    assert all(c['review_required'] for c in row['candidates'][:2])


def test_default_target_budget_never_exceeds_global_and_is_reported():
    from jp_learning_platform.infrastructure.homophone_shadow_audit import (
        estimated_target_call_limit, resolve_target_call_limit)
    assert estimated_target_call_limit(3) == 28
    assert resolve_target_call_limit(None, 3, 30) == (28, 'derived')
    assert resolve_target_call_limit(None, 3, 10) == (10, 'derived')
    assert resolve_target_call_limit(80, 3, 30) == (80, 'explicit')
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            return ()
    sentence = Sentence('席を開けて', TimeRange(0, 2), ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, '開け', 'あけ', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    config = run_shadow_audit((segment,), (audit,), model_id='fake', device='cpu', top_k=3, limit=1, positions=(),
                              candidate_limit=3, model_call_limit=10, generator=Generator())['config']
    assert config['target_model_call_limit'] == 10 and config['target_model_call_limit_source'] == 'derived'


def test_failure_report_has_report_shape_and_unknowns_are_not_zero():
    from jp_learning_platform.infrastructure.homophone_shadow_audit import failure_report
    report = failure_report('execution_error', 'RuntimeError', 'x', {'target_limit': 1})
    assert report['model_calls'] is None and report['selected_targets'] is None and report['target_counts'] is None
    assert report['targets'] == [] and report['config'] == {'target_limit': 1} and report['status'] == 'execution_error'


def test_dependency_state_keeps_specific_causes_apart():
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import dependency_state, item_dependency_state
    assert dependency_state('dependency_analysis_unavailable') == 'analysis_unavailable'
    assert dependency_state('missing_dependency_context_score') == 'score_unavailable'
    assert dependency_state('missing_lexical_dependency_context') == 'structure_stopped'
    assert dependency_state('dependency_context_supported', accepted=False) == 'not_checked'
    assert dependency_state('unheard_of_reason') == 'not_checked'
    assert item_dependency_state({'dependency_reason': 'dependency_context_supported',
                                  'dependency_accepted': True, 'dependency_budget_reason': 'target_budget_exhausted'}) == 'not_checked'
    assert item_dependency_state({'dependency_reason': 'dependency_context_supported',
                                  'dependency_accepted': True, 'dependency_status': 'supported'}) == 'not_checked'
    assert dependency_state('dependency_context_inconclusive', accepted=True) == 'not_checked'
    assert item_dependency_state({'dependency_status': 'not_checked', 'dependency_reason': 'missing_lexical_dependency_context'}) == 'structure_stopped'
    assert item_dependency_state({'dependency_status': 'not_checked', 'dependency_reason': 'missing_dependency_context_score'}) == 'score_unavailable'
    assert item_dependency_state({'dependency_status': 'not_checked', 'dependency_reason': 'missing_dependency_context_score',
                                  'dependency_budget_reason': 'global_budget_exhausted'}) == 'not_checked'


def test_audit_fingerprint_includes_verifier_mapping(monkeypatch):
    from pathlib import Path
    from jp_learning_platform.infrastructure import dependency_homophone_verifier
    resolver = BertHomophoneResolver(independent_shadow_limit=1)
    baseline = resolver.cache_fingerprint_identity()
    read_bytes = Path.read_bytes
    def modified(path):
        data = read_bytes(path)
        return data + b'\n# changed mapping' if str(path) == dependency_homophone_verifier.__file__ else data
    monkeypatch.setattr(Path, 'read_bytes', modified)
    assert resolver.cache_fingerprint_identity() != baseline


def test_formal_context_offsets_and_overlap_are_verified():
    from jp_learning_platform.infrastructure.homophone_shadow_audit import _resolved_target_context
    source = '懲戒試験を始めます'
    target = HomophoneCandidateGenerationAudit(0, 0, '始め', 'はじめ', ('動詞',), 5, 7, 'inflected_candidate_not_generated')
    def change(start, end, original, selected):
        return {'segment_position': 0, 'sentence_index': 0, 'target_start': start, 'target_end': end,
                'original_text': original, 'selected_text': selected, 'accepted': True}
    # A length-changing earlier replacement shifts the input position.
    before = change(0, 2, '懲戒', '聴解能力')
    mapped, error = _resolved_target_context(source, '聴解能力試験を始めます', target, [before])
    assert mapped == (7, 9) and error is None
    # A later replacement must not move the target.
    after = change(7, 9, 'ます', 'ました')
    assert _resolved_target_context(source, '懲戒試験を始めました', target, [after]) == ((5, 7), None)
    overlap = change(5, 7, '始め', '開始')
    assert _resolved_target_context(source, '懲戒試験を開始ます', target, [overlap]) == (None, 'target_changed_by_formal_correction')
    assert _resolved_target_context(source, '無関係試験を始めます', target, [before]) == (None, 'formal_context_mismatch')
    assert _resolved_target_context(source, '聴解能力試験を始めます', target, [before, before]) == (None, 'formal_context_invalid')


def test_shadow_scores_verified_formal_sentence_with_input_selector_and_mapped_offset():
    class Generator:
        def __init__(self): self.calls = []
        def inflected_lexical_candidates_for(self, target):
            self.calls.append(('generate', target.start, target.end))
            return ('創め',)
        def score_for(self, text, target, replacement):
            self.calls.append((text, target.start, target.end, replacement))
            return .2
    class Verifier:
        def verify(self, text, target, candidate, generator):
            assert (text, target.start) == ('聴解能力試験を始めます', 7)
            return SimpleNamespace(accepted=False, reason='dependency_context_inconclusive', evidence=(), context_ratio=1.)
    def segment(text):
        s = Sentence(text, TimeRange(0, 2), ())
        return Segment(0, text, s.time_range, (s,))
    source = segment('懲戒試験を始めます')
    resolved = segment('聴解能力試験を始めます')
    audit = HomophoneCandidateGenerationAudit(0, 0, '始め', 'はじめ', ('動詞',), 5, 7, 'inflected_candidate_not_generated')
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 0, 'target_end': 2,
                'original_text': '懲戒', 'selected_text': '聴解能力', 'accepted': True}
    generator = Generator()
    report = run_shadow_audit((source,), (audit,), model_id='fake', device='cpu', top_k=3,
                              limit=1, positions=(0,), target_offset=5, candidate_limit=3,
                              model_call_limit=5, generator=generator, verifier=Verifier(),
                              resolved_segments=(resolved,), decisions=(decision,))
    row = report['targets'][0]
    assert (row['start'], row['end']) == (5, 7)
    assert (row['scoring_start'], row['scoring_end']) == (7, 9)
    assert row['source_sentence'] == source.text and row['scoring_sentence'] == resolved.text
    assert ('聴解能力試験を始めます', 7, 9, '創め') in generator.calls
    assert report['config']['scoring_context'] == 'formal_output'


def test_shadow_skips_target_overlapping_formal_replacement():
    class Generator:
        def inflected_lexical_candidates_for(self, target):
            pytest.fail('overlapping formal correction must not generate candidates')
    def segment(text):
        sentence = Sentence(text, TimeRange(0, 2), ())
        return Segment(0, text, sentence.time_range, (sentence,))
    original, resolved = segment('席が開く'), segment('席が空く')
    audit = HomophoneCandidateGenerationAudit(0, 0, '開く', 'ひらく', ('動詞',), 2, 4, 'inflected_candidate_not_generated')
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 2, 'target_end': 4,
                'original_text': '開く', 'selected_text': '空く', 'accepted': True}
    report = run_shadow_audit((original,), (audit,), model_id='fake', device='cpu', top_k=3,
                              limit=1, positions=(0,), candidate_limit=3, model_call_limit=5,
                              generator=Generator(), resolved_segments=(resolved,), decisions=(decision,))
    row = report['targets'][0]
    assert row['status'] == 'target_changed_by_formal_correction'
    assert row['scoring_sentence'] == '席が空く' and row['scoring_start'] is None
    assert row['model_calls'] == 0


def test_rejected_formal_decisions_are_opt_in_deduplicated_and_use_sentence_morphology():
    from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
    from jp_learning_platform.infrastructure.homophone_shadow_audit import expand_rejected_decision_targets
    from jp_learning_platform.homophone_shadow_batch import targets_from_audits
    text = '蜂蜜が取りやすい。席が空く。'
    sentence = Sentence(text, TimeRange(0, 3), ())
    segment = Segment(4, text, sentence.time_range, (sentence,))
    analyzer = SudachiReadingAnalyzer()
    morphemes = analyzer.analyze(text)
    selected = next(m for m in morphemes if m.surface == '取り')
    assert selected.part_of_speech[0] == '動詞'
    decision = {'segment_position': 4, 'sentence_index': 0, 'target_start': selected.start,
                'target_end': selected.end, 'original_text': '取り', 'reading': selected.reading,
                'accepted': False, 'reason': 'candidate_not_better_than_original', 'candidates': []}
    existing_token = next(m for m in morphemes if m.surface == '空く')
    existing = HomophoneCandidateGenerationAudit(4, 0, existing_token.surface, existing_token.reading,
                existing_token.part_of_speech, existing_token.start, existing_token.end,
                'inflected_candidate_not_generated')
    duplicate = dict(decision, target_start=existing_token.start, target_end=existing_token.end,
                     original_text=existing_token.surface, reading=existing_token.reading)
    bad = dict(decision, target_start=0)
    accepted = dict(decision, accepted=True)
    audits, stats = expand_rejected_decision_targets((segment,), (existing,),
                                                      (decision, duplicate, bad, accepted), analyzer)
    assert audits[0] == existing and len(audits) == 2
    assert audits[1].reason == 'formal_rejected_inflected_decision'
    assert audits[1].part_of_speech == selected.part_of_speech
    assert stats == {'added': 1, 'already_present': 1, 'invalid_source_span': 1}
    assert len(targets_from_audits((segment,), (existing,))) == 1
    assert len(targets_from_audits((segment,), audits)) == 2


def test_expanded_target_reports_formal_rejection_and_does_not_replace():
    text = '蜂蜜が取りやすい。'
    s = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(4, text, s.time_range, (s,))
    audit = HomophoneCandidateGenerationAudit(4, 0, '取り', 'とり', ('動詞',), 3, 5,
                                              'formal_rejected_inflected_decision')
    decision = {'segment_position': 4, 'sentence_index': 0, 'target_start': 3, 'target_end': 5,
                'original_text': '取り', 'selected_text': '取り', 'reading': 'とり',
                'accepted': False, 'reason': 'candidate_not_better_than_original',
                'candidates': [{'text': '撮り'}]}
    class Generator:
        def inflected_lexical_candidates_for(self, target): return ('採り',)
    report = run_shadow_audit((segment,), (audit,), model_id='fake', device='cpu', top_k=3,
                              limit=1, positions=(4,), target_offset=3, candidate_limit=5,
                              model_call_limit=2, generator=Generator(), coverage_only=True,
                              resolved_segments=(segment,), decisions=(decision,))
    row = report['targets'][0]
    assert row['formal_decisions'] == [{'accepted': False, 'reason': 'candidate_not_better_than_original',
                                        'candidates': ['撮り']}]
    assert row['candidates'][0]['score_status'] == 'coverage_only'
    assert segment.text == text


def test_opt_in_expanded_live_shadow_leaves_formal_decisions_and_text_unchanged(monkeypatch):
    from jp_learning_platform.infrastructure.homophone_resolver import HomophoneLanguageModelCandidate
    text = '果物を取りました'
    pos = ('動詞', '一般', '*', '*', '五段-ラ行', '連用形-一般')
    analyzer = FakeAnalyzer({text: (('取り', 'とり', pos),)}, {'撮り': ('とり', pos)})
    def resolver(include):
        return BertHomophoneResolver(analyzer=analyzer,
            candidate_generator=FakeCandidateGenerator({'取り': (HomophoneLanguageModelCandidate('撮り', .01),)},
                                                       {'取り': .8}),
            independent_shadow_limit=1 if include else 0,
            independent_shadow_include_rejected_decisions=include)
    sentence = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(0, text, sentence.time_range, (sentence,))
    request = HomophoneResolutionRequest(Path('audio.mp3'), Path('.'), 'run', (segment,))
    seen = []
    def fake_audit(segments, audits, **kwargs):
        seen.extend(audits)
        return {'targets': [], 'model_calls': 0}
    monkeypatch.setattr('jp_learning_platform.infrastructure.homophone_shadow_audit.run_shadow_audit', fake_audit)
    before = resolver(False).resolve(request)
    after = resolver(True).resolve(request)
    assert before.segments == after.segments and before.decisions == after.decisions
    assert before.decisions and not before.decisions[0].accepted
    assert any(a.reason == 'formal_rejected_inflected_decision' and a.surface == '取り' for a in seen)
    assert after.independent_shadow_audit['target_selection']['include_rejected_decisions'] is True
