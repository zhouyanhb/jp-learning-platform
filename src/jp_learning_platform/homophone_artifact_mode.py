"""How to read ``accepted`` in a saved homophone-resolution artifact.

``accepted`` means the acceptance policy selected a candidate. Whether the
replacement was written into the transcript depends on the application mode of
the run, so tools that reason about the transcript must use these helpers
instead of reading ``accepted`` alone.

Modes:
- ``automatic``: recorded by the stage; accepted replacements were applied.
- ``review_only``: recorded by the stage; nothing was applied.
- ``legacy_unrecorded``: no ``application_mode`` in the artifact. Versions
  before the mode existed always applied accepted replacements, so this is a
  historical inference, not a verified fact: a modified working tree or a
  hand-edited artifact cannot be excluded.

A recorded mode this module does not know is an error, never a guess.
"""
from __future__ import annotations

AUTOMATIC = "automatic"
REVIEW_ONLY = "review_only"
LEGACY_UNRECORDED = "legacy_unrecorded"
KNOWN_RECORDED_MODES = (AUTOMATIC, REVIEW_ONLY)


class UnknownApplicationModeError(ValueError):
    """The artifact records an application mode this tool cannot interpret."""


class InconsistentApplicationError(ValueError):
    """Recorded decision-level and artifact-level application state disagree."""


def artifact_mode(artifact: dict) -> tuple[str, str]:
    """Return ``(mode, basis)``; basis is ``recorded`` or ``inferred_legacy``."""
    data = artifact.get("data") or {}
    if "application_mode" not in data:
        return LEGACY_UNRECORDED, "inferred_legacy"
    recorded = data["application_mode"]
    if recorded not in KNOWN_RECORDED_MODES:
        raise UnknownApplicationModeError(
            f"unknown homophone application_mode {recorded!r}; refusing to guess"
        )
    return recorded, "recorded"


def decision_applied(decision: dict, mode: str) -> tuple[bool, str]:
    """Return ``(applied, basis)`` for one decision.

    basis: ``recorded`` (per-decision ``applied`` field), ``recorded_mode``
    (review-only artifact: nothing applied), or ``inferred`` (legacy artifact
    without the per-decision field). Explicit automatic mode without that
    field is unsupported because its application state is unknown.
    """
    if mode not in (*KNOWN_RECORDED_MODES, LEGACY_UNRECORDED):
        raise UnknownApplicationModeError(f'unknown homophone mode {mode!r}')
    if "applied" in decision:
        applied = decision["applied"]
        if type(applied) is not bool:
            raise InconsistentApplicationError("applied must be a boolean")
        if applied and mode == REVIEW_ONLY:
            raise InconsistentApplicationError(
                "a decision is marked applied in a review_only artifact"
            )
        if applied and not decision.get("accepted"):
            raise InconsistentApplicationError("an applied decision is not accepted")
        if applied and (decision.get('original_text') == decision.get('selected_text')
                        or decision.get('target_start') is None or decision.get('target_end') is None):
            raise InconsistentApplicationError('applied decision has no identifiable text edit')
        return applied, "recorded"
    if mode == REVIEW_ONLY:
        return False, "recorded_mode"
    if mode == AUTOMATIC:
        raise InconsistentApplicationError('automatic artifact missing applied; application state is unknown')
    changed = (
        decision.get("accepted")
        and decision.get("selected_text") != decision.get("original_text")
        and decision.get("target_start") is not None
        and decision.get("target_end") is not None
    )
    return bool(changed), "inferred"


def require_applied_artifact(artifact: dict) -> None:
    """Stop older consumers before they interpret proposals as transcript edits."""
    mode, _ = artifact_mode(artifact)
    for decision in (artifact.get('data') or {}).get('decisions', []):
        applied, _ = decision_applied(decision, mode)
        if mode == AUTOMATIC and decision.get('accepted') and not applied:
            raise InconsistentApplicationError('Consumer does not support accepted-but-unapplied decisions')
    if mode == REVIEW_ONLY:
        raise ValueError('This tool does not support review_only artifacts; candidates are not applied edits')


def artifact_application_view(artifact: dict) -> tuple[list[dict], dict]:
    """Resolve every recorded decision without mutating the saved artifact.

    Selection (accepted) remains separate from actual text application. Legacy
    inference is explicitly retained in the report rather than promoted to fact.
    """
    from collections import Counter

    mode, basis = artifact_mode(artifact)
    decisions = []
    bases = Counter()
    for decision in (artifact.get("data") or {}).get("decisions", []):
        applied, application_basis = decision_applied(decision, mode)
        bases[application_basis] += 1
        decisions.append({**decision, "applied": applied})
    return decisions, {
        "application_mode": mode,
        "application_mode_basis": basis,
        "decision_application_basis": dict(bases),
        "accepted_meaning": "policy selected; not evidence of correctness or application",
    }
