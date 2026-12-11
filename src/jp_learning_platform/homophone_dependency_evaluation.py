"""Evaluate homophone decisions against labelled replace/keep cases.

Run it on the ``04_homophone_resolution.json`` stage artifact of a pipeline run
to compare modes (for example a normal run and one with
``--homophone-dependency-mode enforce``) without reading decisions by hand:

    python -m jp_learning_platform.homophone_dependency_evaluation \
        run/02_align.json run/04_homophone_resolution.json \
        data/homophone_dependency_evaluation/n2_2024_12_inflected_cases.json
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
import json
from pathlib import Path
import sys
from jp_learning_platform.infrastructure.dependency_homophone_verifier import item_dependency_state


@dataclass(frozen=True, slots=True)
class CaseResult:
    case_id: str
    expected: str
    passed: bool
    status: str
    stage: str = ""
    accepted: bool | None = None
    selected_text: str | None = None
    reason: str | None = None
    review_required: bool | None = None
    # Whether the dependency verifier ran for this target, and what it said.
    # Independent of ``accepted``: a replacement can be accepted without any
    # dependency check (mode ``off``), and in ``audit`` mode the check runs but
    # cannot change the outcome.
    dependency_checked: bool | None = None
    dependency_reason: str | None = None
    # Reason the generation audit recorded for this target, if any.
    audit_reason: str | None = None
    shadow_status: str | None = None
    shadow_candidate: str | None = None
    shadow_reason: str | None = None
    shadow_reference_agreement: bool | None = None
    known_gap: str | None = None
    applied: bool | None = None
    policy_passed: bool | None = None
    application_mode: str = ""
    application_mode_basis: str = ""


# Where the official path stopped for this target. These describe what the
# recorded decision/audit says, not the full candidate pipeline: an audit row may
# list preliminary candidates that never became scored, acceptable ones.
STAGE_REPLACED = "replaced"
STAGE_KEPT = "kept_unchanged"
STAGE_NO_SCORED_CANDIDATE = "no_scored_candidate"
STAGE_SCORE_REJECTED = "score_rejected"
STAGE_DEPENDENCY_REJECTED = "dependency_rejected"
STAGE_OTHER_REJECTION = "other_rejection"
STAGE_NO_RECORD = "no_record"

_SCORE_REASONS = frozenset(
    {
        "candidate_score_too_low",
        "candidate_not_better_than_original",
        "candidate_score_ratio_too_low",
        "ambiguous_context_candidates",
    }
)
_NO_CANDIDATE_REASONS = frozenset(
    {
        "no_same_reading_candidate",
        "no_same_reading_lexical_candidate",
        "inflected_candidate_not_generated",
        "different_reading_candidate_filtered",
    }
)


def evaluate_cases(
    artifact: Mapping[str, object],
    cases: Sequence[Mapping[str, object]],
    input_artifact: Mapping[str, object] | None = None,
    shadow_report: Mapping[str, object] | None = None,
) -> tuple[CaseResult, ...]:
    """Judge each labelled case against a homophone stage artifact.

    Placement is never guessed. A case is located by ``sentence_contains``; when
    that text occurs in more than one sentence (or more than once in one
    sentence) the case must say which one with ``segment_position`` (and
    optionally ``sentence_index``), otherwise it fails as ``ambiguous_location``.

    When input_artifact is provided, locate in the input and verify the output
    against actually applied decisions. The CLI always requires both artifacts.
    Without input_artifact, legacy callers use output-only best-effort matching.
    The artifact's sentences are the stage *output*, so after a replacement the
    original fragment is gone: a ``replace`` case is also searched for with the
    corrected text. Decisions refer to the pre-correction sentence, so the
    located offset is mapped back by the length change of the applied
    decisions before it, then matched to ``target_start`` exactly. A decision
    for the same surface at another position is never attributed to the case.
    Several decisions at one position fail as ``ambiguous``.

    A ``keep`` case passes when the surface was not replaced (including when no
    decision exists). A ``replace`` case passes only when a decision actually applied
    exactly ``expected_text``; policy_passed separately reports the selection. A case that cannot be located fails with
    ``sentence_not_found``, so missing coverage is never silent.
    """
    from jp_learning_platform.homophone_artifact_mode import artifact_application_view
    resolved_decisions, application = artifact_application_view(artifact)
    document = artifact["context"]["document"]  # type: ignore[index]
    data = artifact["data"]  # type: ignore[index]
    decisions = resolved_decisions  # type: ignore[index]
    audits = list(data.get("candidate_generation_audits", ()))  # type: ignore[union-attr]
    results: list[CaseResult] = []
    source_document = input_artifact["context"]["document"] if input_artifact is not None else document
    for case in cases:
        case_id = str(case["id"])
        expected = str(case["expected"])
        surface = str(case["surface"])
        locations = _locate(source_document["segments"], case, surface, original_only=input_artifact is not None)
        if not locations:
            results.append(CaseResult(case_id, expected, False, "sentence_not_found"))
            continue
        if len(locations) > 1:
            results.append(CaseResult(case_id, expected, False, "ambiguous_location"))
            continue
        position, sentence_index, offset = locations[0]
        in_sentence = [
            item
            for item in decisions
            if item["segment_position"] == position and item["sentence_index"] == sentence_index
        ]
        source_offset = offset if input_artifact is not None else _source_offset(in_sentence, offset)
        matching = [
            item
            for item in in_sentence
            if item["original_text"] == surface and item["target_start"] == source_offset
        ]
        audit_reason = _audit_reason(audits, position, sentence_index, surface, source_offset)
        if len(matching) > 1:
            results.append(CaseResult(case_id, expected, False, "ambiguous", audit_reason=audit_reason))
            continue
        if input_artifact is not None:
            source_segment = next((x for x in source_document["segments"] if x["position"] == position), None)
            output_segment = next((x for x in document["segments"] if x["position"] == position), None)
            if source_segment is None or output_segment is None or sentence_index >= len(output_segment["sentences"]):
                results.append(CaseResult(case_id, expected, False, "output_sentence_missing"))
                continue
            original = source_segment["sentences"][sentence_index]["text"]
            output = output_segment["sentences"][sentence_index]["text"]
            applied_items = sorted((x for x in in_sentence if x["applied"]), key=lambda x: x["target_start"], reverse=True)
            rebuilt = original
            for item in applied_items:
                start, end = item["target_start"], item["target_end"]
                if original[start:end] != item["original_text"]:
                    rebuilt = None
                    break
                rebuilt = rebuilt[:start] + item["selected_text"] + rebuilt[end:]
            if rebuilt != output:
                results.append(CaseResult(case_id, expected, False, "output_decision_mismatch"))
                continue
        if not matching:
            stage = STAGE_NO_SCORED_CANDIDATE if audit_reason in _NO_CANDIDATE_REASONS else STAGE_NO_RECORD
            results.append(
                CaseResult(
                    case_id, expected, expected == "keep", "no_decision", stage,
                    audit_reason=audit_reason,
                )
            )
            continue
        decision = matching[0]
        accepted = bool(decision["accepted"])
        selected = str(decision["selected_text"])
        applied = decision["applied"]
        if expected == "keep":
            policy_passed = not accepted or selected == surface
            passed = not applied or selected == surface
        else:
            policy_passed = accepted and selected == str(case["expected_text"])
            passed = applied and selected == str(case["expected_text"])
        dependency_reason = decision.get("dependency_reason")
        results.append(
            CaseResult(
                case_id,
                expected,
                passed,
                "decided",
                _stage_of(decision, surface),
                accepted,
                selected,
                str(decision.get("reason")),
                decision.get("review_required"),
                dependency_reason is not None,
                None if dependency_reason is None else str(dependency_reason),
                audit_reason,
                applied=applied,
                policy_passed=policy_passed,
            )
        )
    results = [replace(result, application_mode=application["application_mode"],
                       application_mode_basis=application["application_mode_basis"],
                       policy_passed=(result.expected == "keep" if result.status == "no_decision" else result.policy_passed))
               for result in results]
    if shadow_report is not None:
        results = list(_attach_shadow_results(results, cases, source_document, shadow_report))
    return tuple(results)


def _attach_shadow_results(results, cases, source_document, shadow_report):
    """Report coverage separately from formal reference-consistency results."""
    if shadow_report.get('status') in {'selection_error', 'execution_error'}:
        return tuple(replace(result, shadow_status='audit_error',
                             shadow_reason=shadow_report['status'],
                             known_gap=str(case['known_gap']) if case.get('known_gap') else None)
                     for result, case in zip(results, cases, strict=True))
    rows = shadow_report.get('targets')
    if rows is None:
        rows = [item.get('audit', item.get('target')) for item in shadow_report.get('cases', ())
                if 'audit' in item or 'target' in item]
    attached = []
    for result, case in zip(results, cases, strict=True):
        if case.get('known_gap'):
            result = replace(result, known_gap=str(case['known_gap']))
        surface = str(case['surface'])
        locations = _locate(source_document['segments'], case, surface, original_only=True)
        candidate = case.get('shadow_candidate')
        if candidate is None and case.get('expected') == 'replace':
            candidate = case.get('expected_text')
        if len(locations) != 1 or not candidate:
            state = 'no_shadow_record' if len(locations) != 1 else 'candidate_unspecified'
            if len(locations) == 1 and case.get('expected') == 'keep' and result.passed:
                state = 'passed_unexercised'
            attached.append(replace(result, shadow_status=state))
            continue
        position, sentence, offset = locations[0]
        targets = [row for row in rows if row.get('segment_position') == position
                   and row.get('sentence_index') == sentence and row.get('start') == offset
                   and row.get('surface') == surface]
        if len(targets) != 1:
            state = 'ambiguous_shadow_record' if len(targets) > 1 else 'no_shadow_record'
            if not targets and case.get('expected') == 'keep' and result.passed:
                state = 'passed_unexercised'
            attached.append(replace(result, shadow_status=state, shadow_candidate=str(candidate)))
            continue
        entries = [item for item in targets[0].get('candidates', ()) if item.get('text') == candidate]
        if len(entries) > 1:
            attached.append(replace(result, shadow_status='ambiguous_shadow_candidate', shadow_candidate=str(candidate)))
            continue
        if not entries:
            state = 'known_gap' if case.get('known_gap') else 'expected_not_scored'
            if case.get('expected') == 'keep' and result.passed:
                state = 'passed_unexercised'
            attached.append(replace(result, shadow_status=state, shadow_candidate=str(candidate)))
            continue
        item = entries[0]
        reason = item.get('dependency_reason')
        status = item_dependency_state(item)
        if status == 'not_checked':
            status = 'passed_unexercised' if case.get('expected') == 'keep' and result.passed else 'expected_not_scored'
        agreement = None
        if status == 'supported':
            agreement = case.get('expected') == 'replace'
        attached.append(replace(result, shadow_status=status, shadow_candidate=str(candidate),
                                shadow_reason=reason, shadow_reference_agreement=agreement))
    return tuple(attached)


def _locate(
    segments: Sequence[Mapping[str, object]],
    case: Mapping[str, object],
    surface: str,
    original_only: bool = False,
) -> list[tuple[int, int, int]]:
    """Every (segment position, sentence index, output offset) the case matches."""
    fragment = str(case["sentence_contains"])
    forms = [(fragment, surface)]
    if not original_only and case.get("expected") == "replace" and "expected_text" in case:
        corrected = str(case["expected_text"])
        forms.append((fragment.replace(surface, corrected, 1), corrected))
    wanted_position = case.get("segment_position")
    wanted_index = case.get("sentence_index")
    found: list[tuple[int, int, int]] = []
    for segment in segments:
        position = int(segment["position"])  # type: ignore[arg-type]
        if wanted_position is not None and position != wanted_position:
            continue
        for index, sentence in enumerate(segment["sentences"]):  # type: ignore[union-attr]
            if wanted_index is not None and index != wanted_index:
                continue
            text = str(sentence["text"])
            offsets: set[int] = set()
            for form, inner in forms:
                within = form.find(inner)
                start = text.find(form)
                while start >= 0 and within >= 0:
                    offsets.add(start + within)
                    start = text.find(form, start + 1)
            for offset in sorted(offsets):
                found.append((position, index, offset))
    return found


def _source_offset(decisions: Sequence[Mapping[str, object]], offset: int) -> int:
    """Map an output-text offset back to the pre-correction sentence."""
    shift = 0
    for item in sorted(decisions, key=lambda d: d["target_start"]):  # type: ignore[arg-type, return-value]
        if int(item["target_start"]) + shift >= offset:  # type: ignore[arg-type]
            break
        if item.get("applied", item["accepted"]):
            shift += len(str(item["selected_text"])) - len(str(item["original_text"]))
    return offset - shift


def _audit_reason(
    audits: Sequence[Mapping[str, object]],
    position: int,
    sentence_index: int,
    surface: str,
    source_offset: int,
) -> str | None:
    for audit in audits:
        if (
            audit["segment_position"] == position
            and audit["sentence_index"] == sentence_index
            and audit["surface"] == surface
            and audit["target_start"] == source_offset
        ):
            return str(audit["reason"])
    return None


def _stage_of(decision: Mapping[str, object], surface: str) -> str:
    if decision["accepted"]:
        if decision["selected_text"] == surface:
            return STAGE_KEPT
        return STAGE_REPLACED if decision.get("applied", True) else "selected_not_applied"
    reason = str(decision.get("reason"))
    if decision.get("dependency_reason") is not None:
        return STAGE_DEPENDENCY_REJECTED
    if reason in _SCORE_REASONS:
        return STAGE_SCORE_REJECTED
    if reason in _NO_CANDIDATE_REASONS:
        return STAGE_NO_SCORED_CANDIDATE
    return STAGE_OTHER_REJECTION


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == 'review-table':
        from jp_learning_platform.homophone_review_evaluation import main as review_main
        return review_main(arguments[1:])
    if len(arguments) not in (3, 5) or (len(arguments) == 5 and arguments[3] != '--shadow-report'):
        sys.stderr.write("usage: homophone_dependency_evaluation INPUT_ARTIFACT OUTPUT_ARTIFACT CASES [--shadow-report REPORT]\n")
        return 2
    source = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    artifact = json.loads(Path(arguments[1]).read_text(encoding="utf-8"))
    cases = json.loads(Path(arguments[2]).read_text(encoding="utf-8"))["cases"]
    shadow = json.loads(Path(arguments[4]).read_text(encoding='utf-8')) if len(arguments) == 5 else artifact['data'].get('independent_shadow_audit')
    if len(arguments) == 5:
        import hashlib
        provenance = shadow.get('provenance', {})
        input_hash = provenance.get('input_sha256', shadow.get('source_artifact_sha256'))
        output_hash = provenance.get('homophone_sha256', shadow.get('homophone_artifact_sha256'))
        if input_hash != hashlib.sha256(Path(arguments[0]).read_bytes()).hexdigest() or output_hash != hashlib.sha256(Path(arguments[1]).read_bytes()).hexdigest():
            sys.stderr.write('Shadow report provenance does not match the supplied stage artifacts.\n')
            return 2
    results = evaluate_cases(artifact, cases, source, shadow)
    for result in results:
        sys.stdout.write(
            f"FORMAL_{'PASS' if result.passed else 'FAIL'} {result.case_id} "
            f"expected={result.expected} status={result.status} stage={result.stage} "
            f"mode={result.application_mode} applied={result.applied} policy_passed={result.policy_passed} "
            f"accepted={result.accepted} selected={result.selected_text} "
            f"reason={result.reason} review={result.review_required} "
            f"dependency_checked={result.dependency_checked} "
            f"dependency_reason={result.dependency_reason} audit={result.audit_reason} "
            f"shadow_status={result.shadow_status} shadow_candidate={result.shadow_candidate} "
            f"shadow_reason={result.shadow_reason} shadow_reference_agreement={result.shadow_reference_agreement} "
            f"known_gap={result.known_gap}\n"
        )
    compared_policy = [r for r in results if r.policy_passed is not None]
    sys.stdout.write(f"Policy selection label agreement: {sum(r.policy_passed for r in compared_policy)}/{len(compared_policy)} compared; not applied text or independently verified correctness\n")
    failed = sum(1 for result in results if not result.passed)
    sys.stdout.write("PASS/FAIL evaluates actual application against supplied labels; policy_passed evaluates selection, not correctness.\n")
    sys.stdout.write(f"Formal reference agreement: {len(results) - failed}/{len(results)} passed\n")
    if shadow is not None:
        from collections import Counter
        counts = Counter(result.shadow_status for result in results)
        sys.stdout.write('Shadow coverage (not formal pass rate): ' + ', '.join(f'{k}={v}' for k, v in sorted(counts.items(), key=lambda x: str(x[0]))) + '\n')
        compared = sum(result.shadow_reference_agreement is not None for result in results)
        agreed = sum(result.shadow_reference_agreement is True for result in results)
        sys.stdout.write(f'Shadow reference agreement: {agreed}/{compared} compared; {len(results) - compared} unexercised or unavailable\n')
        if compared != len(results) or agreed != compared:
            return 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
