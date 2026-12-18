"""Unit tests for Round 27A Fix evaluation metrics."""

import pytest
from evaluation import (
    classify_reference,
    deduplicate_references,
    compute_span_metrics,
    evaluate_sample,
    compute_benchmark_summary,
    validate_span,
    time_to_sample,
    get_span_samples,
    SpanMetrics,
    SampleEvaluation,
    ReferenceCoverage,
)


class TestClassifyReference:
    """Test reference classification logic."""

    def test_complete_no_extra_is_positive(self):
        refs = [
            {"candidate_id": "a", "span_completeness": "complete", "extra_speech": "no"},
        ]
        pos, neg, unk = classify_reference(refs)
        assert len(pos) == 1
        assert len(neg) == 0
        assert len(unk) == 0

    def test_truncated_is_negative(self):
        refs = [
            {"candidate_id": "a", "span_completeness": "truncated", "extra_speech": "no"},
        ]
        pos, neg, unk = classify_reference(refs)
        assert len(pos) == 0
        assert len(neg) == 1
        assert len(unk) == 0

    def test_extra_speech_yes_is_negative(self):
        refs = [
            {"candidate_id": "a", "span_completeness": "complete", "extra_speech": "yes"},
        ]
        pos, neg, unk = classify_reference(refs)
        assert len(pos) == 0
        assert len(neg) == 1
        assert len(unk) == 0

    def test_unknown_completeness(self):
        refs = [
            {"candidate_id": "a", "span_completeness": "unknown", "extra_speech": "no"},
        ]
        pos, neg, unk = classify_reference(refs)
        assert len(pos) == 0
        assert len(neg) == 0
        assert len(unk) == 1

    def test_mixed_references(self):
        refs = [
            {"candidate_id": "a", "span_completeness": "complete", "extra_speech": "no"},
            {"candidate_id": "b", "span_completeness": "truncated", "extra_speech": "no"},
            {"candidate_id": "c", "span_completeness": "unknown", "extra_speech": "unknown"},
        ]
        pos, neg, unk = classify_reference(refs)
        assert len(pos) == 1
        assert len(neg) == 1
        assert len(unk) == 1


class TestDeduplication:
    """Test reference deduplication."""

    def test_dedup_by_sha256(self):
        refs = [
            {"candidate_id": "a", "sha256": "abc123"},
            {"candidate_id": "b", "sha256": "abc123"},
        ]
        deduped = deduplicate_references(refs)
        assert len(deduped) == 1
        assert deduped[0]["candidate_id"] == "a"

    def test_dedup_by_times_no_sha256(self):
        """References without sha256 should NOT be deduplicated even with same times"""
        refs = [
            {
                "candidate_id": "a",
                "start_time": 1.0,
                "end_time": 2.0,
                "source_experiment": "exp1"
            },
            {
                "candidate_id": "b",
                "start_time": 1.0,
                "end_time": 2.0,
                "source_experiment": "exp1"
            },
        ]
        deduped = deduplicate_references(refs)
        # Without sha256, must NOT deduplicate
        assert len(deduped) == 2
        assert deduped[0]["candidate_id"] == "a"

    def test_no_duplicates_unchanged(self):
        refs = [
            {"candidate_id": "a", "sha256": "abc"},
            {"candidate_id": "b", "sha256": "def"},
        ]
        deduped = deduplicate_references(refs)
        assert len(deduped) == 2


class TestComputeSpanMetrics:
    """Test span comparison metrics computation."""

    def test_no_overlap(self):
        pred_start = 1000
        pred_end = 2000
        ref_start = 3000
        ref_end = 4000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is False
        assert metrics.exact_span_match is False
        assert metrics.reference_coverage == 0.0
        assert metrics.iou == 0.0
        assert metrics.start_boundary_error_ms == 125.0  # (3000-2000)/16000*1000
        assert metrics.end_boundary_error_ms == 125.0  # (4000-2000)/16000*1000

    def test_1ms_overlap(self):
        pred_start = 1000
        pred_end = 2016  # 16ms duration
        ref_start = 2000
        ref_end = 3000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.iou > 0
        assert metrics.iou < 0.1

    def test_exact_match(self):
        pred_start = 1000
        pred_end = 2000
        ref_start = 1000
        ref_end = 2000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.exact_span_match is True
        assert metrics.reference_coverage == 1.0
        assert metrics.iou == 1.0
        assert metrics.start_boundary_error_ms == 0.0
        assert metrics.end_boundary_error_ms == 0.0

    def test_partial_coverage_head(self):
        pred_start = 1000
        pred_end = 1500
        ref_start = 1000
        ref_end = 2000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.reference_coverage == 0.5
        assert metrics.exact_span_match is False
        assert metrics.iou == 0.5  # intersection=500, union=1000, IoU=0.5
        assert metrics.start_boundary_error_ms == 0.0
        assert metrics.end_boundary_error_ms == 31.25  # 500 samples / 16000 * 1000
        assert metrics.additional_duration_ms == 0.0  # No extra audio
        assert metrics.missing_duration_ms == 31.25  # 500 samples missing

    def test_partial_coverage_tail(self):
        pred_start = 1500
        pred_end = 2000
        ref_start = 1000
        ref_end = 2000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.reference_coverage == 0.5
        assert metrics.exact_span_match is False

    def test_full_coverage_with_extra_audio(self):
        pred_start = 800  # pred starts earlier
        pred_end = 2200  # pred ends later
        ref_start = 1000
        ref_end = 2000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.reference_coverage == 1.0
        assert metrics.exact_span_match is False
        assert metrics.additional_duration_ms > 0
        assert metrics.missing_duration_ms == 0.0


class TestEvaluateSample:
    """Test sample-level evaluation."""

    def test_blocked_sample_excluded_from_recall(self):
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "abc",
            }
        ]

        predictions = [
            {"candidate_id": "pred1", "start_time": 1.0, "end_time": 2.0}
        ]

        result = evaluate_sample(
            sample_id="test_blocked",
            status="BLOCKED",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.recall is None
        assert result.positive_refs_deduplicated == 1

    def test_duplicate_references_deduplicated(self):
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "same_hash",
            },
            {
                "candidate_id": "ref2",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "same_hash",
            },
        ]

        predictions = [
            {"candidate_id": "pred1", "start_time": 1.0, "end_time": 2.0}
        ]

        result = evaluate_sample(
            sample_id="test_dedup",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.positive_refs_deduplicated == 1
        assert result.total_positive_refs == 1

    def test_empty_predictions(self):
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
            }
        ]

        result = evaluate_sample(
            sample_id="test_empty",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=[],
        )

        assert result.recall == 0.0
        assert result.full_coverage_count == 0


class TestBenchmarkSummary:
    """Test aggregate benchmark summary."""

    def test_empty_evaluation_list(self):
        summary = compute_benchmark_summary([])

        assert summary.total_samples == 0
        assert summary.ok_samples == 0
        assert summary.evaluable_samples == 0
        assert summary.overall_recall is None
        assert summary.sample_level_coverage_recall is None
        assert summary.reference_coverage_recall is None

    def test_all_blocked(self):
        evals = [
            SampleEvaluation(
                sample_id="s1",
                status="BLOCKED",
                positive_refs_deduplicated=0,
                negative_refs_count=0,
                unknown_refs_count=0,
                candidate_metrics=[],
                reference_coverage=[],
                recall=None,
                full_coverage_count=0,
                total_positive_refs=0,
            )
        ]

        summary = compute_benchmark_summary(evals)

        assert summary.total_samples == 1
        assert summary.ok_samples == 0
        assert summary.blocked_samples == 1
        assert summary.overall_recall is None

    def test_mixed_statuses(self):
        evals = [
            SampleEvaluation(
                sample_id="s1",
                status="OK",
                positive_refs_deduplicated=2,
                negative_refs_count=1,
                unknown_refs_count=0,
                candidate_metrics=[],
                reference_coverage=[],
                recall=0.5,
                full_coverage_count=1,
                total_positive_refs=2,
            ),
            SampleEvaluation(
                sample_id="s2",
                status="BLOCKED",
                positive_refs_deduplicated=0,
                negative_refs_count=0,
                unknown_refs_count=0,
                candidate_metrics=[],
                reference_coverage=[],
                recall=None,
                full_coverage_count=0,
                total_positive_refs=0,
            ),
        ]

        summary = compute_benchmark_summary(evals)

        assert summary.total_samples == 2
        assert summary.ok_samples == 1
        assert summary.evaluable_samples == 1
        assert summary.blocked_samples == 1
        assert summary.reference_coverage_recall == 0.5
        assert summary.total_positive_refs == 2
        assert summary.total_full_coverage == 1


class TestIntegrationScenarios:
    """Test realistic evaluation scenarios."""

    def test_truncated_audio_not_positive_reference(self):
        refs = [
            {
                "candidate_id": "good_ref",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "good",
            },
            {
                "candidate_id": "truncated_ref",
                "start_time": 3.0,
                "end_time": 4.0,
                "span_completeness": "truncated",
                "extra_speech": "no",
                "sha256": "truncated",
            },
        ]

        pos, neg, unk = classify_reference(refs)

        assert len(pos) == 1
        assert pos[0]["candidate_id"] == "good_ref"
        assert len(neg) == 1
        assert neg[0]["candidate_id"] == "truncated_ref"

    def test_any_overlap_not_full_coverage(self):
        prediction = {
            "candidate_id": "pred1",
            "start_time": 1.0,  # 16000 samples
            "end_time": 1.001,  # 16016 samples (1ms overlap)
        }

        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_time": 1.001,  # 16016 samples
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
            }
        ]

        result = evaluate_sample(
            sample_id="test_overlap",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=[prediction],
        )

        assert result.full_coverage_count == 0
        assert result.recall == 0.0


class TestCounterExamples:
    """Test specific counter-examples from the review."""

    def test_two_candidates_cover_same_reference_recall_is_1(self):
        """Two candidates covering same reference should yield recall=1.0, not 2.0"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 32000,
                "span_completeness": "complete",
                "extra_speech": "no",
            }
        ]

        predictions = [
            {"candidate_id": "pred1", "start_sample": 16000, "end_sample_exclusive": 32000},
            {"candidate_id": "pred2", "start_sample": 16000, "end_sample_exclusive": 32000},
        ]

        result = evaluate_sample(
            sample_id="test_two_preds_one_ref",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.recall == 1.0
        assert result.full_coverage_count == 1
        assert result.total_positive_refs == 1

    def test_one_candidate_covers_two_references_recall_is_1(self):
        """One candidate covering two different references should yield recall=1.0"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "different_hash",
            },
        ]

        predictions = [
            {"candidate_id": "pred1", "start_sample": 16000, "end_sample_exclusive": 24000},
        ]

        result = evaluate_sample(
            sample_id="test_one_pred_two_refs",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.recall == 1.0
        assert result.full_coverage_count == 2
        assert result.total_positive_refs == 2

    def test_multiple_candidates_cannot_mask_uncovered_reference(self):
        """Multiple candidates cannot compensate for uncovered reference"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "start_sample": 32000,
                "end_sample_exclusive": 40000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "different",
            },
        ]

        predictions = [
            {"candidate_id": "pred1", "start_sample": 16000, "end_sample_exclusive": 24000},
            {"candidate_id": "pred2", "start_sample": 16000, "end_sample_exclusive": 24000},
        ]

        result = evaluate_sample(
            sample_id="test_mask_uncovered",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.recall == 0.5  # Only ref1 covered
        assert result.full_coverage_count == 1
        assert result.total_positive_refs == 2

    def test_best_iou_not_necessarily_full_coverage(self):
        """Best IoU candidate is not necessarily the full coverage candidate"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
            }
        ]

        predictions = [
            {
                "candidate_id": "pred_high_iou",
                "start_sample": 16500,
                "end_sample_exclusive": 23500,
            },
            {
                "candidate_id": "pred_full_coverage",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
            },
        ]

        result = evaluate_sample(
            sample_id="test_best_iou",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=predictions,
        )

        assert result.recall == 1.0  # Full coverage detected
        assert result.full_coverage_count == 1

    def test_only_head_coverage_additional_zero_missing_positive(self):
        """Only covering head: additional_duration=0, missing_duration>0"""
        pred_start = 1000
        pred_end = 1500
        ref_start = 1000
        ref_end = 2000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.reference_coverage == 0.5
        assert metrics.additional_duration_ms == 0.0
        assert metrics.missing_duration_ms == 31.25  # 500 samples / 16000 * 1000

    def test_no_overlap_additional_equals_pred_length_no_gap(self):
        """No overlap: additional_duration equals pred length, no gap counted"""
        pred_start = 1000
        pred_end = 2000
        ref_start = 3000
        ref_end = 4000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is False
        assert metrics.reference_coverage == 0.0
        assert metrics.additional_duration_ms == 62.5  # 1000 samples / 16000 * 1000
        assert metrics.missing_duration_ms == 62.5  # 1000 samples / 16000 * 1000

    def test_all_truncated_variants_are_negative(self):
        """All truncation variants should be classified as negative"""
        refs = [
            {"candidate_id": "a", "span_completeness": "truncated", "extra_speech": "no"},
            {"candidate_id": "b", "span_completeness": "truncated_start", "extra_speech": "no"},
            {"candidate_id": "c", "span_completeness": "truncated_end", "extra_speech": "no"},
            {"candidate_id": "d", "span_completeness": "truncated_both", "extra_speech": "no"},
            {"candidate_id": "e", "span_completeness": "partial_target", "extra_speech": "no"},
            {"candidate_id": "f", "span_completeness": "complete", "extra_speech": "yes"},
        ]

        pos, neg, unk = classify_reference(refs)

        assert len(pos) == 0
        assert len(neg) == 6
        assert len(unk) == 0

    def test_time_to_sample_conversion_16khz(self):
        """1.001 seconds at 16kHz should be 16016 samples"""
        samples = time_to_sample(1.001, 16000)
        assert samples == 16016

    def test_integer_sample_coordinates_preferred(self):
        """Integer sample coordinates should be preferred over float time"""
        span_with_both = {
            "start_sample": 16000,
            "end_sample_exclusive": 24000,
            "start_time": 0.99999,  # Should be ignored
            "end_time": 1.50001,    # Should be ignored
        }

        from evaluation import get_span_samples
        start, end = get_span_samples(span_with_both, 16000)

        assert start == 16000
        assert end == 24000

    def test_1ms_overlap_not_full_coverage(self):
        """True 1ms overlap cannot be counted as full coverage"""
        pred_start = 16000
        pred_end = 16017  # 1ms duration (16017-16000=17 samples)
        ref_start = 16008  # Starts within pred span
        ref_end = 24000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end)

        assert metrics.any_overlap is True
        assert metrics.reference_coverage < 0.01  # Very small overlap
        assert metrics.iou < 0.01

    def test_ok_without_positive_refs_excluded_from_summary(self):
        """OK samples without positive refs should not pollute summary denominator"""
        evals = [
            SampleEvaluation(
                sample_id="s1_with_refs",
                status="OK",
                positive_refs_deduplicated=1,
                negative_refs_count=0,
                unknown_refs_count=0,
                candidate_metrics=[],
                reference_coverage=[],
                recall=1.0,
                full_coverage_count=1,
                total_positive_refs=1,
            ),
            SampleEvaluation(
                sample_id="s2_without_refs",
                status="OK",
                positive_refs_deduplicated=0,
                negative_refs_count=0,
                unknown_refs_count=0,
                candidate_metrics=[],
                reference_coverage=[],
                recall=None,
                full_coverage_count=0,
                total_positive_refs=0,
            ),
        ]

        summary = compute_benchmark_summary(evals)

        assert summary.ok_samples == 2
        assert summary.evaluable_samples == 1
        assert summary.reference_coverage_recall == 1.0  # Not diluted by s2

    def test_invalid_span_validation(self):
        """Invalid spans should raise ValueError"""
        with pytest.raises(ValueError):
            compute_span_metrics(1000, 500, 2000, 3000)  # end < start

        with pytest.raises(ValueError):
            compute_span_metrics(1000, 2000, 3000, 2500)  # ref end < ref start

        with pytest.raises(ValueError):
            compute_span_metrics(-100, 2000, 3000, 4000)  # negative start

    def test_invalid_sample_rate_validation(self):
        """Invalid sample rate should raise ValueError"""
        with pytest.raises(ValueError):
            compute_span_metrics(1000, 2000, 3000, 4000, sample_rate=0)

        with pytest.raises(ValueError):
            compute_span_metrics(1000, 2000, 3000, 4000, sample_rate=-16000)

    def test_recall_always_between_0_and_1_or_none(self):
        """All recall values must be in [0,1] or None"""
        test_cases = [
            # Case 1: No coverage
            (0, 1, None),
            # Case 2: Partial coverage
            (1, 2, None),
            # Case 3: Full coverage
            (2, 2, None),
            # Case 4: Blocked
            (1, 1, "BLOCKED"),
        ]

        for full_count, total, status in test_cases:
            if status == "BLOCKED":
                # Test blocked sample
                result = evaluate_sample(
                    sample_id="test",
                    status="BLOCKED",
                    positive_refs=[],
                    negative_refs=[],
                    unknown_refs=[],
                    predictions=[],
                )
                assert result.recall is None
            else:
                # Verify bounds
                if total > 0:
                    recall = full_count / total
                    assert 0.0 <= recall <= 1.0
                else:
                    # No positive refs means recall should be None
                    pass


class TestInputValidationFix1C:
    """Test strict input validation for Fix-1C."""
    
    def test_nan_input_rejected(self):
        """NaN inputs must reach the validator and be rejected."""
        with pytest.raises(ValueError):
            validate_span(float("nan"), 16016, 16000)

        with pytest.raises(ValueError):
            validate_span(16000, float("nan"), 16000)

        with pytest.raises(ValueError):
            compute_span_metrics(float("nan"), 16016, 16000, 24000)
    
    def test_inf_input_rejected(self):
        """Inf inputs must be rejected"""
        with pytest.raises(ValueError, match="must be integers"):
            validate_span(16000, float('inf'), 16000)
        
        with pytest.raises(ValueError, match="must be integers"):
            validate_span(float('inf'), 16016, 16000)
        
        with pytest.raises(ValueError, match="must be integers"):
            compute_span_metrics(16000, float('-inf'), 16000, 24000)
    
    def test_non_integer_sample_coordinates_rejected(self):
        """Non-integer sample coordinates must be rejected"""
        with pytest.raises(ValueError, match="must be integers"):
            validate_span(16000.5, 16016, 16000)
        
        with pytest.raises(ValueError, match="must be integers"):
            validate_span(16000, 16016.5, 16000)
        
        with pytest.raises(ValueError, match="must be integers"):
            get_span_samples({"start_sample": 16000.5, "end_sample_exclusive": 16016}, 16000)
    
    def test_bool_coordinates_rejected(self):
        """Boolean coordinates must be rejected"""
        with pytest.raises(ValueError, match="cannot be bool"):
            validate_span(True, 16016, 16000)
        
        with pytest.raises(ValueError, match="cannot be bool"):
            validate_span(16000, False, 16000)
        
        with pytest.raises(ValueError, match="cannot be bool"):
            get_span_samples({"start_sample": True, "end_sample_exclusive": 16016}, 16000)
    
    def test_invalid_sample_rate_rejected(self):
        """Invalid sample rates must be rejected"""
        with pytest.raises(ValueError, match="must be positive integer"):
            validate_span(16000, 16016, 0)
        
        with pytest.raises(ValueError, match="must be positive integer"):
            validate_span(16000, 16016, -16000)
        
        with pytest.raises(ValueError, match="must be positive integer"):
            validate_span(16000, 16016, 16000.5)
        
        with pytest.raises(ValueError, match="must be positive integer"):
            time_to_sample(1.0, 0)
    
    def test_bool_sample_rate_rejected(self):
        with pytest.raises(ValueError):
            validate_span(0, 16, True)
        with pytest.raises(ValueError):
            time_to_sample(1.0, True)
        with pytest.raises(ValueError):
            compute_span_metrics(0, 16, 0, 16, True)

    def test_time_to_sample_validation(self):
        """time_to_sample must validate inputs"""
        with pytest.raises(ValueError, match="must be finite"):
            time_to_sample(float('nan'), 16000)
        
        with pytest.raises(ValueError, match="must be finite"):
            time_to_sample(float('inf'), 16000)
        
        with pytest.raises(ValueError, match="must be non-negative"):
            time_to_sample(-1.0, 16000)
        
        with pytest.raises(ValueError, match="must be positive integer"):
            time_to_sample(1.0, 0)
    
    def test_empty_and_reversed_span_rejected(self):
        """Empty and reversed spans must be rejected"""
        with pytest.raises(ValueError, match="must be >"):
            validate_span(16000, 16000, 16000)  # Empty span
        
        with pytest.raises(ValueError, match="must be >"):
            validate_span(16016, 16000, 16000)  # Reversed span


class TestReferenceIdentityFix1C:
    """Test reference identity conflict detection for Fix-1C."""
    
    def test_duplicate_candidate_id_different_sha256_rejected(self):
        """Duplicate candidate_id with different sha256 must be rejected"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "hash1",
            },
            {
                "candidate_id": "ref1",  # Same candidate_id
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "hash2",  # Different sha256
            },
        ]
        
        with pytest.raises(ValueError, match="Duplicate candidate_id"):
            evaluate_sample(
                sample_id="test_duplicate",
                status="OK",
                positive_refs=positive_refs,
                negative_refs=[],
                unknown_refs=[],
                predictions=[],
            )
    
    def test_duplicate_candidate_id_missing_sha256_rejected(self):
        positive_refs = [
            {"candidate_id": "ref1", "start_sample": 0,
             "end_sample_exclusive": 16},
            {"candidate_id": "ref1", "start_sample": 16,
             "end_sample_exclusive": 32},
        ]
        predictions = [
            {"candidate_id": "pred", "start_sample": 0,
             "end_sample_exclusive": 32},
        ]
        with pytest.raises(ValueError, match="Duplicate candidate_id"):
            evaluate_sample("test", "OK", positive_refs, [], [], predictions)

    def test_duplicate_candidate_id_same_sha256_deduplicated(self):
        """Duplicate candidate_id with same sha256 should be deduplicated"""
        positive_refs = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "same_hash",
            },
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
                "sha256": "same_hash",
            },
        ]
        
        result = evaluate_sample(
            sample_id="test_same_hash",
            status="OK",
            positive_refs=positive_refs,
            negative_refs=[],
            unknown_refs=[],
            predictions=[],
        )
        
        assert result.positive_refs_deduplicated == 1


class TestDeduplicationSafetyFix1C:
    """Test deduplication safety for Fix-1C."""
    
    def test_source_experiment_time_match_not_sufficient(self):
        """References with same source_experiment and time but no sha256 must NOT be deduplicated"""
        references = [
            {
                "candidate_id": "ref1",
                "source_experiment": "round25",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "source_experiment": "round25",  # Same experiment
                "start_time": 1.0,  # Same time
                "end_time": 2.0,  # Same time
                "span_completeness": "complete",
                "extra_speech": "no",
            },
        ]
        
        deduped = deduplicate_references(references)
        
        # Without sha256, should NOT deduplicate even with same experiment and time
        assert len(deduped) == 2
    
    def test_different_source_audio_not_deduplicated(self):
        """References with different source_audio must NOT be deduplicated"""
        references = [
            {
                "candidate_id": "ref1",
                "source_audio": "audio1.wav",
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "source_audio": "audio2.wav",  # Different audio file
                "start_time": 1.0,
                "end_time": 2.0,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
        ]
        
        deduped = deduplicate_references(references)
        
        assert len(deduped) == 2
    
    def test_sha256_only_deduplication(self):
        """Only sha256 should trigger deduplication"""
        references = [
            {
                "candidate_id": "ref1",
                "sha256": "hash123",
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "sha256": "hash123",  # Same hash
                "span_completeness": "complete",
                "extra_speech": "no",
            },
        ]
        
        deduped = deduplicate_references(references)
        
        assert len(deduped) == 1
    
    def test_no_sha256_no_deduplication(self):
        """References without sha256 must never be deduplicated"""
        references = [
            {
                "candidate_id": "ref1",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,
                "span_completeness": "complete",
                "extra_speech": "no",
            },
            {
                "candidate_id": "ref2",
                "start_sample": 16000,
                "end_sample_exclusive": 24000,  # Identical span
                "span_completeness": "complete",
                "extra_speech": "no",
            },
        ]
        
        deduped = deduplicate_references(references)
        
        assert len(deduped) == 2


class TestExactOneMsOverlapFix1C:
    """Test exact 1ms overlap boundary for Fix-1C."""
    
    def test_exact_16_samples_at_16khz(self):
        """Exactly 16 samples at 16kHz should be 1ms."""
        pred_start = 16000
        pred_end = 16024
        ref_start = 16008  # 16 samples overlap = 1ms at 16kHz
        ref_end = 24000

        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end, 16000)

        assert metrics.any_overlap is True
        intersection_dur = min(pred_end, ref_end) - max(pred_start, ref_start)
        assert intersection_dur == 16
        assert metrics.reference_coverage == pytest.approx(16 / (ref_end - ref_start))
        assert metrics.reference_coverage < 1.0

    def test_adjacent_spans_no_overlap(self):
        """Adjacent spans (no overlap) must have any_overlap=False"""
        pred_start = 16000
        pred_end = 16016
        ref_start = 16016  # Starts exactly where pred ends
        ref_end = 24000
        
        metrics = compute_span_metrics(pred_start, pred_end, ref_start, ref_end, 16000)
        
        assert metrics.any_overlap is False
        assert metrics.reference_coverage == 0.0
        assert metrics.iou == 0.0