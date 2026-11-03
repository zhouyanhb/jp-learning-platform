import numpy as np
from jp_learning_platform.infrastructure.short_response_timing import quiet_tail_end


def samples(*runs):
    return np.concatenate([np.full(round(seconds*16000), level, dtype='float32') for seconds,level in runs])


def test_short_response_ends_before_quiet_gap_even_if_next_speaker_is_in_asr_span():
    sound = samples((.7,.1), (2.,0.), (1.,.1), (1.,0.))
    assert abs(quiet_tail_end(sound, 10, 14.7, 10.4)-10.8) < .03


def test_internal_pause_before_last_word_does_not_cut_the_response():
    sound = samples((.3,.1), (.5,0.), (.4,.1), (1.,0.))
    assert abs(quiet_tail_end(sound, 10, 12.2, 10.9)-11.3) < .03


def test_continuous_speech_and_all_quiet_do_not_produce_guessed_end():
    assert quiet_tail_end(samples((4,.1)), 0, 4) is None
    assert quiet_tail_end(samples((4,0.)), 0, 4) is None
