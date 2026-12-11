import pytest
from experiments.consolidate_boundary_changes import (
    attach_listening, attach_reference_cases, classify, consolidate)


def row(kind, change, offset, left='前の文です', right='次の文です', seconds='10.0', relation='unknown'):
    return {'kind': kind, 'change': change, 'character_offset': str(offset), 'left_end_seconds': seconds,
            'left_context': left, 'right_context': right, 'reference_relation': relation,
            'reference_lines': '', 'human_label': '', 'review_note': ''}


def test_layers_merge_only_when_offset_and_text_match_and_recordings_stay_apart():
    events = consolidate({'a': [row('sentence', 'added', 5), row('cue', 'added', 5)],
                          'b': [row('cue', 'added', 5)]})
    assert [(e['recording'], e['layers']) for e in events] == [('a', ['sentence', 'cue']), ('b', ['cue'])]
    events = consolidate({'a': [row('sentence', 'added', 5), row('cue', 'added', 5, right='別の文')]})
    assert len(events) == 2 and all(e['coordinates_conflict'] for e in events)


def test_added_and_removed_at_one_offset_are_different_events_and_nearby_ones_are_linked():
    events = consolidate({'a': [row('cue', 'added', 5), row('cue', 'removed', 5), row('cue', 'removed', 200)]})
    assert len(events) == 3
    added = next(e for e in events if e['change'] == 'added')
    assert len(added['nearby_opposite_change_clues']) == 1


def test_unexpected_rows_and_duplicate_layer_rows_are_rejected():
    with pytest.raises(ValueError):
        consolidate({'a': [row('word', 'added', 1)]})
    with pytest.raises(ValueError):
        consolidate({'a': [row('cue', 'added', 1), row('cue', 'added', 1)]})


def case(**changes):
    base = {'recording': 'a', 'kind': 'cue', 'left': '前の文です', 'right': '次の文です',
            'reference_relation': 'different_speakers', 'evidence': 'reference lines; not listened',
            'boundary_seconds': '10.0'}
    return {**base, **changes}


def test_reference_case_needs_recording_time_and_text_and_reports_unmatched():
    events = consolidate({'a': [row('cue', 'added', 5)]})
    unmatched = attach_reference_cases(events, [case(), case(recording='b'), case(boundary_seconds='11'), case(left='別')])
    assert len(events[0]['reference_cases']) == 1 and len(unmatched) == 3


def listening(relation='same', left='complete_clean', right='complete_clean'):
    return ({'source': 'utterance-window-review-v1', 'results': [{
        'id': 'x', 'relation': relation, 'left-proposal': left, 'right-proposal': right,
        'left-proposal-range': [8., 10.], 'right-proposal-range': [10., 12.]}]},
            {'cases': [{'id': 'x', 'recording': 'a', 'left': '前の文です', 'right': '次の文です'}]})


def test_relation_is_usable_only_with_two_complete_clean_windows_and_conflict_is_kept():
    for windows, usable in [(('complete_clean',) * 2, True), (('mixed', 'complete_clean'), False)]:
        events = consolidate({'a': [row('cue', 'added', 5)]})
        attach_reference_cases(events, [case()])
        attach_listening(events, *listening(left=windows[0], right=windows[1]))
        assert events[0]['listening'][0]['usable'] is usable
        expected = 'A_heard_relation_conflicts_with_reference' if usable else 'C_added_boundary_reference_candidate_only'
        assert classify(events[0]) == expected


def test_listening_without_a_changed_boundary_is_reported_not_dropped():
    events = consolidate({'a': [row('cue', 'added', 5, seconds='30')]})
    unmatched = attach_listening(events, *listening())
    assert unmatched[0]['reason'] == 'no_changed_boundary_at_this_time'


def test_removed_boundaries_are_never_classed_as_low_risk_unknowns():
    events = consolidate({'a': [row('cue', 'removed', 5)]})
    assert classify(events[0]).startswith('B_')


def test_listening_label_needs_both_sides_of_text():
    events = consolidate({'a': [row('cue', 'added', 5, right='別の話題です')]})
    unmatched = attach_listening(events, *listening())
    assert 'listening' not in events[0] and unmatched[0]['reason'] == 'time_match_text_mismatch'
    assert events[0]['pending_label_matches'][0]['reason'] == 'time_match_text_mismatch'
    events = consolidate({'a': [row('cue', 'added', 5, right='別の話題です')]})
    attach_reference_cases(events, [case()])
    assert events[0]['pending_label_matches'][0]['reason'] == 'time_match_text_mismatch'


def test_label_matching_several_events_is_left_pending_not_attached():
    events = consolidate({'a': [row('cue', 'added', 5), row('cue', 'removed', 5)]})
    unmatched = attach_listening(events, *listening())
    assert all('listening' not in e and e['pending_label_matches'] for e in events)
    assert unmatched[0]['reason'] == 'multiple_events'
    unmatched = attach_reference_cases(events, [case()])
    assert unmatched[0]['reason'] == 'multiple_events' and all('reference_cases' not in e for e in events)
