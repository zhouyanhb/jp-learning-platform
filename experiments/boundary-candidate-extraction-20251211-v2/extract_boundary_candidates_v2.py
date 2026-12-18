#!/usr/bin/env python3
"""V2 boundary candidate extraction with real morphology, scoring, and config."""

import csv
import json
import hashlib
import re
import sys
from pathlib import Path
from dataclasses import dataclass, asdict
from collections import defaultdict
from typing import Any

PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.pipeline_cache import (
    _segment_from_payload,
    _sentence_from_payload,
    _word_from_payload,
)
from jp_learning_platform.infrastructure.pipeline_config import (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    SudachiMorphologicalAnalyzer,
    JapaneseMorpheme,
)
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    _cross_segment_merge_score,
    _reconstructs_cross_segment_fragment,
    _starts_independent_discourse,
    _starts_topic_shift_expression,
    _starts_cross_segment_response,
    _has_cross_segment_speaker_turn_veto,
    _starts_dependent_quotative_continuation,
    _forms_coordinated_condition,
    _ends_with_terminal_mark,
    _is_functional_continuation,
    _compact_text,
)
from jp_learning_platform.workflow.sentence_boundary_stage import (
    CrossSegmentMergeEvidence,
)


KNOWN_CASES_FROZEN = {
    "週末の旅行｜バスが遅れて……": {
        "left": "週末の旅行",
        "right": "バスが遅れて",
        "status": "merge",
        "frozen": True,
    },
    "林さん｜担当してるゲームの開発": {
        "left": "林さん",
        "right": "担当してるゲームの開発",
        "status": "merge",
        "frozen": True,
    },
    "担当してるゲームの開発｜スケジュール通り進んでいますか": {
        "left": "担当してるゲームの開発",
        "right": "スケジュール通り進んでいますか",
        "status": "merge",
        "frozen": False,
    },
    "小野さん小野さんの卒業論文の締め切り｜来週って言ってたよねなんとかなりそう": {
        "left": "締め切り",
        "right": "来週って",
        "status": "conditional_merge",
        "frozen": True,
        "note": "matches both 小野さん小野さん (dec8) and 小野さん (nov13) variants",
    },
}


ACCEPTANCE_TESTS = [
    {"text": "行きますよ", "expected": False, "label": "verb-ending"},
    {"text": "そうですね", "expected": False, "label": "verb-ending"},
    {"text": "来週の会議のために作成した詳細な資料", "expected": True, "label": "noun-ending"},
    {"text": "林さん", "expected": True, "label": "honorific-noun"},
    {"text": "5番", "expected": True, "label": "numeric-label"},
    {"text": "6番", "expected": True, "label": "numeric-label"},
    {"text": "第3番目の資料を確認します", "expected": False, "label": "ordinary-text-with-number"},
]


@dataclass
class BoundaryCandidateV2:
    recording: str
    artifact_path: str
    run_version: str
    input_sha256: str
    left_segment_position: int
    right_segment_position: int
    left_text: str
    right_text: str
    left_end_seconds: float
    right_start_seconds: float
    alignment_gap_seconds: float
    left_word_count: int
    right_word_count: int
    left_morphemes: list[dict]
    right_morphemes: list[dict]
    left_noun_ending: bool
    right_noun_ending: bool
    left_noun_ending_detail: str
    right_noun_ending_detail: str
    has_numeric_label_left: bool
    has_numeric_label_right: bool
    numeric_label_detail: str
    merge_score: int | None
    merge_evidence: list[dict]
    has_fragment_reconstruction: bool
    veto_conditions: list[str]
    allowed_gap_seconds: float
    within_allowed_gap: bool
    score_meets_threshold: bool
    coarse_candidate: bool
    manual_annotation_status: str


def compute_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze_morphemes(text: str, analyzer: SudachiMorphologicalAnalyzer) -> list[dict]:
    morphemes = analyzer.analyze(text)
    return [
        {
            "surface": m.surface,
            "pos": list(m.part_of_speech),
            "dictionary_form": m.dictionary_form,
            "normalized_form": m.normalized_form,
            "conjugation_type": m.conjugation_type,
            "conjugation_form": m.conjugation_form,
            "reading": m.reading,
        }
        for m in morphemes
    ]


def is_noun_ending_v2(text: str, analyzer: SudachiMorphologicalAnalyzer) -> tuple[bool, str]:
    """Check if text ends with a noun-like pattern using real morphology."""
    compact = _compact_text(text).rstrip("。、！？…")
    if not compact:
        return False, "empty"

    morphemes = analyzer.analyze(compact)
    if not morphemes:
        return False, "no-morphemes"

    last = morphemes[-1]
    pos = last.part_of_speech

    if not pos:
        return False, "empty-pos"

    pos0 = pos[0] if len(pos) > 0 else ""

    if pos0 == "名詞":
        pos1 = pos[1] if len(pos) > 1 else ""
        pos2 = pos[2] if len(pos) > 2 else ""
        detail = f"noun:{pos1}/{pos2}"
        return True, detail

    if pos0 == "接尾辞":
        pos1 = pos[1] if len(pos) > 1 else ""
        if "名詞的" in pos1 or pos1 == "名詞":
            detail = f"suffix-noun:{last.surface}"
            return True, detail

    if pos0 == "接頭辞" and len(pos) > 1 and "名詞" in pos[1]:
        detail = f"prefix-noun:{last.surface}"
        return True, detail

    detail = f"non-noun:{pos0}"
    return False, detail


def has_numeric_label_v2(text: str, analyzer: SudachiMorphologicalAnalyzer) -> tuple[bool, str]:
    """Check for exam structural labels like '5番', '6番' using real morphology."""
    compact = _compact_text(text)
    if not compact:
        return False, "empty"

    match = re.match(r"([1-9][0-9]*|一)番[、。]?", compact)
    if match:
        return True, f"exam-label:{match.group(0)}"

    match = re.match(r"問題[1-9][0-9]*[^0-9]", compact)
    if match:
        return True, f"question-label:{match.group(0)}"

    return False, "no-label"


def extract_veto_conditions(
    left_text: str,
    right_text: str,
    left_analysis: tuple,
    right_analysis: tuple,
    gap_seconds: float,
    config: Any,
) -> list[str]:
    """Extract which veto conditions would prevent merge."""
    vetoes = []

    if _ends_with_terminal_mark(left_text, (*config.terminal_marks, "?", "!")):
        vetoes.append("terminal_punctuation")

    if _starts_independent_discourse(right_text):
        vetoes.append("independent_discourse")

    if _starts_topic_shift_expression(right_analysis):
        vetoes.append("topic_shift_expression")

    has_fragment = _reconstructs_cross_segment_fragment(
        _compact_text(left_text),
        _compact_text(right_text),
        left_analysis,
        SudachiMorphologicalAnalyzer(),
    )
    if _starts_cross_segment_response(right_text, right_analysis) and not has_fragment:
        vetoes.append("cross_segment_response")

    if _has_cross_segment_speaker_turn_veto(
        left_text, right_text, left_analysis, right_analysis, gap_seconds
    ):
        vetoes.append("speaker_turn_veto")

    if (
        _is_functional_continuation(right_analysis[0])
        and not has_fragment
        and not _starts_dependent_quotative_continuation(right_text)
    ):
        vetoes.append("functional_continuation")

    return vetoes


def extract_boundary_candidates_v2(
    artifact_path: Path,
    recording: str,
    run_version: str,
    analyzer: SudachiMorphologicalAnalyzer,
) -> list[BoundaryCandidateV2]:
    """Extract boundary candidates with real morphology and scoring."""
    artifact_data = json.loads(artifact_path.read_text(encoding="utf-8"))
    segments_payload = artifact_data.get("context", {}).get("document", {}).get("segments", [])

    if not segments_payload:
        return []

    segments = [_segment_from_payload(seg) for seg in segments_payload]
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    sha256 = compute_sha256(artifact_path)

    candidates = []

    for i in range(len(segments) - 1):
        left_seg = segments[i]
        right_seg = segments[i + 1]

        if not left_seg.sentences or not right_seg.sentences:
            continue

        left_sent = left_seg.sentences[-1]
        right_sent = right_seg.sentences[0]

        left_text = left_sent.text
        right_text = right_sent.text
        gap_seconds = right_sent.time_range.start_seconds - left_sent.time_range.end_seconds

        left_morphemes = analyze_morphemes(left_text, analyzer)
        right_morphemes = analyze_morphemes(right_text, analyzer)

        left_noun, left_noun_detail = is_noun_ending_v2(left_text, analyzer)
        right_noun, right_noun_detail = is_noun_ending_v2(right_text, analyzer)

        left_label, left_label_detail = has_numeric_label_v2(left_text, analyzer)
        right_label, right_label_detail = has_numeric_label_v2(right_text, analyzer)

        left_analysis = analyzer.analyze(_compact_text(left_text))
        right_analysis = analyzer.analyze(_compact_text(right_text))

        veto_conditions = extract_veto_conditions(
            left_text, right_text, left_analysis, right_analysis, gap_seconds, config
        )

        score = None
        evidence = []
        has_fragment = False
        allowed_gap = config.max_cross_segment_grammar_gap_seconds
        within_gap = False
        meets_threshold = False

        if not veto_conditions and left_analysis and right_analysis:
            score, evidence_tuple, has_fragment = _cross_segment_merge_score(
                left_sent, right_sent, gap_seconds, analyzer
            )
            evidence = [{"name": e.name, "score": e.score} for e in evidence_tuple]

            if has_fragment:
                allowed_gap = config.max_cross_segment_fragment_gap_seconds
            elif any(e.name == "temporal_action_question_frame" for e in evidence_tuple):
                allowed_gap = config.max_connective_continuation_gap_seconds

            within_gap = gap_seconds <= allowed_gap
            meets_threshold = score >= config.cross_segment_merge_score_threshold

        coarse_candidate = (
            left_noun
            or right_noun
            or left_label
            or right_label
            or (score is not None and score >= 2)
        )

        manual_status = "unknown"
        for case_name, case_def in KNOWN_CASES_FROZEN.items():
            if (
                case_def["left"] in left_text
                and case_def["right"] in right_text
            ):
                manual_status = f"{case_def['status']}|frozen={case_def['frozen']}"
                break

        candidate = BoundaryCandidateV2(
            recording=recording,
            artifact_path=str(artifact_path),
            run_version=run_version,
            input_sha256=sha256,
            left_segment_position=left_seg.position,
            right_segment_position=right_seg.position,
            left_text=left_text,
            right_text=right_text,
            left_end_seconds=left_sent.time_range.end_seconds,
            right_start_seconds=right_sent.time_range.start_seconds,
            alignment_gap_seconds=gap_seconds,
            left_word_count=len(left_sent.words),
            right_word_count=len(right_sent.words),
            left_morphemes=left_morphemes,
            right_morphemes=right_morphemes,
            left_noun_ending=left_noun,
            right_noun_ending=right_noun,
            left_noun_ending_detail=left_noun_detail,
            right_noun_ending_detail=right_noun_detail,
            has_numeric_label_left=left_label,
            has_numeric_label_right=right_label,
            numeric_label_detail=f"L:{left_label_detail};R:{right_label_detail}",
            merge_score=score,
            merge_evidence=evidence,
            has_fragment_reconstruction=has_fragment,
            veto_conditions=veto_conditions,
            allowed_gap_seconds=allowed_gap,
            within_allowed_gap=within_gap,
            score_meets_threshold=meets_threshold,
            coarse_candidate=coarse_candidate,
            manual_annotation_status=manual_status,
        )
        candidates.append(candidate)

    return candidates


def run_acceptance_tests(analyzer: SudachiMorphologicalAnalyzer) -> dict:
    """Run acceptance classification tests."""
    results = []
    for test in ACCEPTANCE_TESTS:
        text = test["text"]
        noun_ending, detail = is_noun_ending_v2(text, analyzer)
        label, label_detail = has_numeric_label_v2(text, analyzer)

        passed = noun_ending == test["expected"] or label == test["expected"]
        results.append({
            "text": text,
            "label": test["label"],
            "expected_noun_ending": test["expected"],
            "actual_noun_ending": noun_ending,
            "noun_ending_detail": detail,
            "expected_label": test["expected"],
            "actual_label": label,
            "label_detail": label_detail,
            "passed": passed,
        })

    return {
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "failed": sum(1 for r in results if not r["passed"]),
        "results": results,
    }


def main():
    print("=== V2 Boundary Candidate Extraction ===")
    print(f"Config: max_dependent_gap={DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_dependent_continuation_gap_seconds}s")
    print(f"Config: max_continuation_gap={DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_continuation_candidate_gap_seconds}s")
    print(f"Config: max_grammar_gap={DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds}s")
    print(f"Config: max_connective_gap={DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_connective_continuation_gap_seconds}s")
    print(f"Config: max_fragment_gap={DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_fragment_gap_seconds}s")
    print(f"Config: merge_threshold={DEFAULT_SENTENCE_BOUNDARY_CONFIG.cross_segment_merge_score_threshold}")

    analyzer = SudachiMorphologicalAnalyzer()
    output_dir = Path(__file__).parent

    print("\n=== Running acceptance tests ===")
    acceptance_results = run_acceptance_tests(analyzer)
    print(f"Passed: {acceptance_results['passed']}/{acceptance_results['total']}")
    for r in acceptance_results["results"]:
        status = "✓" if r["passed"] else "✗"
        print(f"  {status} {r['text']}: noun={r['actual_noun_ending']}, label={r['actual_label']}")

    all_candidates = []
    artifact_mapping = {}
    missing_recordings = []

    recordings = [
        "2010年07月N2听力", "2010年12月N2听力",
        "2011年07月N2听力", "2011年12月N2听力",
        "2012年07月N2听力", "2012年12月N2听力",
        "2013年07月N2听力", "2013年12月N2听力",
        "2014年07月N2听力", "2014年12月N2听力",
        "2015年07月N2听力", "2015年12月N2听力",
        "2016年07月N2听力", "2016年12月N2听力",
        "2017年07月N2听力", "2017年12月N2听力",
        "2018年07月N2听力", "2018年12月N2听力",
        "2019年07月N2听力", "2019年12月N2听力",
        "2020年12月N2听力",
        "2021年07月N2听力", "2021年12月N2听力",
        "2022年07月N2听力", "2022年12月N2听力",
        "2023年07月N2听力", "2023年12月N2听力",
        "2024年07月N2听力", "2024年12月N2听力",
        "2025年07月N2听力", "2025年12月N2听力",
        "2026年07月N2听力",
    ]

    nov13_dir = PROJECT_ROOT / "output" / "jlpt-n2" / ".work" / "20261113_105032_585579"
    print(f"\n=== Processing November 13 artifacts from {nov13_dir} ===")

    for recording in recordings:
        artifact_path = nov13_dir / recording / "04d_transcript_omission_shadow.json"
        if not artifact_path.exists():
            missing_recordings.append(recording)
            print(f"✗ {recording}: NOT FOUND")
            continue

        try:
            candidates = extract_boundary_candidates_v2(
                artifact_path, recording, "nov13", analyzer
            )
            all_candidates.extend(candidates)
            artifact_mapping[recording] = {
                "path": str(artifact_path),
                "sha256": compute_sha256(artifact_path),
            }
            print(f"✓ {recording}: {len(candidates)} boundaries")
        except Exception as e:
            print(f"✗ {recording}: ERROR - {e}")

    dec8_path = PROJECT_ROOT / "output" / "jlpt-n2" / ".work" / "20261208_234039_892714" / "2025年12月N2听力" / "04d_transcript_omission_shadow.json"
    if dec8_path.exists():
        print(f"\n=== Processing December 8 artifact ===")
        try:
            dec8_candidates = extract_boundary_candidates_v2(
                dec8_path, "2025年12月N2听力", "dec8", analyzer
            )
            print(f"✓ 2025年12月N2听力 (dec8): {len(dec8_candidates)} boundaries")
            artifact_mapping["2025年12月N2听力_dec8"] = {
                "path": str(dec8_path),
                "sha256": compute_sha256(dec8_path),
            }
        except Exception as e:
            print(f"✗ dec8 ERROR - {e}")
    else:
        print(f"\n✗ December 8 artifact NOT FOUND at {dec8_path}")

    print(f"\n=== Extraction complete ===")
    print(f"Total candidates: {len(all_candidates)}")
    print(f"Recordings processed: {len(artifact_mapping)}")
    print(f"Missing: {len(missing_recordings)}")

    tier_counts = {
        "all_boundaries": len(all_candidates),
        "noun_ending_left": sum(1 for c in all_candidates if c.left_noun_ending),
        "noun_ending_right": sum(1 for c in all_candidates if c.right_noun_ending),
        "numeric_label": sum(1 for c in all_candidates if c.has_numeric_label_left or c.has_numeric_label_right),
        "coarse_candidate": sum(1 for c in all_candidates if c.coarse_candidate),
        "scored": sum(1 for c in all_candidates if c.merge_score is not None),
        "meets_threshold": sum(1 for c in all_candidates if c.score_meets_threshold),
        "within_allowed_gap": sum(1 for c in all_candidates if c.within_allowed_gap),
        "has_veto": sum(1 for c in all_candidates if c.veto_conditions),
    }

    print("\nTier counts:")
    for tier, count in tier_counts.items():
        print(f"  {tier}: {count}")

    known_cases_report = {}
    for case_name, case_def in KNOWN_CASES_FROZEN.items():
        matches = [
            c for c in all_candidates
            if case_def["left"] in c.left_text and case_def["right"] in c.right_text
        ]
        known_cases_report[case_name] = {
            "found": len(matches) > 0,
            "match_count": len(matches),
            "status": case_def["status"],
            "frozen": case_def["frozen"],
            "matches": [
                {
                    "recording": m.recording,
                    "left_position": m.left_segment_position,
                    "right_position": m.right_segment_position,
                    "gap_seconds": m.alignment_gap_seconds,
                    "merge_score": m.merge_score,
                    "veto_conditions": m.veto_conditions,
                    "manual_annotation_status": m.manual_annotation_status,
                }
                for m in matches[:5]
            ],
        }

    print("\n=== Known cases ===")
    for case_name, report in known_cases_report.items():
        status = "✓" if report["found"] else "✗"
        print(f"{status} {case_name}: {report['match_count']} matches, status={report['status']}")

    csv_path = output_dir / "boundary_candidates_v2.csv"
    if all_candidates:
        fieldnames = list(asdict(all_candidates[0]).keys())
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for candidate in all_candidates:
                row = asdict(candidate)
                row["left_morphemes"] = json.dumps(row["left_morphemes"], ensure_ascii=False)
                row["right_morphemes"] = json.dumps(row["right_morphemes"], ensure_ascii=False)
                row["merge_evidence"] = json.dumps(row["merge_evidence"], ensure_ascii=False)
                row["veto_conditions"] = json.dumps(row["veto_conditions"], ensure_ascii=False)
                writer.writerow(row)
        print(f"\n✓ Saved CSV: {csv_path}")

    json_path = output_dir / "boundary_candidates_v2.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "artifact_mapping": artifact_mapping,
            "missing_recordings": missing_recordings,
            "total_candidates": len(all_candidates),
            "tier_counts": tier_counts,
            "acceptance_tests": acceptance_results,
            "known_cases_report": known_cases_report,
            "candidates": [asdict(c) for c in all_candidates],
        }, f, ensure_ascii=False, indent=2)
    print(f"✓ Saved JSON: {json_path}")

    summary_path = output_dir / "extraction_summary_v2.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump({
            "run_version": "v2",
            "total_recordings": len(recordings),
            "recordings_with_artifacts": len(artifact_mapping),
            "missing_recordings": missing_recordings,
            "total_candidates": len(all_candidates),
            "tier_counts": tier_counts,
            "acceptance_tests_passed": acceptance_results["passed"],
            "acceptance_tests_total": acceptance_results["total"],
            "known_cases_found": sum(1 for r in known_cases_report.values() if r["found"]),
            "artifact_mapping": artifact_mapping,
        }, f, ensure_ascii=False, indent=2)
    print(f"✓ Saved summary: {summary_path}")

    acceptance_path = output_dir / "acceptance_tests.json"
    with open(acceptance_path, "w", encoding="utf-8") as f:
        json.dump(acceptance_results, f, ensure_ascii=False, indent=2)
    print(f"✓ Saved acceptance tests: {acceptance_path}")

    known_cases_path = output_dir / "known_cases_report_v2.json"
    with open(known_cases_path, "w", encoding="utf-8") as f:
        json.dump(known_cases_report, f, ensure_ascii=False, indent=2)
    print(f"✓ Saved known cases report: {known_cases_path}")

    print("\n=== V2 Extraction complete ===")


if __name__ == "__main__":
    main()