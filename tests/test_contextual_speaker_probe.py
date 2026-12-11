import pytest
from experiments.contextual_speaker_probe import subtract_windows, anchor_windows, validate_cases, context_regions


def test_every_target_is_excluded_from_context_anchors():
    turns = [{'start_seconds': 0., 'end_seconds': 12., 'speaker': 'opaque'}]
    targets = [(2., 3.), (6., 7.)]
    anchors = anchor_windows(turns, targets)
    assert anchors
    for a in anchors:
        assert 1 <= a['end'] - a['start'] <= 3
        assert all(a['end'] <= start - .15 or a['start'] >= end + .15 for start, end in targets)


def test_overlapping_exclusions_do_not_create_invalid_audio():
    assert subtract_windows(0, 10, [(1, 5), (3, 7)], guard=0) == [(0, 1), (7, 10)]


def test_predictor_rejects_reference_labels_or_expected_answers():
    case = dict(id='C01', audio='a.mp3', audio_sha256='hash', left_range=[1, 2], right_range=[3, 4])
    validate_cases({'cases': [case]})
    for key in ('expected_relation', 'reference', 'transcript', 'speaker_count'):
        with pytest.raises(ValueError):
            validate_cases({'cases': [dict(case, **{key: 'not allowed'})]})


def test_contexts_merge_by_time_only_and_never_across_recordings():
    a = dict(id='C01', audio='a', left_range=[10, 12], right_range=[13, 15])
    b = dict(id='C02', audio='a', left_range=[17, 19], right_range=[20, 22])
    c = dict(id='C03', audio='b', left_range=[10, 12], right_range=[13, 15])
    assert len(context_regions([a, b, c], 8)) == 2


def test_evaluation_retains_conflicts_and_abstentions():
    from experiments.evaluate_contextual_speaker_probe import evaluate
    predictions = {'cases': [dict(id='C01', relation='different', observations=[]),
                              dict(id='C02', relation='uncertain', observations=[])]}
    labels = {'cases': [dict(id='C01', original_id='a', expected_relation='same'),
                        dict(id='C02', original_id='b', expected_relation='different')]}
    inputs = {'cases': [dict(id=i, left_range=[0, 1], right_range=[2, 3]) for i in ['C01', 'C02']]}
    assert evaluate(predictions, labels, inputs)['counts'] == dict(cases=2, matching=0, conflicting=1, uncertain=1)
    with pytest.raises(ValueError):
        evaluate({'cases': []}, labels, inputs)
