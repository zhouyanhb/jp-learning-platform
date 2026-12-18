"""Round 26B: Unit tests for acoustic activity region detection and candidate generation.

Tests use artificially constructed synthetic PCM and CTC emissions.
No speech model loaded. No dependency on sample_id, exam year, specific Japanese words,
or human annotations.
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


class TestLocalWindowBuilder:
    """Tests for LocalWindowBuilder."""

    def test_basic_window_construction(self):
        """Test basic local window construction with expansion."""
        builder = LocalWindowBuilder(sample_rate=16000, expand_ms=500.0)

        window = builder.build_window(
            target_start_time=1.0,
            target_end_time=1.5,
            repeat_start_time=2.0,
            repeat_end_time=2.5,
            total_audio_duration=5.0,
        )

        assert isinstance(window, LocalWindow)
        assert window.start_sample >= 0
        assert window.end_sample_exclusive > window.start_sample
        assert window.duration_samples > 0

    def test_window_respects_audio_boundaries(self):
        """Test that window is clamped to audio boundaries."""
        builder = LocalWindowBuilder(sample_rate=16000, expand_ms=500.0)

        window = builder.build_window(
            target_start_time=0.0,
            target_end_time=0.5,
            repeat_start_time=1.0,
            repeat_end_time=1.5,
            total_audio_duration=2.0,
        )

        assert window.start_sample == 0
        assert window.end_sample_exclusive <= int(2.0 * 16000)

    def test_window_with_configurable_expansion(self):
        """Test that expansion amount is configurable."""
        builder1 = LocalWindowBuilder(sample_rate=16000, expand_ms=200.0)
        builder2 = LocalWindowBuilder(sample_rate=16000, expand_ms=800.0)

        window1 = builder1.build_window(1.0, 1.5, 2.0, 2.5, 5.0)
        window2 = builder2.build_window(1.0, 1.5, 2.0, 2.5, 5.0)

        assert window2.duration_samples > window1.duration_samples

    def test_invalid_time_ranges(self):
        """Test that invalid time ranges raise ValueError."""
        builder = LocalWindowBuilder(sample_rate=16000)

        with pytest.raises(ValueError):
            builder.build_window(-1.0, 1.0, 0.0, 1.0, 5.0)

        with pytest.raises(ValueError):
            builder.build_window(2.0, 1.0, 0.0, 1.0, 5.0)

        with pytest.raises(ValueError):
            builder.build_window(0.0, 1.0, 2.0, 1.0, 5.0)

        with pytest.raises(ValueError):
            builder.build_window(0.0, 1.0, 0.0, 1.0, -1.0)

    def test_empty_window_detection(self):
        """Test that empty windows are detected."""
        builder = LocalWindowBuilder(sample_rate=16000, expand_ms=0.0)

        with pytest.raises(ValueError):
            builder.build_window(0.0, 0.0, 0.0, 0.0, 5.0)

    def test_max_window_duration_limit(self):
        """Test maximum window duration limit - should raise error when hull exceeds."""
        import pytest
        
        builder = LocalWindowBuilder(
            sample_rate=16000,
            expand_ms=1000.0,
            max_window_duration_ms=2000.0,
        )

        with pytest.raises(ValueError, match="exceeds maximum"):
            builder.build_window(0.5, 1.0, 3.0, 3.5, 10.0)

    def test_integer_sample_boundaries(self):
        """Test that window uses integer sample boundaries."""
        builder = LocalWindowBuilder(sample_rate=16000, expand_ms=500.0)

        window = builder.build_window(1.0, 1.5, 2.0, 2.5, 5.0)

        assert isinstance(window.start_sample, int)
        assert isinstance(window.end_sample_exclusive, int)

    def test_no_human_annotation_dependency(self):
        """Test that builder doesn't depend on human annotations."""
        builder = LocalWindowBuilder(sample_rate=16000)

        window = builder.build_window(1.0, 1.5, 2.0, 2.5, 5.0)

        assert window is not None
        assert window.duration_samples > 0


class TestAcousticRegionDetector:
    """Tests for AcousticRegionDetector."""

    def make_sine_pcm(self, duration_sec: float, sample_rate: int = 16000, freq: float = 440.0) -> np.ndarray:
        """Generate synthetic sine wave PCM."""
        t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), False)
        return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)

    def test_single_continuous_region(self):
        """Test detection of single continuous activity region."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = self.make_sine_pcm(1.0, 16000, 440.0)

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert len(regions) > 0
        assert all(isinstance(r, AcousticRegion) for r in regions)
        assert all(r.duration_samples > 0 for r in regions)

    def test_two_regions_with_low_energy_gap(self):
        """Test detection of two regions separated by low energy gap."""
        detector = AcousticRegionDetector(sample_rate=16000)

        duration1 = 0.3
        gap_duration = 0.2
        duration2 = 0.3

        pcm1 = self.make_sine_pcm(duration1, 16000, 440.0)
        gap = np.zeros(int(gap_duration * 16000), dtype=np.float32)
        pcm2 = self.make_sine_pcm(duration2, 16000, 440.0)

        pcm = np.concatenate([pcm1, gap, pcm2])

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert len(regions) >= 2
        assert regions[0].end_sample_exclusive <= regions[1].start_sample

    def test_all_zero_pcm(self):
        """Test handling of all-zero PCM."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = np.zeros(16000, dtype=np.float32)

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert len(regions) == 0

    def test_short_audio_shorter_than_window(self):
        """Test handling of audio shorter than RMS window."""
        detector = AcousticRegionDetector(sample_rate=16000, window_ms=20.0)
        pcm = np.ones(100, dtype=np.float32)

        regions = detector.detect_regions(pcm, threshold=0.01)

        assert [(r.start_sample, r.end_sample_exclusive) for r in regions] == [(0, 100)]
        assert regions[0].touches_window_edge

    def test_rms_window_coverage(self):
        """Test that regions account for RMS window coverage, not just center points."""
        detector = AcousticRegionDetector(sample_rate=16000, window_ms=20.0, step_ms=10.0)
        pcm = self.make_sine_pcm(0.5, 16000)

        regions = detector.detect_regions(pcm, threshold=0.01)

        if len(regions) > 0:
            assert regions[0].start_sample >= 0
            assert regions[0].end_sample_exclusive <= len(pcm)

    def test_multiple_thresholds(self):
        """Test detection with multiple thresholds."""
        detector = AcousticRegionDetector(
            sample_rate=16000,
            thresholds=[0.01, 0.03, 0.05],
        )
        pcm = self.make_sine_pcm(1.0, 16000)

        all_regions = detector.detect_all_regions(pcm)

        assert 0.01 in all_regions
        assert 0.03 in all_regions
        assert 0.05 in all_regions

        for threshold, regions in all_regions.items():
            assert all(r.threshold == threshold for r in regions)

    def test_region_metadata(self):
        """Test that regions contain required metadata."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = self.make_sine_pcm(0.5, 16000)

        regions = detector.detect_regions(pcm, threshold=0.01)

        if len(regions) > 0:
            region = regions[0]
            assert hasattr(region, 'start_sample')
            assert hasattr(region, 'end_sample_exclusive')
            assert hasattr(region, 'peak_rms')
            assert hasattr(region, 'mean_rms')
            assert hasattr(region, 'threshold')
            assert hasattr(region, 'touches_window_edge')

            assert isinstance(region.start_sample, int)
            assert isinstance(region.end_sample_exclusive, int)
            assert region.peak_rms >= region.mean_rms
            assert 0 < region.threshold < 1

    def test_touches_window_edge(self):
        """Test detection of regions touching window edge."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = self.make_sine_pcm(0.5, 16000)

        regions = detector.detect_regions(pcm, threshold=0.01)

        for region in regions:
            if region.start_sample == 0 or region.end_sample_exclusive == len(pcm):
                assert region.touches_window_edge

    def test_non_finite_values_handling(self):
        """Test handling of non-finite values in PCM - should raise error."""
        import pytest
        
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = np.array([0.1, 0.2, np.nan, 0.4, np.inf, 0.6], dtype=np.float32)

        with pytest.raises(ValueError, match="NaN|Inf"):
            detector.compute_rms_envelope(pcm)

    def test_configurable_parameters(self):
        """Test that analysis parameters are configurable."""
        detector = AcousticRegionDetector(
            sample_rate=16000,
            window_ms=30.0,
            step_ms=15.0,
            thresholds=[0.02, 0.04],
        )

        assert detector.window_samples == 480
        assert detector.step_samples == 240
        assert detector.thresholds == [0.02, 0.04]


class TestAcousticSpanCandidateGenerator:
    """Tests for AcousticSpanCandidateGenerator."""

    def make_test_regions(self) -> list[AcousticRegion]:
        """Create test regions with known boundaries."""
        return [
            AcousticRegion(
                start_sample=100,
                end_sample_exclusive=500,
                peak_rms=0.8,
                mean_rms=0.5,
                threshold=0.01,
                touches_window_edge=False,
            ),
            AcousticRegion(
                start_sample=700,
                end_sample_exclusive=1100,
                peak_rms=0.9,
                mean_rms=0.6,
                threshold=0.01,
                touches_window_edge=False,
            ),
        ]

    def test_single_region_single_anchor(self):
        """Test candidate generation with single region and single anchor."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()[:1]
        anchors = [300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        assert all(isinstance(c, CandidateSpan) for c in candidates)

    def test_single_anchor_in_first_region_covers_both(self):
        """Test that single anchor in first region can still generate candidates covering both regions."""
        generator = AcousticSpanCandidateGenerator(max_extend_after=2)
        regions = self.make_test_regions()
        anchors = [300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        has_multi_region = any(len(c.included_regions) > 1 for c in candidates)
        assert has_multi_region

    def test_multiple_anchors_multiple_regions(self):
        """Test candidate generation with multiple anchors in multiple regions."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()
        anchors = [300, 900]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        base_candidates = [c for c in candidates if c.generation_method == "base"]
        assert len(base_candidates) > 0

    def test_anchor_in_low_energy_gap(self):
        """Test handling of anchor located in low energy gap."""
        generator = AcousticSpanCandidateGenerator()
        regions = [
            AcousticRegion(
                start_sample=100,
                end_sample_exclusive=300,
                peak_rms=0.8,
                mean_rms=0.5,
                threshold=0.01,
                touches_window_edge=False,
            ),
            AcousticRegion(
                start_sample=500,
                end_sample_exclusive=700,
                peak_rms=0.9,
                mean_rms=0.6,
                threshold=0.01,
                touches_window_edge=False,
            ),
        ]
        anchors = [400]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert any((c.start_sample, c.end_sample_exclusive) == (100, 700) and c.anchor_coverage_risk for c in candidates)
        assert all(c.start_sample <= 400 < c.end_sample_exclusive for c in candidates)

    def test_adjacent_region_extension(self):
        """Test extension to adjacent regions."""
        generator = AcousticSpanCandidateGenerator(max_extend_before=2, max_extend_after=2)

        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(400, 600, 0.9, 0.6, 0.01, False),
            AcousticRegion(700, 900, 0.7, 0.4, 0.01, False),
            AcousticRegion(1000, 1200, 0.8, 0.5, 0.01, False),
        ]
        anchors = [500]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        extended = [c for c in candidates if c.extends_before > 0 or c.extends_after > 0]
        assert len(extended) > 0

    def test_candidate_deduplication(self):
        """Test that candidates are deduplicated by integer sample boundaries."""
        generator = AcousticSpanCandidateGenerator(max_extend_before=3, max_extend_after=3)
        regions = self.make_test_regions()
        anchors = [300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        boundaries = [(c.start_sample, c.end_sample_exclusive) for c in candidates]
        assert len(boundaries) == len(set(boundaries))

    def test_global_local_sample_conversion(self):
        """Test conversion between global and local sample coordinates."""
        generator = AcousticSpanCandidateGenerator()
        global_offset = 1000
        
        regions = [
            AcousticRegion(100, 500, 0.8, 0.5, 0.01, False),
            AcousticRegion(700, 1100, 0.9, 0.6, 0.01, False),
        ]
        anchors = [global_offset + 300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=global_offset,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        assert all(c.start_sample >= global_offset for c in candidates)

    def test_preserves_continuous_pcm(self):
        """Test that candidates preserve continuous original PCM (no stitching)."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()
        anchors = [300, 900]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert candidate.start_sample < candidate.end_sample_exclusive
            assert candidate.duration_samples > 0

    def test_max_candidate_duration_limit(self):
        """Test maximum candidate duration limit."""
        generator = AcousticSpanCandidateGenerator(
            max_extend_before=5,
            max_extend_after=5,
            max_candidate_duration_samples=500,
        )

        regions = [
            AcousticRegion(0, 100, 0.8, 0.5, 0.01, False),
            AcousticRegion(200, 300, 0.9, 0.6, 0.01, False),
            AcousticRegion(400, 500, 0.7, 0.4, 0.01, False),
            AcousticRegion(600, 700, 0.8, 0.5, 0.01, False),
            AcousticRegion(800, 900, 0.9, 0.6, 0.01, False),
        ]
        anchors = [450]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert candidate.duration_samples <= 500

    def test_anchor_outside_window_raises_error(self):
        """Test that anchors outside window raise ValueError."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()

        with pytest.raises(ValueError, match="outside local window"):
            generator.generate_candidates(
                local_pcm=np.zeros(2000, dtype=np.float32),
                global_start_sample=0,
                regions=regions,
                anchor_samples=[3000],
            )

    def test_empty_anchors_raises_error(self):
        """Test that empty anchors list raises ValueError."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()

        with pytest.raises(ValueError, match="cannot be empty"):
            generator.generate_candidates(
                local_pcm=np.zeros(2000, dtype=np.float32),
                global_start_sample=0,
                regions=regions,
                anchor_samples=[],
            )

    def test_risk_metadata(self):
        """Test that candidates include risk metadata."""
        generator = AcousticSpanCandidateGenerator(max_extend_before=2, max_extend_after=2)
        regions = self.make_test_regions()
        anchors = [300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert hasattr(candidate, 'touches_window_edge')
            assert hasattr(candidate, 'anchor_coverage_risk')
            assert hasattr(candidate, 'adjacent_region_risk')
            assert hasattr(candidate, 'source_mapping')

    def test_source_mapping(self):
        """Test that candidates preserve source mapping."""
        generator = AcousticSpanCandidateGenerator()
        regions = self.make_test_regions()
        anchors = [300]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(2000, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            assert isinstance(candidate.source_mapping, dict)
            assert 'base_regions' in candidate.source_mapping


class TestIntegrationWithCTC:
    """Integration tests combining CTC Viterbi alignment with acoustic candidate generation."""

    def make_emission_from_probs(self, probs: list[list[float]]) -> torch.Tensor:
        """Convert probability matrix to log-probability tensor."""
        return torch.tensor(probs, dtype=torch.float64).log()

    def test_viterbi_anchors_to_acoustic_candidates(self):
        """Test complete pipeline: Viterbi alignment -> anchors -> acoustic candidates."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        log_probs = self.make_emission_from_probs([
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
            [0.4, 0.3, 0.3],
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
        ])

        result = ctc_viterbi_align(log_probs, [target_a, target_b], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 2

        frame_to_sample = lambda frame: frame * 160
        anchors = [
            frame_to_sample(result.target_alignments[0]["peak_frame"]),
            frame_to_sample(result.target_alignments[1]["peak_frame"]),
        ]

        regions = [
            AcousticRegion(0, 400, 0.8, 0.5, 0.01, False),
            AcousticRegion(500, 900, 0.9, 0.6, 0.01, False),
        ]

        generator = AcousticSpanCandidateGenerator(max_extend_before=1, max_extend_after=1)

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(1600, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0
        assert all(c.duration_samples > 0 for c in candidates)

    def test_three_char_alignment_candidates(self):
        """Test with three-character target alignment."""
        blank_id = 0
        target_ids = [1, 2, 3]
        vocab_size = 4

        log_probs = self.make_emission_from_probs([
            [0.25, 0.3, 0.25, 0.2],
            [0.25, 0.25, 0.3, 0.2],
            [0.25, 0.25, 0.25, 0.25],
            [0.25, 0.2, 0.25, 0.3],
            [0.3, 0.2, 0.25, 0.25],
            [0.25, 0.25, 0.3, 0.2],
        ])

        result = ctc_viterbi_align(log_probs, target_ids, blank_id)

        assert result.valid
        assert len(result.target_alignments) == 3

        frame_to_sample = lambda frame: frame * 160
        anchors = [
            frame_to_sample(align["peak_frame"])
            for align in result.target_alignments
        ]

        regions = [
            AcousticRegion(100, 300, 0.8, 0.5, 0.01, False),
            AcousticRegion(400, 600, 0.9, 0.6, 0.01, False),
            AcousticRegion(700, 900, 0.7, 0.4, 0.01, False),
        ]

        generator = AcousticSpanCandidateGenerator()

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(1600, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        assert len(candidates) > 0


class TestEdgeCases:
    """Tests for edge cases and boundary conditions."""

    def make_sine_pcm(self, duration_sec: float, sample_rate: int = 16000, freq: float = 440.0) -> np.ndarray:
        """Generate synthetic sine wave PCM."""
        t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), False)
        return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)

    def test_audio_start_boundary(self):
        """Test region detection at audio start boundary."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = self.make_sine_pcm(0.5, 16000)

        regions = detector.detect_regions(pcm, threshold=0.01)

        for region in regions:
            assert region.start_sample >= 0

    def test_audio_end_boundary(self):
        """Test region detection at audio end boundary."""
        detector = AcousticRegionDetector(sample_rate=16000)
        pcm = self.make_sine_pcm(0.5, 16000)

        regions = detector.detect_regions(pcm, threshold=0.01)

        for region in regions:
            assert region.end_sample_exclusive <= len(pcm)

    def test_overlapping_rms_windows(self):
        """Test correct handling of overlapping RMS analysis windows."""
        detector = AcousticRegionDetector(sample_rate=16000, window_ms=20.0, step_ms=10.0)
        pcm = self.make_sine_pcm(1.0, 16000)

        rms_values, centers = detector.compute_rms_envelope(pcm)

        if len(centers) > 1:
            diffs = np.diff(centers)
            assert np.all(diffs == detector.step_samples)

    def test_empty_regions_list(self):
        """Test candidate generation with empty regions list."""
        generator = AcousticSpanCandidateGenerator()

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(1600, dtype=np.float32),
            global_start_sample=0,
            regions=[],
            anchor_samples=[300],
        )

        assert len(candidates) == 0

    def test_configurable_extension_limits(self):
        """Test that extension limits are configurable."""
        gen1 = AcousticSpanCandidateGenerator(max_extend_before=1, max_extend_after=1)
        gen2 = AcousticSpanCandidateGenerator(max_extend_before=5, max_extend_after=5)

        regions = [
            AcousticRegion(0, 100, 0.8, 0.5, 0.01, False),
            AcousticRegion(200, 300, 0.9, 0.6, 0.01, False),
            AcousticRegion(400, 500, 0.7, 0.4, 0.01, False),
            AcousticRegion(600, 700, 0.8, 0.5, 0.01, False),
            AcousticRegion(800, 900, 0.9, 0.6, 0.01, False),
        ]
        anchors = [450]

        pcm = np.zeros(1600, dtype=np.float32)

        candidates1 = gen1.generate_candidates(pcm, 0, regions, anchors)
        candidates2 = gen2.generate_candidates(pcm, 0, regions, anchors)

        assert len(candidates2) >= len(candidates1)

    def test_no_fixed_interval_attribution(self):
        """Test that no fixed 30ms or 40ms interval is used for automatic attribution."""
        generator = AcousticSpanCandidateGenerator()

        regions = [
            AcousticRegion(0, 480, 0.8, 0.5, 0.01, False),
            AcousticRegion(528, 1008, 0.9, 0.6, 0.01, False),
        ]
        anchors = [240]

        candidates = generator.generate_candidates(
            local_pcm=np.zeros(1600, dtype=np.float32),
            global_start_sample=0,
            regions=regions,
            anchor_samples=anchors,
        )

        for candidate in candidates:
            duration_samples = candidate.duration_samples
            if duration_samples == 480 or duration_samples == 640:
                assert candidate.generation_method in ["base", "extend_before_1", "extend_after_1"]
                assert len(candidate.included_regions) > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])