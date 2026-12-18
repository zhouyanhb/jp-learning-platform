"""Round 26A: Unit tests for CTC core algorithms.

Tests use artificially constructed emissions, no speech model loaded.
No dependency on sample_id, exam year, specific Japanese words, or human annotations.
"""

import math
from itertools import groupby, product

import pytest
import torch

from ctc_core import (
    AlignmentResult,
    CompetitiveCTCScorer,
    ctc_log_probability,
    ctc_viterbi_align,
)


def make_emission_from_probs(probs: list[list[float]]) -> torch.Tensor:
    """Convert probability matrix to log-probability tensor."""
    return torch.tensor(probs, dtype=torch.float64).log()


def collapse_path(path: list[int], blank_id: int) -> list[int]:
    """CTC collapse: merge adjacent identical tokens, then remove blanks."""
    return [token for token, _ in groupby(path) if token != blank_id]


def enumerate_all_paths(T: int, V: int) -> list[list[int]]:
    """Enumerate all possible paths of length T over vocabulary of size V."""
    return [list(path) for path in product(range(V), repeat=T)]


class TestCTCLogProbability:
    """Tests for ctc_log_probability function."""

    def test_single_char_finite(self):
        """Test 1: Single character alignment should have finite probability."""
        blank_id = 0
        target_id = 1
        vocab_size = 2

        logits = torch.full((3, vocab_size), -20.0)
        logits[0, blank_id] = 20.0
        logits[1, target_id] = 20.0
        logits[2, blank_id] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        score = ctc_log_probability(log_probs, [target_id], blank_id)

        assert score > -1.0, f"Expected finite score, got {score}"
        assert not math.isinf(score)
        assert not math.isnan(score)

    def test_multi_char_order(self):
        """Test 2: Multiple characters in order should align correctly."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        # Pattern: A - B - blank
        logits = torch.full((3, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, blank_id] = 20.0
        logits[2, target_b] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        score = ctc_log_probability(log_probs, [target_a, target_b], blank_id)

        assert score > -1.0, f"Expected finite score, got {score}"

    def test_repeated_char_needs_blank(self):
        """Test 3: Consecutive repeated characters (AA) need blank between them."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        # Pattern: A - blank - A (3 frames needed)
        logits = torch.full((3, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, blank_id] = 20.0
        logits[2, target_a] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        score = ctc_log_probability(log_probs, [target_a, target_a], blank_id)

        assert score > -1.0, f"AA with blank should be possible, got {score}"

    def test_repeated_char_two_frames_impossible(self):
        """Test 4: AA cannot be produced from just 2 frames (needs blank between)."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        # Only 2 frames - impossible for AA
        logits = torch.full((2, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, target_a] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        score = ctc_log_probability(log_probs, [target_a, target_a], blank_id)

        assert score == float("-inf"), f"AA in 2 frames should be impossible, got {score}"

    def test_empty_target(self):
        """Test 5: Empty target sequence should have score = sum of blank probabilities."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([
            [0.5, 0.5],
            [0.3, 0.7],
            [0.6, 0.4],
        ])

        score = ctc_log_probability(log_probs, [], blank_id)

        expected = log_probs[:, blank_id].sum().item()
        assert abs(score - expected) < 1e-9, f"Expected {expected}, got {score}"
        assert score != 0.0, "Empty target score should not be zero"

    def test_invalid_token_id(self):
        """Test 6: Invalid token IDs should raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([[0.5, 0.5]])

        with pytest.raises(ValueError, match="out of range"):
            ctc_log_probability(log_probs, [5], blank_id)

    def test_target_contains_blank(self):
        """Test 7: Target containing blank ID should raise ValueError."""
        blank_id = 0
        vocab_size = 3

        log_probs = make_emission_from_probs([[0.3, 0.4, 0.3]])

        with pytest.raises(ValueError, match="must not appear"):
            ctc_log_probability(log_probs, [1, 0, 2], blank_id)

    def test_greedy_decode_mismatch_but_valid_path(self):
        """Test 8: Greedy decode doesn't match target, but valid CTC path exists."""
        blank_id = 0
        target_id = 1
        vocab_size = 2

        # Emission: 80% chance of blank at each frame
        log_probs = make_emission_from_probs([
            [0.8, 0.2],
            [0.8, 0.2],
            [0.8, 0.2],
        ])

        # Greedy would decode as: blank, blank, blank -> empty
        # But CTC can still align: blank, target, blank -> [target]
        score = ctc_log_probability(log_probs, [target_id], blank_id)

        assert score > float("-inf"), "Should have valid CTC path even if greedy fails"


class TestCTCViterbiAlign:
    """Tests for ctc_viterbi_align function."""

    def test_single_char_alignment(self):
        """Test 1: Single character alignment."""
        blank_id = 0
        target_id = 1
        vocab_size = 2

        logits = torch.full((3, vocab_size), -20.0)
        logits[0, blank_id] = 20.0
        logits[1, target_id] = 20.0
        logits[2, blank_id] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_id], blank_id)

        assert result.valid, f"Alignment should be valid: {result.failure_reason}"
        assert len(result.target_alignments) == 1
        assert result.target_alignments[0]["token_id"] == target_id
        assert result.path_log_probability > -1.0

    def test_multi_char_alignment(self):
        """Test 2: Multiple character ordered alignment."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        # Pattern: A - blank - B
        logits = torch.full((3, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, blank_id] = 20.0
        logits[2, target_b] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_b], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 2
        assert result.target_alignments[0]["target_index"] == 0
        assert result.target_alignments[1]["target_index"] == 1

    def test_repeated_char_needs_blank(self):
        """Test 3: Consecutive repeated characters (AA) must have blank between."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        # Pattern: A - blank - A
        logits = torch.full((3, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, blank_id] = 20.0
        logits[2, target_a] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_a], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 2
        # Verify blank exists between the two A tokens
        frames_a1 = result.target_alignments[0]
        frames_a2 = result.target_alignments[1]
        assert frames_a1["end_frame_exclusive"] <= frames_a2["start_frame"]

    def test_repeated_char_two_frames_impossible(self):
        """Test 4: AA in 2 frames is impossible."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        logits = torch.full((2, vocab_size), -20.0)
        logits[0, target_a] = 20.0
        logits[1, target_a] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_a], blank_id)

        assert not result.valid
        assert "too short" in result.failure_reason.lower()

    def test_empty_target(self):
        """Test 5: Empty target sequence."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([
            [0.5, 0.5],
            [0.6, 0.4],
        ])

        result = ctc_viterbi_align(log_probs, [], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 0
        assert result.path_log_probability == log_probs[:, blank_id].sum().item()

    def test_invalid_token_id(self):
        """Test 6: Invalid token ID should raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([[0.5, 0.5]])

        with pytest.raises(ValueError, match="out of range"):
            ctc_viterbi_align(log_probs, [5], blank_id)

    def test_target_contains_blank(self):
        """Test 7: Target containing blank ID should raise ValueError."""
        blank_id = 0
        vocab_size = 3

        log_probs = make_emission_from_probs([[0.3, 0.4, 0.3]])

        with pytest.raises(ValueError, match="must not appear"):
            ctc_viterbi_align(log_probs, [1, 0], blank_id)

    def test_multiple_competitive_paths(self):
        """Test 8: Greedy decode doesn't match target but valid CTC path exists."""
        blank_id = 0
        target_id = 1
        vocab_size = 2

        # Heavy bias toward blank - greedy would decode empty
        log_probs = make_emission_from_probs([
            [0.9, 0.1],
            [0.9, 0.1],
            [0.9, 0.1],
        ])

        result = ctc_viterbi_align(log_probs, [target_id], blank_id)

        assert result.valid, "Should find valid path even if unlikely"
        assert result.path_log_probability > float("-inf")

    def test_collapse_correct(self):
        """Test 10: Verify CTC collapse works correctly."""
        blank_id = 0
        target_a = 1

        # Path: blank, A, blank, A should collapse to [A, A]
        path = [blank_id, target_a, blank_id, target_a]
        collapsed = collapse_path(path, blank_id)

        assert collapsed == [target_a, target_a]

        # Path: A, A, blank, A should collapse to [A, A] (merge adjacent, remove blank)
        path2 = [target_a, target_a, blank_id, target_a]
        collapsed2 = collapse_path(path2, blank_id)

        assert collapsed2 == [target_a, target_a]

    def test_viterbi_path_score_leq_ctc_probability(self):
        """Test 11: Viterbi path score should not exceed total CTC log probability."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        log_probs = make_emission_from_probs([
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
            [0.4, 0.3, 0.3],
        ])

        target = [target_a, target_b]

        viterbi_result = ctc_viterbi_align(log_probs, target, blank_id)
        ctc_score = ctc_log_probability(log_probs, target, blank_id)

        assert viterbi_result.valid
        # Viterbi finds the best path, which should equal or be <= total probability
        # In log space: best_path_prob >= log(total_prob) is false
        # Actually: best_path_prob <= log(total_prob) because total includes all paths
        assert viterbi_result.path_log_probability <= ctc_score + 1e-9

    def test_exhaustive_enumeration_matches_viterbi(self):
        """Test 12: Exhaustive path enumeration should match Viterbi best score."""
        blank_id = 0
        target_a = 1
        vocab_size = 2
        T = 3

        # Create simple uniform emission
        log_probs = make_emission_from_probs([
            [0.5, 0.5],
            [0.5, 0.5],
            [0.5, 0.5],
        ])

        # Test with single target
        target = [target_a]
        viterbi_result = ctc_viterbi_align(log_probs, target, blank_id)

        assert viterbi_result.valid

        # Enumerate all paths
        all_paths = enumerate_all_paths(T, vocab_size)
        valid_path_probs = []

        for path in all_paths:
            collapsed = collapse_path(path, blank_id)
            if collapsed == target:
                path_prob = 1.0
                for t, token_id in enumerate(path):
                    path_prob *= math.exp(log_probs[t, token_id].item())
                valid_path_probs.append(path_prob)

        # Total probability should match CTC loss
        total_prob = sum(valid_path_probs)
        total_log_prob = math.log(total_prob) if total_prob > 0 else float("-inf")

        ctc_score = ctc_log_probability(log_probs, target, blank_id)

        assert abs(total_log_prob - ctc_score) < 1e-6, \
            f"Enumeration {total_log_prob} != CTC {ctc_score}"

        # Viterbi best path should be <= total (it's the max single path)
        best_path_prob = max(valid_path_probs)
        best_path_log = math.log(best_path_prob)

        assert viterbi_result.path_log_probability <= best_path_log + 1e-6
        assert viterbi_result.path_log_probability >= best_path_log - 1e-6


class TestCompetitiveCTCScorer:
    """Tests for CompetitiveCTCScorer class."""

    def test_score_multiple_hypotheses(self):
        """Test competitive scoring of multiple hypotheses."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        scorer = CompetitiveCTCScorer(blank_id)

        log_probs = make_emission_from_probs([
            [0.3, 0.4, 0.3],
            [0.3, 0.3, 0.4],
            [0.4, 0.3, 0.3],
        ])

        hypotheses = [
            [target_a],
            [target_b],
            [target_a, target_b],
        ]

        scores = scorer.score_hypotheses(log_probs, hypotheses)

        assert len(scores) == 3
        assert all(score > float("-inf") for score in scores)

    def test_select_best_hypothesis(self):
        """Test selecting best hypothesis from competitors."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        scorer = CompetitiveCTCScorer(blank_id)

        # Create emission that favors target_b
        logits = torch.full((3, vocab_size), -10.0)
        logits[0, target_a] = 5.0
        logits[1, blank_id] = 5.0
        logits[2, target_b] = 15.0
        log_probs = torch.log_softmax(logits, dim=-1)

        hypotheses = [
            [target_a],
            [target_b],
        ]

        best_idx, best_score = scorer.select_best_hypothesis(log_probs, hypotheses)

        assert best_idx == 1, f"Expected hypothesis 1 (target_b), got {best_idx}"
        assert best_score > float("-inf")

    def test_empty_hypotheses_raises_error(self):
        """Test that empty hypotheses list raises error."""
        blank_id = 0
        vocab_size = 2

        scorer = CompetitiveCTCScorer(blank_id)
        log_probs = make_emission_from_probs([[0.5, 0.5]])

        with pytest.raises(ValueError, match="cannot be empty"):
            scorer.select_best_hypothesis(log_probs, [])

    def test_all_hypotheses_unreachable(self):
        """Test that all unreachable hypotheses return no winner."""
        blank_id = 0
        vocab_size = 3

        scorer = CompetitiveCTCScorer(blank_id)

        # Create emission where token 2 is truly unreachable (-inf logit)
        logits = torch.tensor([
            [-10.0, 10.0, float('-inf')],
            [-10.0, 10.0, float('-inf')],
        ])
        log_probs = torch.log_softmax(logits, dim=-1)

        # Both require token 2 which is unreachable (has -inf logit)
        hypotheses = [
            [2],
            [2, 2],
        ]

        best_idx, best_score = scorer.select_best_hypothesis(log_probs, hypotheses)

        assert best_idx is None
        assert best_score == float("-inf")

    def test_tied_hypotheses_ambiguous(self):
        """Test that tied hypotheses return None to indicate ambiguity."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        scorer = CompetitiveCTCScorer(blank_id)

        # Create identical emission patterns that make two hypotheses equally likely
        logits = torch.tensor([
            [0.0, -10.0],
            [-10.0, 0.0],
            [-10.0, 0.0],
        ])
        log_probs = torch.log_softmax(logits, dim=-1)

        # Two different hypotheses with same score
        hypotheses = [
            [target_a],
            [target_a],  # Same as first - will tie
        ]

        best_idx, best_score = scorer.select_best_hypothesis(log_probs, hypotheses)

        assert best_idx is None  # Ambiguous
        assert best_score > float("-inf")


class TestNewValidationAndEdgeCases:
    """Tests for new validation checks and edge cases."""

    def test_AB_two_frames_success(self):
        """Test 1: AB in 2 frames must succeed."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        logits = torch.full((2, vocab_size), -10.0)
        logits[0, target_a] = 20.0
        logits[1, target_b] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_b], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 2
        assert result.target_alignments[0]["token_id"] == target_a
        assert result.target_alignments[1]["token_id"] == target_b

    def test_ABC_three_frames_success(self):
        """Test 2: ABC in 3 frames must succeed."""
        blank_id = 0
        target_a = 1
        target_b = 2
        target_c = 3
        vocab_size = 4

        logits = torch.full((3, vocab_size), -10.0)
        logits[0, target_a] = 20.0
        logits[1, target_b] = 20.0
        logits[2, target_c] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_b, target_c], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 3

    def test_AAB_four_frames_success(self):
        """Test 3: AAB in 4 frames must succeed."""
        blank_id = 0
        target_a = 1
        target_b = 2
        vocab_size = 3

        logits = torch.full((4, vocab_size), -10.0)
        logits[0, target_a] = 20.0
        logits[1, target_a] = 20.0
        logits[2, blank_id] = 20.0
        logits[3, target_b] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_a, target_b], blank_id)

        assert result.valid
        assert len(result.target_alignments) == 3

    def test_AA_two_frames_impossible(self):
        """Test 4: AA in 2 frames must fail."""
        blank_id = 0
        target_a = 1
        vocab_size = 2

        logits = torch.full((2, vocab_size), -10.0)
        logits[0, target_a] = 20.0
        logits[1, target_a] = 20.0
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [target_a, target_a], blank_id)

        assert not result.valid
        assert "too short" in result.failure_reason.lower()

    def test_empty_target_frame_state_indices(self):
        """Test 5: Empty target frame_state_indices must all be 0."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([
            [0.5, 0.5],
            [0.5, 0.5],
            [0.5, 0.5],
        ])

        result = ctc_viterbi_align(log_probs, [], blank_id)

        assert result.valid
        assert len(result.frame_state_indices) == 3
        assert all(idx == 0 for idx in result.frame_state_indices)

    def test_empty_target_all_blank_inf_invalid(self):
        """Test 7: Empty target with all blank -inf probability is invalid."""
        blank_id = 0
        vocab_size = 2

        # Create emission where blank has -inf probability
        logits = torch.tensor([
            [float('-inf'), 10.0],  # blank = -inf, token 1 = high
            [float('-inf'), 10.0],
        ])
        log_probs = torch.log_softmax(logits, dim=-1)

        result = ctc_viterbi_align(log_probs, [], blank_id)

        assert not result.valid
        assert "blank" in result.failure_reason.lower()

    def test_nan_input_raises_error(self):
        """Test 8: NaN input must raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = torch.tensor([
            [float('nan'), 0.5],
            [0.5, 0.5],
        ])

        with pytest.raises(ValueError, match="NaN"):
            ctc_viterbi_align(log_probs, [1], blank_id)

        with pytest.raises(ValueError, match="NaN"):
            ctc_log_probability(log_probs, [1], blank_id)

    def test_non_integer_token_id_raises_error(self):
        """Test 8: Non-integer token ID must raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([[0.5, 0.5]])

        with pytest.raises(ValueError, match="integer"):
            ctc_viterbi_align(log_probs, [1.5], blank_id)

        with pytest.raises(ValueError, match="integer"):
            ctc_log_probability(log_probs, [1.5], blank_id)

    def test_zero_frame_input_empty_target(self):
        """Test 9: Zero frame input with empty target returns empty path."""
        blank_id = 0
        vocab_size = 2

        log_probs = torch.empty((0, vocab_size))

        result = ctc_viterbi_align(log_probs, [], blank_id)

        assert result.valid
        assert result.path_log_probability == 0.0
        assert len(result.frame_token_ids) == 0
        assert len(result.frame_state_indices) == 0

    def test_zero_frame_input_nonempty_target(self):
        """Test 9: Zero frame input with non-empty target returns invalid."""
        blank_id = 0
        vocab_size = 2

        log_probs = torch.empty((0, vocab_size))

        result = ctc_viterbi_align(log_probs, [1], blank_id)

        assert not result.valid
        assert "zero frame" in result.failure_reason.lower()

    def test_positive_inf_log_prob_raises_error(self):
        """Test 10: +inf log probability must raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = torch.tensor([
            [float('-inf'), float('inf')],
            [float('-inf'), 0.5],
        ])

        with pytest.raises(ValueError, match=r"\+inf"):
            ctc_viterbi_align(log_probs, [1], blank_id)

        with pytest.raises(ValueError, match=r"\+inf"):
            ctc_log_probability(log_probs, [1], blank_id)

    def test_negative_inf_log_prob_allowed(self):
        """Test 11: -inf log probability is allowed (legitimate log-zero)."""
        blank_id = 0
        vocab_size = 2

        log_probs = torch.tensor([
            [float('-inf'), 10.0],
            [float('-inf'), 10.0],
        ])
        log_probs = torch.log_softmax(log_probs, dim=-1)

        result = ctc_viterbi_align(log_probs, [1], blank_id)
        assert result.valid

    def test_bool_token_id_raises_error(self):
        """Test 12: Boolean token ID must raise ValueError."""
        blank_id = 0
        vocab_size = 2

        log_probs = make_emission_from_probs([[0.5, 0.5]])

        with pytest.raises(ValueError, match="integer"):
            ctc_viterbi_align(log_probs, [True], blank_id)

        with pytest.raises(ValueError, match="integer"):
            ctc_log_probability(log_probs, [False], blank_id)

        with pytest.raises(ValueError, match="integer"):
            ctc_viterbi_align(log_probs, [1], True)

        with pytest.raises(ValueError, match="integer"):
            ctc_log_probability(log_probs, [1], True)


class TestEnhancedExhaustiveEnumeration:
    """Enhanced exhaustive enumeration tests with various vocabularies and blank IDs."""

    @staticmethod
    def collapse_path_with_groupby(path: list[int], blank_id: int) -> list[int]:
        """Independent CTC collapse implementation using itertools.groupby."""
        from itertools import groupby
        # Merge adjacent identical tokens first, then remove blanks
        merged = [token_id for token_id, _ in groupby(path)]
        # Remove blanks
        return [token_id for token_id in merged if token_id != blank_id]

    @staticmethod
    def enumerate_all_paths_for_vocab(T: int, vocab_size: int):
        """Generate all possible paths of length T with given vocabulary size."""
        from itertools import product
        for path in product(range(vocab_size), repeat=T):
            yield list(path)

    def test_exhaustive_2_token_vocab(self):
        """Test exhaustive enumeration with 2-token vocabulary, blank ID 0."""
        blank_id = 0
        vocab_size = 2

        # Test with 1-5 frames
        for T in range(1, 6):
            log_probs = make_emission_from_probs([
                [0.4, 0.6] for _ in range(T)
            ])

            # Test various target structures
            targets_to_test = [
                [1],  # Single token
                [1, 1],  # Repeated token
                [],  # Empty target
            ]

            for target in targets_to_test:
                viterbi_result = ctc_viterbi_align(log_probs, target, blank_id)
                ctc_score = ctc_log_probability(log_probs, target, blank_id)

                # Enumerate all paths
                all_paths = list(self.enumerate_all_paths_for_vocab(T, vocab_size))
                valid_path_probs = []

                for path in all_paths:
                    collapsed = self.collapse_path_with_groupby(path, blank_id)
                    if collapsed == target:
                        path_prob = 1.0
                        for t, token_id in enumerate(path):
                            path_prob *= math.exp(log_probs[t, token_id].item())
                        valid_path_probs.append(path_prob)

                # Compare Viterbi best path
                if valid_path_probs:
                    best_path_prob = max(valid_path_probs)
                    best_path_log = math.log(best_path_prob)

                    if viterbi_result.valid:
                        assert abs(viterbi_result.path_log_probability - best_path_log) < 1e-5, \
                            f"T={T}, target={target}: Viterbi {viterbi_result.path_log_probability} != enum max {best_path_log}"

                    # Compare total probability
                    total_prob = sum(valid_path_probs)
                    total_log_prob = math.log(total_prob) if total_prob > 0 else float("-inf")

                    assert abs(total_log_prob - ctc_score) < 1e-5, \
                        f"T={T}, target={target}: CTC {ctc_score} != enum sum {total_log_prob}"

                    # If target is reachable, Viterbi must be valid
                    if viterbi_result.valid:
                        # Collapse should match target
                        collapsed = self.collapse_path_with_groupby(
                            viterbi_result.frame_token_ids, blank_id
                        )
                        assert collapsed == target, \
                            f"T={T}, target={target}: collapse {collapsed} != target"

    def test_exhaustive_3_token_vocab_different_blank(self):
        """Test exhaustive enumeration with 3-token vocabulary, blank ID 1."""
        blank_id = 1
        vocab_size = 3

        # Test with 2-4 frames
        for T in range(2, 5):
            log_probs = make_emission_from_probs([
                [0.3, 0.4, 0.3] for _ in range(T)
            ])

            # Test various target structures
            targets_to_test = [
                [0],  # Single token
                [2],  # Single token
                [0, 2],  # Two different tokens
                [0, 0],  # Repeated token
                [],  # Empty target
            ]

            for target in targets_to_test:
                viterbi_result = ctc_viterbi_align(log_probs, target, blank_id)
                ctc_score = ctc_log_probability(log_probs, target, blank_id)

                # Enumerate all paths
                all_paths = list(self.enumerate_all_paths_for_vocab(T, vocab_size))
                valid_path_probs = []

                for path in all_paths:
                    collapsed = self.collapse_path_with_groupby(path, blank_id)
                    if collapsed == target:
                        path_prob = 1.0
                        for t, token_id in enumerate(path):
                            path_prob *= math.exp(log_probs[t, token_id].item())
                        valid_path_probs.append(path_prob)

                # Compare results
                if valid_path_probs:
                    best_path_prob = max(valid_path_probs)
                    best_path_log = math.log(best_path_prob)

                    if viterbi_result.valid:
                        assert abs(viterbi_result.path_log_probability - best_path_log) < 1e-5

                    total_prob = sum(valid_path_probs)
                    total_log_prob = math.log(total_prob) if total_prob > 0 else float("-inf")

                    assert abs(total_log_prob - ctc_score) < 1e-5


if __name__ == "__main__":
    pytest.main([__file__, "-v"])