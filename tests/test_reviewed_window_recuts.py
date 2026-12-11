from experiments.recut_reviewed_speaker_windows import propose_tail


def test_clip_extension_uses_observed_speech_end_not_fixed_old_end_padding():
    result = propose_tail(1., 2., 'clipped_tail', [
        [(1., 2.3), (2.8, 3.4)], [(1., 2.32), (2.82, 3.5)]])
    assert result['status'] == 'candidate_needs_listening'
    assert result['proposed_end'] == 2.38
    assert result['proposed_end'] < 2.8


def test_mixed_tail_moves_back_into_quiet_before_following_speech():
    result = propose_tail(1., 2.8, 'mixed_tail', [
        [(1., 2.1), (2.6, 3.2)], [(1., 2.12), (2.58, 3.2)]])
    assert result['status'] == 'candidate_needs_listening'
    assert 2.12 < result['proposed_end'] < 2.58


def test_uncertain_or_unbounded_activity_does_not_create_a_cut():
    assert propose_tail(1., 2., 'clipped_tail', [
        [(1., 2.3), (2.8, 3.4)], [(1., 2.5), (2.9, 3.5)]])['status'] == 'unresolved'
    assert propose_tail(1., 2., 'clipped_tail', [
        [(1., 2.3)], [(1., 2.3)]])['status'] == 'unresolved'
    assert propose_tail(1., 2., 'clipped_tail', [
        [(1., 2.3), (2.35, 3.4)], [(1., 2.3), (2.35, 3.4)]])['status'] == 'unresolved'


def test_user_confirmed_complete_window_remains_untouched():
    assert propose_tail(1., 2., 'complete_clean', []) == {
        'status': 'retained_user_confirmed', 'proposed_end': 2.}
