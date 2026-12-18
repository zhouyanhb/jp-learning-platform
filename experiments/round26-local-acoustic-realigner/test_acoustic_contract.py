"""Regression contracts for generic acoustic candidate generation (no model)."""
import numpy as np
import pytest
from acoustic_core import AcousticRegion, AcousticRegionDetector, AcousticSpanCandidateGenerator, LocalWindowBuilder


def region(a, b, threshold=.01):
    return AcousticRegion(a, b, .8, .5, threshold, False)


def generate(regions, anchors, offset=0, **kwargs):
    return AcousticSpanCandidateGenerator(**kwargs).generate_candidates(
        np.zeros(1000, dtype=np.float32), offset, regions, [offset+a for a in anchors])


@pytest.mark.parametrize('anchors', [[50, 200], [200, 300], [200, 750], [0, 200], [700, 999]])
def test_all_spans_cover_all_anchors(anchors):
    candidates = generate([region(100, 300), region(500, 700)], anchors, offset=5000)
    assert candidates
    assert all(5000 <= c.start_sample <= min(anchors)+5000 <= max(anchors)+5000 < c.end_sample_exclusive <= 6000 for c in candidates)


def test_gap_proposals_do_not_absorb_every_distant_region():
    cs = generate([region(10, 50), region(100, 300), region(500, 700), region(850, 900)], [400], max_extend_before=0, max_extend_after=0)
    assert any((c.start_sample,c.end_sample_exclusive)==(100,700) for c in cs)
    assert all(c.start_sample >= 100 and c.end_sample_exclusive <= 700 and c.anchor_coverage_risk for c in cs)


def test_tail_impulse_detected():
    x = np.zeros(321, dtype=np.float32)
    x[-1] = 1
    regions = AcousticRegionDetector(16000).detect_regions(x, .01)
    assert regions and regions[-1].end_sample_exclusive == 321 and regions[-1].touches_window_edge


def test_short_nonzero_pcm_detected():
    regions = AcousticRegionDetector(16000).detect_regions(np.ones(100, dtype=np.float32), .01)
    assert [(r.start_sample,r.end_sample_exclusive) for r in regions] == [(0,100)]


def test_unanalysed_gap_not_declared_active():
    regions = AcousticRegionDetector(1000, window_ms=10, step_ms=30).detect_regions(np.ones(40, dtype=np.float32), .01)
    assert [(r.start_sample,r.end_sample_exclusive) for r in regions] == [(0,10),(30,40)]


def test_max_window_includes_padding():
    w = LocalWindowBuilder(1000, expand_ms=500, max_window_duration_ms=1000).build_window(1,1.2,1.2,1.4,10)
    assert w.duration_samples <= 1000 and w.start_sample <= 1000 and w.end_sample_exclusive >= 1400


def test_thresholds_never_mix_nested_regions():
    cs = generate([region(100,700,.01), region(200,300,.05)], [250])
    assert {(c.start_sample,c.end_sample_exclusive) for c in cs} == {(100,700),(200,300)}
    assert all(c.source_threshold in (.01,.05) for c in cs)


def test_same_span_preserves_both_threshold_sources():
    cs = generate([region(100,300,.01),region(100,300,.05)],[200])
    assert len(cs)==1
    assert set(cs[0].source_mapping['source_thresholds']) == {.01,.05}
    assert {(s['threshold'],s['generation_method']) for s in cs[0].source_mapping['sources']} == {(.01,'base'),(.05,'base')}


def test_max_candidate_limit_and_risk():
    cs = generate([region(100,300),region(500,700)],[400],max_candidate_duration_samples=400)
    assert cs
    assert all(c.duration_samples <= 400 and c.start_sample<=400<c.end_sample_exclusive and c.anchor_coverage_risk for c in cs)


def test_actual_window_edge_independent_of_region_flag():
    cs = generate([region(100,300)],[0,200])
    assert cs and all(c.touches_window_edge for c in cs)
