from experiments.speaker_turn_sample_probe import dominant, overlaps


def test_overlap_is_bounded_by_each_observation_window():
    turns = [{'speaker': 'a', 'start_seconds': 0., 'end_seconds': 1.},
             {'speaker': 'b', 'start_seconds': .8, 'end_seconds': 2.}]
    assert overlaps(.5, 1.5, turns) == {'a': .5, 'b': .7}


def test_short_or_mixed_windows_are_uncertain():
    assert dominant({}) is None
    assert dominant({'a': .2}) is None
    assert dominant({'a': .5, 'b': .4}) is None
    assert dominant({'a': 1., 'b': .1}) == 'a'
