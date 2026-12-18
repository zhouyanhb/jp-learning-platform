"""Deterministic Round 29F contract checks, not an end-to-end model test."""
import numpy as np
import pytest
from jp_learning_platform.infrastructure.acoustic_shadow_features import (
    measure_probe, probe_offsets,
)
from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver


@pytest.mark.parametrize("origin", [0, 3951520])
def test_probe_coordinates_and_widths(origin):
    pcm = np.ones(29440, dtype=np.float32)
    h, t = probe_offsets(sample_rate=16000, candidate_start_sample=origin+5920,
        candidate_end_sample_exclusive=origin+22400, window_start_sample=origin,
        window_end_sample_exclusive=origin+len(pcm))
    assert (h, t) == ((4640, 5920), (22400, 23680))
    p = measure_probe(pcm, sample_rate=16000, head_start=h[0], head_end=h[1],
        tail_start=t[0], tail_end=t[1], tight_reference_rms=2.0)
    for ms in (10, 20, 40, 80):
        assert p.head[ms].samples == p.tail[ms].samples == ms*16
        assert p.head[ms].rms_over_window_peak_rms == 0.5
        assert p.tail[ms].rms_over_window_peak_rms == 0.5


def test_partial_context_keeps_shorter_probes_only():
    pcm = np.ones(29440, dtype=np.float32)
    h,t = probe_offsets(sample_rate=16000, candidate_start_sample=3957440,
        candidate_end_sample_exclusive=3980000, window_start_sample=3951520,
        window_end_sample_exclusive=3980960)
    p = measure_probe(pcm, sample_rate=16000, head_start=h[0], head_end=h[1],
        tail_start=t[0], tail_end=t[1])
    assert p.tail[80] is None
    assert p.tail[40].samples == 640
    assert p.boundary_features() == (None, None, False)


def test_long_vowel_dictionary_first_or_block():
    dictionary = {"ス": 1, "パ": 2, "ー": 3}
    mapper = AcousticShadowObserver._map_target_tokens
    assert mapper(text="スーパー", dictionary=dictionary, blank_id=0) == (list("スーパー"), [])
    del dictionary["ー"]
    assert mapper(text="スーパー", dictionary=dictionary, blank_id=0) == (["ス", "パ"], [("ー", 1), ("ー", 3)])


def test_blank_and_unknown_are_not_silent():
    mapper = AcousticShadowObserver._map_target_tokens
    assert mapper(text="あ。X", dictionary={"あ":1}, blank_id=0) == (["あ"], [("X", 2)])
    assert mapper(text="あ", dictionary={"あ":0}, blank_id=0) == ([], [("あ", 0)])
