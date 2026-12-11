import pytest
from experiments.audit_homophone_propagation import UNKNOWN, audit


def decision(position, accepted, reason, original_score, candidate_score, ratio=None, selected='聴解', original='懲戒'):
    return {'segment_position': position, 'sentence_index': 0, 'target_start': 0, 'target_end': 2,
            'original_text': original, 'selected_text': selected if accepted else original, 'accepted': accepted,
            'reason': reason, 'original_score': original_score, 'score_ratio': ratio, 'asr_confidence': .95,
            'candidates': [{'text': '聴解', 'score': candidate_score, 'reading': 'a'}]}


def artifact(*decisions):
    return {'stage': 'homophone-resolution', 'data': {'decisions': list(decisions)}}


ANCHOR = ('accepted_high_asr_confidence_with_strong_context', 1e-5, 3e-3, 300.)
PROPAGATED = ('accepted_document_consistency', 1e-3, 2e-3, 2.)


def test_propagation_lists_anchor_candidates_and_marks_unrecoverable_fields():
    found = audit(artifact(decision(0, True, *ANCHOR), decision(1, True, *PROPAGATED)))
    assert len(found) == 1 and found[0]['segment_position'] == 1
    assert found[0]['anchor_candidates'] == [{'segment_position': 0, 'sentence_index': 0, 'target_start': 0}]
    assert found[0]['triggering_anchor'] == UNKNOWN and found[0]['rejection_reason_before_propagation'] == UNKNOWN
    assert all(found[0]['conditions_visible_in_artifact'].values())


def test_several_possible_anchors_are_reported_as_not_unique():
    found = audit(artifact(decision(0, True, *ANCHOR), decision(2, True, *ANCHOR), decision(1, True, *PROPAGATED)))
    assert found[0]['anchor_count'] == 2 and found[0]['anchor_status'] == 'multiple'


def test_counter_evidence_follows_the_resolver_definition():
    counter = decision(3, False, 'candidate_score_too_low', .26, 2e-5)
    weak_original = decision(4, False, 'candidate_score_too_low', 1e-5, 2e-5)
    found = audit(artifact(decision(0, True, *ANCHOR), decision(1, True, *PROPAGATED), counter, weak_original))
    flags = {o['segment_position']: o['counter_evidence_candidate'] for o in found[0]['other_decisions_for_same_original']}
    assert flags == {0: False, 3: True, 4: False}


def test_artifacts_without_propagation_and_other_stages():
    assert audit(artifact(decision(0, True, *ANCHOR))) == []
    with pytest.raises(ValueError):
        audit({'stage': 'whisper'})


def test_ratio_below_anchor_threshold_is_not_an_anchor_candidate():
    weak = decision(0, True, 'accepted_same_reading_context', 1e-4, 3e-3, 30.)
    found = audit(artifact(weak, decision(1, True, *PROPAGATED)))[0]
    assert found['anchor_count'] == 0 and found['anchor_status'] == 'none_found'


def test_missing_scores_make_conditions_unknown_instead_of_failing_the_audit():
    propagated = decision(1, True, *PROPAGATED)
    propagated['original_score'] = None
    other = decision(2, False, 'candidate_score_too_low', None, None)
    other['candidates'] = []
    found = audit(artifact(decision(0, True, *ANCHOR), propagated, other))[0]
    assert found['conditions_visible_in_artifact']['candidate_above_original_plus_margin'] is None
    assert found['counter_evidence_candidates'] == 0 and found['counter_evidence_not_judgeable'] == 1
    assert found['other_decisions_for_same_original'][1]['counter_evidence_candidate'] is None
