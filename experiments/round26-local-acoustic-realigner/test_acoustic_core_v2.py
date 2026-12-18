"""Round 26B: Comprehensive regression tests for acoustic candidate generation.

These tests verify proper handling of edge cases, coordinate contracts, and
algorithm correctness. All tests must fail on current implementation before fixes.
"""

import math

import numpy as np
import pytest
import torch

from ctc_core import ctc_viterbi_align
from acoustic_core import (
    AcousticRegion,
    AcousticRegionDetector,
    AcousticSpanCandidateGenerator,
    CandidateSpan,
    LocalWindow,
    LocalWindowBuilder,
)


class TestLowEnergyGapCandidateGeneration:
    """Test 1: Anchor located between two activity regions."""

    def test_anchor_between_regions_generates_candidate(self):
        """Anchor=[400] with regions A=[100,300), B=[500,700) should generate candidate [100,700)."""
        generator = AcousticSpanCandidateGenerator()
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [400]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0, "Should generate candidate for anchor in low-energy gap"
        
        candidate = candidates[0]
        assert candidate.start_sample <= 100, "Candidate must cover first region start"
        assert candidate.end_sample_exclusive >= 700, "Candidate must cover second region end"
        assert candidate.anchor_coverage_risk, "Must flag low-energy anchor risk"

    def test_anchor_before_first_region(self):
        """Anchor before first activity region should still generate candidate."""
        generator = AcousticSpanCandidateGenerator()
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [50]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0, "Should generate candidate for anchor before first region"
        
        for candidate in candidates:
            assert candidate.start_sample <= 50, "Must cover anchor"
            assert candidate.end_sample_exclusive > 50, "Must cover anchor"

    def test_anchor_after_last_region(self):
        """Anchor after last activity region should still generate candidate."""
        generator = AcousticSpanCandidateGenerator()
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [800]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0, "Should generate candidate for anchor after last region"
        
        for candidate in candidates:
            assert candidate.start_sample <= 800, "Must cover anchor"
            assert candidate.end_sample_exclusive > 800, "Must cover anchor"


class TestCoordinateContract:
    """Test 2: Global window offset with local regions from detector."""

    def test_nonzero_global_offset_with_local_regions(self):
        """Global offset=1000, regions are local, anchors are global."""
        generator = AcousticSpanCandidateGenerator()
        global_offset = 1000
        
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        global_anchors = [1000 + 200, 1000 + 600]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=global_offset,
            regions=regions,
            anchor_samples=global_anchors,
        )

        assert len(candidates) > 0
        
        for candidate in candidates:
            assert candidate.start_sample >= global_offset, "Output must be in global coordinates"
            assert candidate.end_sample_exclusive <= global_offset + 2000


class TestCandidateConstraints:
    """Test 4: Base candidate exceeds max length."""

    def test_base_candidate_exceeds_max_length(self):
        """When base candidate exceeds max length, should not generate or return clear failure."""
        generator = AcousticSpanCandidateGenerator(
            max_candidate_duration_samples=100,
        )

        regions = [
            AcousticRegion(0, 150, 0.8, 0.5, 0.01, False),
            AcousticRegion(200, 350, 0.9, 0.6, 0.01, False),
        ]
        anchors = [100]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert candidate.duration_samples <= 100, "Must respect max candidate duration"

    def test_all_candidates_cover_all_anchors(self):
        """All candidates must cover all target anchors."""
        generator = AcousticSpanCandidateGenerator(max_extend_before=2, max_extend_after=2)
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [200, 600]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        
        for candidate in candidates:
            for anchor in anchors:
                assert candidate.start_sample <= anchor, f"Candidate must cover anchor {anchor}"
                assert candidate.end_sample_exclusive > anchor, f"Candidate must cover anchor {anchor}"

    def test_candidates_within_window_bounds(self):
        """All candidates must be within window bounds."""
        generator = AcousticSpanCandidateGenerator()
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [200]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        window_end = 2000
        
        for candidate in candidates:
            assert candidate.start_sample >= 0, "Must be within window"
            assert candidate.end_sample_exclusive <= window_end, "Must be within window"


class TestCandidateSourcePreservation:
    """Test 5: Multiple thresholds generate same candidate, all source records preserved."""

    def test_multiple_thresholds_preserve_all_sources(self):
        """Same candidate from different thresholds should merge source records."""
        generator = AcousticSpanCandidateGenerator()
        
        regions_low = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 700, 0.9, 0.6, 0.01, False),
        ]
        
        regions_high = [
            AcousticRegion(120, 280, 0.8, 0.5, 0.05, False),
            AcousticRegion(520, 680, 0.9, 0.6, 0.05, False),
        ]
        
        anchors = [200]

        all_regions = regions_low + regions_high

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=all_regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert 'source_thresholds' in candidate.source_mapping, \
                "Must preserve source thresholds"


class TestWindowBoundaryHandling:
    """Test 6: Audio last sample has activity."""

    def test_activity_at_audio_end(self):
        """Activity at the very last sample should be detected."""
        detector = AcousticRegionDetector(sample_rate=16000, window_ms=20.0, step_ms=10.0)
        
        pcm_length = 16000
        pcm = np.zeros(pcm_length, dtype=np.float32)
        
        active_samples = 320
        pcm[-active_samples:] = np.sin(np.linspace(0, 10 * np.pi, active_samples)).astype(np.float32)

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert len(regions) > 0, "Should detect activity at audio end"
        
        last_region = regions[-1]
        assert last_region.end_sample_exclusive > pcm_length - 10, \
            "Region should extend to near end of audio"
        assert last_region.touches_window_edge, "Must flag as touching edge"


class TestShortAudioHandling:
    """Test 7: Short audio with non-zero PCM."""

    def test_short_audio_nonzero(self):
        """Short audio shorter than RMS window should handle gracefully."""
        detector = AcousticRegionDetector(sample_rate=16000, window_ms=20.0)
        
        pcm_length = 100
        pcm = np.ones(pcm_length, dtype=np.float32)

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert isinstance(regions, list), "Should return list even for short audio"


class TestLocalWindowBuilderBounds:
    """Test 8: Original hull range exceeds max search window limit."""

    def test_hull_exceeds_max_window_raises_error(self):
        """When original target hull exceeds max window, should raise error not silently clip."""
        builder = LocalWindowBuilder(
            sample_rate=16000,
            expand_ms=0.0,
            max_window_duration_ms=1000.0,
        )

        with pytest.raises(ValueError, match="exceeds maximum"):
            builder.build_window(
                target_start_time=0.0,
                target_end_time=2.0,
                repeat_start_time=0.0,
                repeat_end_time=2.0,
                total_audio_duration=10.0,
            )


class TestRMSAnalysisCorrectness:
    """Additional tests for RMS analysis correctness."""

    def test_rms_window_samples_positive(self):
        """RMS window and step must be positive after sample conversion."""
        detector = AcousticRegionDetector(
            sample_rate=100,
            window_ms=5.0,
            step_ms=2.0,
        )
        
        assert detector.window_samples > 0, "Window samples must be positive"
        assert detector.step_samples > 0, "Step samples must be positive"

    def test_reject_nan_pcm(self):
        """Should reject NaN in PCM."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = np.array([0.1, 0.2, np.nan, 0.4], dtype=np.float32)

        with pytest.raises(ValueError, match="NaN"):
            detector.compute_rms_envelope(pcm)

    def test_reject_inf_pcm(self):
        """Should reject Inf in PCM."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = np.array([0.1, 0.2, np.inf, 0.4], dtype=np.float32)

        with pytest.raises(ValueError, match="Inf"):
            detector.compute_rms_envelope(pcm)


class TestRiskPropagation:
    """Test 10: Extended candidates preserve base risks."""

    def test_extended_candidate_preserves_base_risk(self):
        """Extended candidates must preserve anchor_coverage_risk from base."""
        generator = AcousticSpanCandidateGenerator(max_extend_after=1)
        
        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(400, 500, 0.8, 0.5, 0.01, False),
            AcousticRegion(600, 700, 0.9, 0.6, 0.01, False),
        ]
        anchors = [350]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        base_candidates = [c for c in candidates if c.generation_method == "base"]
        extended_candidates = [c for c in candidates if c.extends_after > 0 or c.extends_before > 0]

        if len(base_candidates) > 0 and len(extended_candidates) > 0:
            base_risk = base_candidates[0].anchor_coverage_risk
            
            for ext in extended_candidates:
                assert ext.anchor_coverage_risk == base_risk, \
                    "Extended candidate must preserve base risk"


class TestIntegrationScenarios:
    """Integration tests for complete pipeline scenarios."""

    def test_complete_pipeline_with_gap(self):
        """Complete pipeline: CTC alignment -> acoustic candidates with gap."""
        blank_id = 0
        target_ids = [1, 2]
        
        log_probs = torch.tensor([
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
            [0.4, 0.3, 0.3],
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
        ], dtype=torch.float64).log()

        result = ctc_viterbi_align(log_probs, target_ids, blank_id)
        assert result.valid

        frame_to_sample = lambda frame: frame * 160
        anchors = [
            frame_to_sample(result.target_alignments[0]["peak_frame"]),
            frame_to_sample(result.target_alignments[1]["peak_frame"]),
        ]

        regions = [
            AcousticRegion(0, 400, 0.8, 0.5, 0.01, False),
            AcousticRegion(600, 1000, 0.9, 0.6, 0.01, False),
        ]

        generator = AcousticSpanCandidateGenerator(max_extend_before=1, max_extend_after=1)

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(1600, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        
        for candidate in candidates:
            for anchor in anchors:
                assert candidate.start_sample <= anchor
                assert candidate.end_sample_exclusive > anchor


if __name__ == "__main__":
    pytest.main([__file__, "-v"])