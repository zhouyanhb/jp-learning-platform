from __future__ import annotations

import json
from pathlib import Path

import pytest

from jp_learning_platform.__main__ import (
    _build_homophone_resolver,
    build_parser,
    main,
)
from jp_learning_platform.homophone_dependency_evaluation import (
    evaluate_cases,
    main as evaluation_main,
)
from jp_learning_platform.infrastructure import analysis_environment
from jp_learning_platform.infrastructure.dependency_homophone_verifier import (
    DependencyHomophoneVerifier,
)
from jp_learning_platform.infrastructure.homophone_resolver import (
    BertHomophoneResolver,
)
from jp_learning_platform.workflow.homophone_stage import HomophoneResolutionStage
from jp_learning_platform.workflow.subtitle_pipeline_runner import (
    _cumulative_stage_fingerprints,
)

CASES_PATH = (
    Path(__file__).parents[1]
    / "data/homophone_dependency_evaluation/n2_2024_12_inflected_cases.json"
)


def _args(*extra: str):
    return build_parser().parse_args(
        ["transcribe", "audio.mp3", "--enable-homophone-resolver", *extra]
    )


def test_dependency_mode_is_off_by_default() -> None:
    resolver = _build_homophone_resolver(_args())
    assert isinstance(resolver, BertHomophoneResolver)
    assert resolver.syntax_verifier is None
    assert resolver.dependency_audit_only is True


def test_audit_mode_attaches_verifier_without_enforcing() -> None:
    resolver = _build_homophone_resolver(_args("--homophone-dependency-mode", "audit"))
    assert isinstance(resolver.syntax_verifier, DependencyHomophoneVerifier)
    assert resolver.dependency_audit_only is True


def test_enforce_mode_attaches_verifier_and_enforces() -> None:
    resolver = _build_homophone_resolver(_args("--homophone-dependency-mode", "enforce"))
    assert isinstance(resolver.syntax_verifier, DependencyHomophoneVerifier)
    assert resolver.dependency_audit_only is False


def test_unknown_mode_is_rejected_by_the_parser() -> None:
    with pytest.raises(SystemExit):
        _args("--homophone-dependency-mode", "always")


def test_dependency_mode_requires_the_homophone_resolver(tmp_path, capsys, monkeypatch) -> None:
    import jp_learning_platform.__main__ as cli

    monkeypatch.setattr(
        cli, "AudioLoader", lambda: pytest.fail("must fail before audio work")
    )
    code = main(
        [
            "transcribe",
            str(tmp_path / "in.mp3"),
            "--output-dir",
            str(tmp_path),
            "--homophone-dependency-mode",
            "enforce",
        ]
    )
    assert code == 1
    assert "requires --enable-homophone-resolver" in capsys.readouterr().err


def test_modes_change_the_homophone_stage_fingerprint() -> None:
    def fingerprint(*extra: str) -> str:
        stage = HomophoneResolutionStage(_build_homophone_resolver(_args(*extra)))
        return _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)[0]

    off = fingerprint()
    audit = fingerprint("--homophone-dependency-mode", "audit")
    enforce = fingerprint("--homophone-dependency-mode", "enforce")
    assert len({off, audit, enforce}) == 3


def test_verifier_fingerprint_tracks_ginza_version(monkeypatch) -> None:
    versions = {"spacy": "3", "ginza": "5", "ja-ginza": "1"}
    monkeypatch.setattr(analysis_environment.metadata, "version", versions.__getitem__)

    def fingerprint() -> str:
        analysis_environment.ginza_environment_identity.cache_clear()
        stage = HomophoneResolutionStage(
            _build_homophone_resolver(_args("--homophone-dependency-mode", "enforce"))
        )
        return _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)[0]

    try:
        before = fingerprint()
        versions["ja-ginza"] = "2"
        assert before != fingerprint()
    finally:
        analysis_environment.ginza_environment_identity.cache_clear()


# --- evaluation helper -------------------------------------------------------


def _artifact(decisions: list[dict], sentences: list[str]) -> dict:
    return {
        "context": {
            "document": {
                "segments": [
                    {"position": index, "sentences": [{"text": text}]}
                    for index, text in enumerate(sentences)
                ]
            }
        },
        "data": {"decisions": decisions},
    }


def _decision(position: int, start: int, original: str, selected: str, accepted: bool) -> dict:
    return {
        "segment_position": position,
        "sentence_index": 0,
        "original_text": original,
        "selected_text": selected,
        "accepted": accepted,
        "reason": "test",
        "review_required": False,
        "target_start": start,
        "target_end": start + len(original),
    }


def test_cases_file_is_well_formed() -> None:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids))
    for case in cases:
        assert case["surface"] in case["sentence_contains"]
        assert case["expected"] in {"replace", "keep"}
        assert (case["expected"] == "replace") == ("expected_text" in case)
    assert {"replace", "keep"} == {case["expected"] for case in cases}
    # The same surface appears as both a positive and a negative case.
    replace = {c["surface"] for c in cases if c["expected"] == "replace"}
    keep = {c["surface"] for c in cases if c["expected"] == "keep"}
    assert replace & keep


def test_evaluation_scores_replace_keep_and_missing_cases() -> None:
    cases = [
        {"id": "a", "sentence_contains": "席を開けて", "surface": "開け", "expected": "replace", "expected_text": "空け"},
        {"id": "b", "sentence_contains": "用紙を開けて", "surface": "開け", "expected": "keep"},
        {"id": "c", "sentence_contains": "席を開けて", "surface": "開け", "expected": "keep"},
        {"id": "d", "sentence_contains": "存在しない文", "surface": "文", "expected": "keep"},
    ]
    # Stage output: the accepted replacement is already applied to the text.
    sentences = ["席を空けてもらう", "用紙を開けてください"]
    artifact = _artifact(
        [_decision(0, 2, "開け", "空け", True), _decision(1, 3, "開け", "開け", False)],
        sentences,
    )
    results = {r.case_id: r for r in evaluate_cases(artifact, cases)}
    assert results["a"].passed
    assert results["b"].passed
    assert results["a"].stage == "replaced"
    assert not results["c"].passed  # replaced although labelled keep
    assert results["d"].status == "sentence_not_found" and not results["d"].passed


def test_evaluation_treats_missing_decision_as_keep_only() -> None:
    cases = [
        {"id": "keep", "sentence_contains": "席を開けて", "surface": "開け", "expected": "keep"},
        {"id": "replace", "sentence_contains": "席を開けて", "surface": "開け", "expected": "replace", "expected_text": "空け"},
    ]
    results = {r.case_id: r for r in evaluate_cases(_artifact([], ["席を開けてもらう"]), cases)}
    assert results["keep"].passed and results["keep"].status == "no_decision"
    assert not results["replace"].passed
    assert results["replace"].stage == "no_record"


def _case(case_id: str = "x", fragment: str = "席を開けて", **extra) -> dict:
    return {
        "id": case_id, "sentence_contains": fragment, "surface": "開け",
        "expected": "replace", "expected_text": "空け", **extra,
    }


def test_failures_are_classified_by_stage() -> None:
    def run(reason: str, dependency_reason: str | None = None):
        decision = _decision(0, 2, "開け", "開け", False)
        decision["reason"] = reason
        decision["dependency_reason"] = dependency_reason
        return evaluate_cases(_artifact([decision], ["席を開けてもらう"]), [_case()])[0]

    assert run("no_same_reading_candidate").stage == "no_scored_candidate"
    assert run("candidate_not_better_than_original").stage == "score_rejected"
    assert run("candidate_score_ratio_too_low").stage == "score_rejected"
    rejected = run("no_dependency_support", "no_dependency_support")
    assert rejected.stage == "dependency_rejected" and not rejected.passed
    assert rejected.dependency_checked and rejected.dependency_reason == "no_dependency_support"
    assert run("something_else").stage == "other_rejection"


def test_replacement_without_dependency_record_is_not_reported_as_checked() -> None:
    plain = _decision(0, 2, "開け", "空け", True)
    plain["dependency_reason"] = None
    result = evaluate_cases(_artifact([plain], ["席を空けてもらう"]), [_case()])[0]
    assert result.passed and result.stage == "replaced"
    assert result.dependency_checked is False and result.dependency_reason is None

    audited = _decision(0, 2, "開け", "空け", True)
    audited["dependency_reason"] = "dependency_supported"
    result = evaluate_cases(_artifact([audited], ["席を空けてもらう"]), [_case()])[0]
    assert result.dependency_checked is True and result.dependency_reason == "dependency_supported"


def test_audit_record_classifies_a_case_without_decision() -> None:
    artifact = _artifact([], ["席を開けてもらう"])
    artifact["data"]["candidate_generation_audits"] = [
        {"segment_position": 0, "sentence_index": 0, "surface": "開け", "target_start": 2,
         "reason": "inflected_candidate_not_generated"},
        {"segment_position": 0, "sentence_index": 0, "surface": "開け", "target_start": 9,
         "reason": "prefilter_target_limit"},
    ]
    result = evaluate_cases(artifact, [_case()])[0]
    assert result.stage == "no_scored_candidate"
    assert result.audit_reason == "inflected_candidate_not_generated"


def test_decision_at_another_position_is_not_attributed_to_the_case() -> None:
    # The first 開け was replaced; the case targets the second, unchanged one.
    sentences = ["席を空けてから用紙を開けてください"]
    artifact = _artifact([_decision(0, 2, "開け", "空け", True)], sentences)
    keep = {"id": "k", "sentence_contains": "用紙を開けて", "surface": "開け", "expected": "keep"}
    replace = _case("r", "用紙を開けて")
    keep_result, replace_result = evaluate_cases(artifact, [keep, replace])
    assert keep_result.status == "no_decision" and keep_result.passed
    assert replace_result.status == "no_decision" and not replace_result.passed


def test_offsets_account_for_length_changing_earlier_replacements() -> None:
    first = _decision(0, 0, "あけ", "空けまして", True)  # grows by three characters
    second = _decision(0, 5, "開け", "開け", False)
    second["reason"] = "candidate_score_ratio_too_low"
    artifact = _artifact([first, second], ["空けまして用紙を開けて"])
    result = evaluate_cases(artifact, [_case("x", "用紙を開けて")])[0]
    assert result.status == "decided" and result.stage == "score_rejected"


def test_repeated_sentence_requires_a_position() -> None:
    sentences = ["席を開けてもらう", "席を空けてもらう"]
    artifact = _artifact([_decision(0, 2, "開け", "開け", False), _decision(1, 2, "開け", "空け", True)], sentences)
    ambiguous = evaluate_cases(artifact, [_case()])[0]
    assert ambiguous.status == "ambiguous_location" and not ambiguous.passed
    assert not evaluate_cases(artifact, [_case(segment_position=0)])[0].passed
    assert evaluate_cases(artifact, [_case(segment_position=1)])[0].passed


def test_repeated_surface_in_one_sentence_is_ambiguous_without_a_unique_fragment() -> None:
    artifact = _artifact([_decision(0, 0, "開け", "開け", False)], ["開けて開けて"])
    case = {"id": "x", "sentence_contains": "開けて", "surface": "開け", "expected": "keep"}
    assert evaluate_cases(artifact, [case])[0].status == "ambiguous_location"


def test_several_decisions_at_one_position_are_reported_as_ambiguous() -> None:
    artifact = _artifact(
        [_decision(0, 2, "開け", "開け", False), _decision(0, 2, "開け", "空け", True)],
        ["席を開けてもらう"],
    )
    assert evaluate_cases(artifact, [_case()])[0].status == "ambiguous"


def test_shipped_cases_pin_repeated_fragments_to_a_segment() -> None:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    pinned = {case["id"] for case in cases if "segment_position" in case}
    assert {"seki_o_akete", "shitsumon_o_kiite"} <= pinned


def test_evaluation_command_reports_and_sets_exit_code(tmp_path, capsys) -> None:
    artifact = tmp_path / "artifact.json"
    artifact.write_text(
        json.dumps(_artifact([], ["席を開けてもらう"])), encoding="utf-8"
    )
    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps({"cases": [{"id": "x", "sentence_contains": "席を開けて", "surface": "開け", "expected": "replace", "expected_text": "空け"}]}),
        encoding="utf-8",
    )
    assert evaluation_main([str(artifact), str(artifact), str(cases)]) == 1
    assert "FAIL x" in capsys.readouterr().out
    assert evaluation_main([]) == 2


def test_evaluation_checks_input_and_output_with_multiple_changes() -> None:
    cases = [_case(fragment="席を開けて")]
    first = _decision(0, 0, "前", "前方", True)
    second = _decision(0, 3, "開け", "空け", True)
    source = _artifact([], ["前席を開けて"])
    output = _artifact([first, second], ["前方席を空けて"])
    assert evaluate_cases(output, cases, source)[0].passed
    output["context"]["document"]["segments"][0]["sentences"][0]["text"] = "前方席を閉めて"
    assert evaluate_cases(output, cases, source)[0].status == "output_decision_mismatch"


def test_shadow_coverage_does_not_treat_unchecked_keep_as_validator_pass():
    artifact = _artifact([], ['席を開けてもらう'])
    source = _artifact([], ['席を開けてもらう'])
    case = {'id': 'keep', 'sentence_contains': '席を開けて', 'surface': '開け',
            'expected': 'keep', 'shadow_candidate': '空け'}
    result = evaluate_cases(artifact, [case], source, {'targets': []})[0]
    assert result.passed and result.shadow_status == 'passed_unexercised'
    assert result.shadow_reference_agreement is None
    row = {'segment_position': 0, 'sentence_index': 0, 'start': 2, 'surface': '開け',
           'candidates': [{'text': '空け', 'dependency_status': 'analysis_unavailable',
                           'dependency_accepted': None, 'dependency_reason': 'dependency_analysis_unavailable'}]}
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert result.shadow_status == 'analysis_unavailable'
    assert result.shadow_reference_agreement is None
    row['candidates'][0].update(dependency_status='inconclusive', dependency_accepted=False,
                                 dependency_reason='dependency_context_inconclusive', dependency_ratio=1.0)
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert result.shadow_status == 'inconclusive'
    assert result.shadow_reference_agreement is None
    row['candidates'][0].update(dependency_status='supported', dependency_accepted=True,
                                 dependency_reason='dependency_context_supported')
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert result.shadow_reference_agreement is False
    row['candidates'][0].update(dependency_status='structure_stopped', dependency_accepted=None,
                                 dependency_reason='dependency_context_changed')
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert result.shadow_reference_agreement is None
    result = evaluate_cases(artifact, [case], source, {'status': 'execution_error', 'targets': []})[0]
    assert result.shadow_status == 'audit_error' and result.shadow_reference_agreement is None


def test_expected_candidate_unscored_and_known_gap_remain_visible():
    artifact = _artifact([], ['席を開けてもらう'])
    source = _artifact([], ['席を開けてもらう'])
    case = {'id': 'replace', 'sentence_contains': '席を開けて', 'surface': '開け',
            'expected': 'replace', 'expected_text': '空け'}
    row = {'segment_position': 0, 'sentence_index': 0, 'start': 2, 'surface': '開け',
           'candidates': []}
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert not result.passed and result.shadow_status == 'expected_not_scored'
    case['known_gap'] = 'reading missing'
    result = evaluate_cases(artifact, [case], source, {'targets': [row]})[0]
    assert not result.passed and result.shadow_status == 'known_gap'
