"""Round 26A: Local Acoustic Realigner - Core CTC Algorithms.

Pure algorithm modules for competitive CTC scoring and Viterbi forced alignment.
No dependency on sample_id, exam year, specific Japanese words, known time ranges,
or human annotations.
"""

import math
from dataclasses import dataclass
from typing import Optional

import torch
import torch.nn.functional as F


def ctc_log_probability(
    log_probs: torch.Tensor,
    target_ids: list[int],
    blank_id: int,
) -> float:
    """Compute CTC log probability for a target sequence given emissions.

    Args:
        log_probs: [T, V] log-probability tensor (must be log-space)
        target_ids: list of target token IDs (non-blank)
        blank_id: blank token ID

    Returns:
        Log probability of the target sequence. Returns -inf if no valid path exists.

    Raises:
        ValueError: if inputs are invalid (wrong dimensions, invalid IDs, etc.)
    """
    if log_probs.dim() != 2:
        raise ValueError(f"log_probs must be 2D [T, V], got {log_probs.dim()}D")

    T, V = log_probs.shape

    if torch.isnan(log_probs).any():
        raise ValueError("log_probs contains NaN values")

    if torch.isinf(log_probs).any() and log_probs[torch.isinf(log_probs)].max() > 0:
        raise ValueError("log_probs contains +inf values")

    if blank_id < 0 or blank_id >= V:
        raise ValueError(f"blank_id {blank_id} out of range [0, {V})")

    if isinstance(blank_id, bool) or not isinstance(blank_id, int):
        raise ValueError(f"blank_id must be integer, got {type(blank_id)}")

    for token_id in target_ids:
        if isinstance(token_id, bool) or not isinstance(token_id, int):
            raise ValueError(f"token IDs must be integers, got {type(token_id)}")

    if len(target_ids) == 0:
        if T == 0:
            return 0.0
        return log_probs[:, blank_id].sum().item()

    if min(target_ids) < 0 or max(target_ids) >= V:
        raise ValueError(f"target token IDs out of range [0, {V})")

    if blank_id in target_ids:
        raise ValueError(f"blank_id {blank_id} must not appear in target_ids")

    if T == 0:
        return float("-inf")

    input_lengths = torch.tensor([T], dtype=torch.long)
    target_lengths = torch.tensor([len(target_ids)], dtype=torch.long)

    targets = torch.tensor([target_ids], dtype=torch.long)

    loss = F.ctc_loss(
        log_probs,
        targets,
        input_lengths,
        target_lengths,
        blank=blank_id,
        reduction="none",
        zero_infinity=False,
    )

    log_prob = -loss.item()

    if torch.isinf(loss) and loss.item() > 0:
        return float("-inf")

    return log_prob


@dataclass
class AlignmentResult:
    """Result of CTC Viterbi forced alignment."""
    valid: bool
    path_log_probability: float
    frame_token_ids: list[int]
    frame_state_indices: list[int]
    target_alignments: list[dict]
    failure_reason: Optional[str] = None


def ctc_viterbi_align(
    log_probs: torch.Tensor,
    target_ids: list[int],
    blank_id: int,
) -> AlignmentResult:
    """Perform CTC Viterbi forced alignment.

    Uses the extended target state sequence: blank, token1, blank, token2, blank, ...
    Allows transitions: stay, advance one state, advance two states (only when
    current token is non-blank and different from two states back).

    Args:
        log_probs: [T, V] log-probability tensor
        target_ids: list of target token IDs (non-blank)
        blank_id: blank token ID

    Returns:
        AlignmentResult with alignment details or failure information.
    """
    if log_probs.dim() != 2:
        raise ValueError(f"log_probs must be 2D [T, V], got {log_probs.dim()}D")

    T, V = log_probs.shape

    if torch.isnan(log_probs).any():
        raise ValueError("log_probs contains NaN values")

    if torch.isinf(log_probs).any() and log_probs[torch.isinf(log_probs)].max() > 0:
        raise ValueError("log_probs contains +inf values")

    if blank_id < 0 or blank_id >= V:
        raise ValueError(f"blank_id {blank_id} out of range [0, {V})")

    if isinstance(blank_id, bool) or not isinstance(blank_id, int):
        raise ValueError(f"blank_id must be integer, got {type(blank_id)}")

    for token_id in target_ids:
        if isinstance(token_id, bool) or not isinstance(token_id, int):
            raise ValueError(f"token IDs must be integers, got {type(token_id)}")

    if len(target_ids) == 0:
        if T == 0:
            return AlignmentResult(
                valid=True,
                path_log_probability=0.0,
                frame_token_ids=[],
                frame_state_indices=[],
                target_alignments=[],
            )
        empty_alignments = []
        frame_log_prob = log_probs[:, blank_id].sum().item()
        if torch.isinf(torch.tensor(frame_log_prob)) and frame_log_prob < 0:
            return AlignmentResult(
                valid=False,
                path_log_probability=float("-inf"),
                frame_token_ids=[],
                frame_state_indices=[],
                target_alignments=[],
                failure_reason="Empty target: all blank probabilities are -inf",
            )
        return AlignmentResult(
            valid=True,
            path_log_probability=frame_log_prob,
            frame_token_ids=[blank_id] * T,
            frame_state_indices=[0] * T,
            target_alignments=empty_alignments,
        )

    if min(target_ids) < 0 or max(target_ids) >= V:
        raise ValueError(f"target token IDs out of range [0, {V})")

    if blank_id in target_ids:
        raise ValueError(f"blank_id {blank_id} must not appear in target_ids")

    if T == 0:
        return AlignmentResult(
            valid=False,
            path_log_probability=float("-inf"),
            frame_token_ids=[],
            frame_state_indices=[],
            target_alignments=[],
            failure_reason="Zero frames input for non-empty target",
        )

    # Minimum frames: count of adjacent same token pairs that need blank separation
    # Each adjacent identical pair (a, a) requires one blank between them
    adjacent_same_count = sum(
        a == b for a, b in zip(target_ids, target_ids[1:])
    )
    min_frames = len(target_ids) + adjacent_same_count
    
    if T < min_frames:
        return AlignmentResult(
            valid=False,
            path_log_probability=float("-inf"),
            frame_token_ids=[],
            frame_state_indices=[],
            target_alignments=[],
            failure_reason=f"Sequence too short: {T} frames < {min_frames} minimum required",
        )

    # Build extended state sequence: blank, t1, blank, t2, blank, ...
    # State 0: blank (start)
    # State 1: token1
    # State 2: blank
    # State 3: token2
    # ...
    # State 2*L-1: blank (end)
    # State 2*L: tokenL
    L = len(target_ids)
    num_states = 2 * L + 1

    # Extended state to token mapping
    # Even states (0, 2, 4, ..., 2L) map to blank
    # Odd states (1, 3, 5, ..., 2L-1) map to target tokens
    state_to_token = [blank_id] * num_states
    for i, token_id in enumerate(target_ids):
        state_to_token[2 * i + 1] = token_id

    # Initialize DP table and backpointer
    # dp[t][s] = max log prob of being in state s at time t
    # backpointer[t][s] = previous state that led to optimal path
    NEG_INF = float("-inf")

    dp = [[NEG_INF] * num_states for _ in range(T)]
    backpointer = [[-1] * num_states for _ in range(T)]

    # Initialization: only state 0 (blank) and state 1 (first token) can be reached at t=0
    dp[0][0] = log_probs[0, blank_id].item()
    if L >= 1:
        dp[0][1] = log_probs[0, target_ids[0]].item()

    # Forward pass
    for t in range(1, T):
        for s in range(num_states):
            # Current state can emit its token
            current_token = state_to_token[s]
            max_prev_log_prob = NEG_INF
            best_prev_state = -1

            # Transition from same state (stay)
            if dp[t - 1][s] > max_prev_log_prob:
                max_prev_log_prob = dp[t - 1][s]
                best_prev_state = s

            # Transition from one state back (advance one)
            if s > 0 and dp[t - 1][s - 1] > max_prev_log_prob:
                max_prev_log_prob = dp[t - 1][s - 1]
                best_prev_state = s - 1

            # Transition from two states back (advance two)
            # Only allowed if current state is non-blank token AND
            # the token two states back is different from current token
            if s >= 2 and s % 2 == 1:
                current_state_token = state_to_token[s]
                two_back_state = s - 2
                two_back_token = state_to_token[two_back_state]
                if current_state_token != two_back_token:
                    if dp[t - 1][two_back_state] > max_prev_log_prob:
                        max_prev_log_prob = dp[t - 1][two_back_state]
                        best_prev_state = two_back_state

            if best_prev_state != -1:
                dp[t][s] = max_prev_log_prob + log_probs[t, current_token].item()
                backpointer[t][s] = best_prev_state

    # Find best final state: last target token (state 2L-1) or final blank (state 2L)
    best_final_state = -1
    best_final_log_prob = NEG_INF

    # Check state 2L-1 (last token)
    if dp[T - 1][2 * L - 1] > best_final_log_prob:
        best_final_log_prob = dp[T - 1][2 * L - 1]
        best_final_state = 2 * L - 1

    # Check state 2L (final blank)
    if dp[T - 1][2 * L] > best_final_log_prob:
        best_final_log_prob = dp[T - 1][2 * L]
        best_final_state = 2 * L

    if best_final_state == -1:
        return AlignmentResult(
            valid=False,
            path_log_probability=float("-inf"),
            frame_token_ids=[],
            frame_state_indices=[],
            target_alignments=[],
            failure_reason="No valid alignment path found",
        )

    # Backtrack to find optimal path
    frame_state_indices = [0] * T
    frame_token_ids = [0] * T

    current_state = best_final_state
    for t in range(T - 1, -1, -1):
        frame_state_indices[t] = current_state
        frame_token_ids[t] = state_to_token[current_state]
        if t > 0:
            current_state = backpointer[t][current_state]

    # Build target alignments
    target_alignments = []
    for i, token_id in enumerate(target_ids):
        # Find frames where this token appears (odd states 2i+1)
        token_states = []
        for t in range(T):
            if frame_state_indices[t] == 2 * i + 1:
                token_states.append(t)

        if not token_states:
            # Token not found in path (shouldn't happen in valid alignment)
            continue

        start_frame = token_states[0]
        end_frame_exclusive = token_states[-1] + 1
        peak_frame = max(token_states, key=lambda t: log_probs[t, token_id].item())
        peak_probability = math.exp(log_probs[peak_frame, token_id].item())

        target_alignments.append({
            "target_index": i,
            "token_id": token_id,
            "start_frame": start_frame,
            "end_frame_exclusive": end_frame_exclusive,
            "peak_frame": peak_frame,
            "peak_probability": peak_probability,
        })

    return AlignmentResult(
        valid=True,
        path_log_probability=best_final_log_prob,
        frame_token_ids=frame_token_ids,
        frame_state_indices=frame_state_indices,
        target_alignments=target_alignments,
    )


class CompetitiveCTCScorer:
    """Scores multiple text hypotheses against the same emission without human labels."""

    def __init__(self, blank_id: int):
        self.blank_id = blank_id

    def score_hypotheses(
        self,
        log_probs: torch.Tensor,
        hypotheses: list[list[int]],
    ) -> list[float]:
        """Score each hypothesis against the same emission.

        Args:
            log_probs: [T, V] log-probability tensor (shared emission)
            hypotheses: list of target token ID sequences

        Returns:
            List of log probabilities, one per hypothesis.
        """
        scores = []
        for target_ids in hypotheses:
            score = ctc_log_probability(log_probs, target_ids, self.blank_id)
            scores.append(score)
        return scores

    def select_best_hypothesis(
        self,
        log_probs: torch.Tensor,
        hypotheses: list[list[int]],
    ) -> tuple[Optional[int], float]:
        """Score all hypotheses and return the index and score of the best one.

        Args:
            log_probs: [T, V] log-probability tensor
            hypotheses: list of target token ID sequences

        Returns:
            Tuple of (best_hypothesis_index, best_score).
            If all hypotheses are unreachable (score = -inf), returns (None, -inf).
            If multiple hypotheses tie for best score, returns (None, best_score)
            to indicate ambiguous decision.

        Raises:
            ValueError: if hypotheses list is empty
        """
        if not hypotheses:
            raise ValueError("hypotheses list cannot be empty")

        scores = self.score_hypotheses(log_probs, hypotheses)
        max_score = max(scores)
        
        # If all scores are -inf, no valid winner
        if torch.isinf(torch.tensor(max_score)) and max_score < 0:
            return (None, float("-inf"))
        
        # Find all hypotheses with the max score
        best_indices = [i for i, score in enumerate(scores) if score == max_score]
        
        # If multiple hypotheses tie, return None to indicate ambiguity
        if len(best_indices) > 1:
            return (None, max_score)
        
        return (best_indices[0], max_score)