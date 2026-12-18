"""Read-only post-ranking review policy (Round 29K).

No candidate generation, reranking, thresholds, fallback or automatic repair.
A review recommendation is a request for listening, not a safety decision.
"""
from collections import Counter
from collections.abc import Mapping
import math
from numbers import Real
from typing import Any

POLICY_VERSION = "round29k-adjacent-region-veto-v1"
REVIEW_ONLY = "REVIEW_ONLY"
VETO_KEEP_ORIGINAL = "VETO_KEEP_ORIGINAL"
NOT_ELIGIBLE = "NOT_ELIGIBLE"
BLOCKED = "BLOCKED"


def _result(status: str, reason: str, selected: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "version": POLICY_VERSION,
        "status": status,
        "reason": reason,
        "review_candidate": selected["candidate_id"] if status == REVIEW_ONLY and selected else None,
        "selected_candidate_evidence": selected,
        "automatic_action": "ABSTAIN",
    }


def _range(value: Mapping[str, Any]) -> tuple[int, int] | None:
    start, end = value.get("start_sample"), value.get("end_sample_exclusive")
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        return None
    return start, end


def _sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _real_ctc(candidate: Mapping[str, Any]) -> bool:
    scores = candidate.get("ctc_candidate_scores")
    if candidate.get("ctc_status") != "OK" or not isinstance(scores, Mapping):
        return False
    for key in ("logp_blank", "logp_target", "logp_double_target"):
        value = scores.get(key)
        if isinstance(value, bool) or not isinstance(value, Real):
            return False
        try:
            if not math.isfinite(value):
                return False
        except (OverflowError, ValueError):
            return False
    return True


def evaluate_review_policy(record: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect exactly the ranked candidate; never inspect labels or substitute a candidate."""
    if record.get("automatic_action") != "ABSTAIN":
        return _result(BLOCKED, "UNEXPECTED_AUTOMATIC_ACTION")
    if record.get("status") != "ANALYZED":
        return _result(NOT_ELIGIBLE, "SUBTITLE_NOT_ANALYZED")
    identity = record.get("identity")
    if not isinstance(identity, Mapping) or type(identity.get("index")) is not int or identity["index"] < 1:
        return _result(BLOCKED, "INVALID_SUBTITLE_IDENTITY")
    rank = record.get("ranking")
    if not isinstance(rank, Mapping):
        return _result(BLOCKED, "MISSING_RANKING")
    if rank.get("action") != "ABSTAIN":
        return _result(BLOCKED, "UNEXPECTED_RANKING_ACTION")
    if rank.get("ranking_status") != "REVIEW_ONLY":
        return _result(NOT_ELIGIBLE, "NO_RAW_REVIEW_CANDIDATE")

    candidate_id = rank.get("review_candidate")
    ranked = rank.get("candidates")
    if not isinstance(candidate_id, str) or not candidate_id or not isinstance(ranked, list):
        return _result(BLOCKED, "INVALID_RANKED_CANDIDATE")
    matches = [c for c in ranked if isinstance(c, Mapping) and c.get("candidate_id") == candidate_id]
    if len(matches) != 1:
        return _result(BLOCKED, "AMBIGUOUS_RANKED_CANDIDATE")
    candidate = matches[0]
    if candidate.get("relation") != "TARGET_MATCH":
        return _result(NOT_ELIGIBLE, "NOT_TARGET_MATCH")
    if not _real_ctc(candidate):
        return _result(BLOCKED, "MISSING_VALID_CTC_SCORES")

    sample_range = _range(candidate)
    if sample_range is None or not _sha256(candidate.get("pcm_sha256")):
        return _result(BLOCKED, "INVALID_CANDIDATE_IDENTITY")
    generated = record.get("candidates")
    if not isinstance(generated, list):
        return _result(BLOCKED, "MISSING_GENERATED_CANDIDATES")
    spans = [g for g in generated if isinstance(g, Mapping) and _range(g) == sample_range]
    if len(spans) != 1:
        return _result(BLOCKED, "AMBIGUOUS_GENERATED_SPAN")
    adjacent = spans[0].get("adjacent_region_risk")
    if type(adjacent) is not bool:
        return _result(BLOCKED, "MISSING_BOOLEAN_ADJACENT_REGION_EVIDENCE")

    selected = {
        "candidate_id": candidate_id,
        "start_sample": sample_range[0],
        "end_sample_exclusive": sample_range[1],
        "pcm_sha256": candidate["pcm_sha256"],
        "wav_sha256": candidate.get("wav_sha256") if _sha256(candidate.get("wav_sha256")) else None,
        "adjacent_region_risk": adjacent,
    }
    if adjacent:
        return _result(VETO_KEEP_ORIGINAL, "SELECTED_CANDIDATE_ADJACENT_REGION_RISK", selected)
    return _result(REVIEW_ONLY, "NO_ADJACENT_REGION_RISK_ON_SELECTED_CANDIDATE", selected)


def review_policy_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Attach additive policy fields; never alter the raw ranking or timing fields."""
    counts = Counter()
    queue = []
    for record in records:
        try:
            decision = evaluate_review_policy(record)
        except Exception:
            # A policy diagnostic must not prevent the already-written output
            # or raw Shadow report from being available.
            decision = _result(BLOCKED, "REVIEW_POLICY_ERROR")
        record["review_policy"] = decision
        counts[decision["status"]] += 1
        if decision["status"] == REVIEW_ONLY:
            queue.append({
                "subtitle_index": record.get("identity", {}).get("index"),
                **decision["selected_candidate_evidence"],
            })
    return {
        "version": POLICY_VERSION,
        "status_counts": dict(counts),
        "review_queue": queue,
        "automatic_action": "ABSTAIN",
        "note": "Human listening required. A retained review candidate is not automatically safe.",
    }
