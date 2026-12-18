"""Round 29K additive policy regression; no audio/model dependencies."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jp_learning_platform.infrastructure.acoustic_shadow_review_policy import (
    evaluate_review_policy, review_policy_summary,
)


def fixture(*, adjacent=False, relation="TARGET_MATCH"):
    return {
        "identity": {"index": 1, "text": "そうかな"},
        "status": "ANALYZED",
        "risk_status": "ADJACENT_REGION",  # aggregate flag intentionally independent
        "automatic_action": "ABSTAIN",
        "candidates": [
            {"start_sample": 10, "end_sample_exclusive": 20, "adjacent_region_risk": False},
            {"start_sample": 10, "end_sample_exclusive": 30, "adjacent_region_risk": adjacent},
        ],
        "ranking": {
            "ranking_status": "REVIEW_ONLY", "action": "ABSTAIN",
            "review_candidate": "candidate_001",
            "candidates": [
                {"candidate_id": "candidate_000", "start_sample": 10, "end_sample_exclusive": 20},
                {"candidate_id": "candidate_001", "start_sample": 10, "end_sample_exclusive": 30,
                 "relation": relation, "ctc_status": "OK", "pcm_sha256": "a" * 64,
                 "wav_sha256": "b" * 64,
                 "ctc_candidate_scores": {"logp_blank": -10.0, "logp_target": -1.0,
                                          "logp_double_target": -20.0}},
            ],
        },
    }


class TestRound29KReviewPolicy(unittest.TestCase):
    def test_candidate_flag_false_ignores_aggregate_flag_and_never_writes(self):
        record = fixture()
        before = deepcopy(record)
        result = evaluate_review_policy(record)
        self.assertEqual(result["status"], "REVIEW_ONLY")
        self.assertEqual(result["review_candidate"], "candidate_001")
        self.assertEqual(result["automatic_action"], "ABSTAIN")
        self.assertEqual(record, before)

    def test_candidate_flag_true_vetoes_without_selecting_safe_alternative(self):
        record = fixture(adjacent=True)
        record["risk_status"] = "NONE"
        result = evaluate_review_policy(record)
        self.assertEqual(result["status"], "VETO_KEEP_ORIGINAL")
        self.assertIsNone(result["review_candidate"])
        self.assertEqual(result["selected_candidate_evidence"]["candidate_id"], "candidate_001")
        self.assertEqual(record["ranking"]["review_candidate"], "candidate_001")

    def test_unknown_or_extra_text_is_not_eligible(self):
        for relation in ("UNKNOWN", "EXTRA_TEXT_HINT", None):
            with self.subTest(relation=relation):
                result = evaluate_review_policy(fixture(relation=relation))
                self.assertEqual(result["status"], "NOT_ELIGIBLE")
                self.assertIsNone(result["review_candidate"])

    def test_missing_or_non_boolean_candidate_risk_fails_closed(self):
        for value in (None, 0, "false"):
            with self.subTest(value=value):
                record = fixture()
                record["candidates"][1]["adjacent_region_risk"] = value
                self.assertEqual(evaluate_review_policy(record)["status"], "BLOCKED")

    def test_ambiguous_exact_span_or_candidate_identifier_fails_closed(self):
        for k in ("span", "rank"):
            with self.subTest(k=k):
                record = fixture()
                candidates = record["candidates"] if k == "span" else record["ranking"]["candidates"]
                candidates.append(deepcopy(candidates[-1]))
                self.assertEqual(evaluate_review_policy(record)["status"], "BLOCKED")

    def test_missing_or_nonfinite_ctc_scores_fails_closed(self):
        for value in (None, float("nan"), float("inf"), "1", True):
            with self.subTest(value=value):
                record = fixture()
                record["ranking"]["candidates"][1]["ctc_candidate_scores"]["logp_target"] = value
                self.assertEqual(evaluate_review_policy(record)["status"], "BLOCKED")

    def test_invalid_pcm_identity_fails_closed(self):
        record = fixture()
        record["ranking"]["candidates"][1]["pcm_sha256"] = "not a hash"
        self.assertEqual(evaluate_review_policy(record)["status"], "BLOCKED")

    def test_no_raw_review_and_blocked_remain_noneligible(self):
        record = fixture()
        record["ranking"]["ranking_status"] = "MISSING_BOUNDARY_EVIDENCE"
        self.assertEqual(evaluate_review_policy(record)["status"], "NOT_ELIGIBLE")
        record["status"] = "BLOCKED"
        self.assertEqual(evaluate_review_policy(record)["status"], "NOT_ELIGIBLE")

    def test_unexpected_automatic_action_fails_closed(self):
        record = fixture()
        record["automatic_action"] = "APPLY"
        self.assertEqual(evaluate_review_policy(record)["status"], "BLOCKED")

    def test_summary_is_additive_preserving_raw_rank_and_candidate_identity(self):
        records = [fixture(), fixture(adjacent=True), fixture(relation="UNKNOWN")]
        for i, record in enumerate(records, 1):
            record["identity"]["index"] = i
        before = deepcopy(records)
        summary = review_policy_summary(records)
        self.assertEqual(summary["status_counts"],
                         {"REVIEW_ONLY": 1, "VETO_KEEP_ORIGINAL": 1, "NOT_ELIGIBLE": 1})
        self.assertEqual(len(summary["review_queue"]), 1)
        self.assertEqual(summary["review_queue"][0]["subtitle_index"], 1)
        self.assertEqual(summary["review_queue"][0]["candidate_id"], "candidate_001")
        self.assertEqual([{k: v for k, v in r.items() if k != "review_policy"} for r in records],
                         before)

    def test_public_observer_report_contains_additive_policy(self):
        # Public observe() integration only. Raw ranking is supplied as a
        # fixture; real frozen CTC/ranker evidence is tested by replay separately.
        from jp_learning_platform.domain.models import Document, PipelineContext, Subtitle, TimeRange
        from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.wav"
            subtitle = Subtitle(index=1, text="そうかな", time_range=TimeRange(0.0, 1.0))
            doc = Document(source_path=source, subtitles=(subtitle,))
            context = PipelineContext("test-policy", doc, root)
            observer = AcousticShadowObserver(report_directory=root / "shadow",
                                              source_module_loader=object(), write_audio_previews=False)
            raw = fixture(adjacent=True)
            before = deepcopy(raw)
            with patch.object(AcousticShadowObserver, "_provenance", return_value={}), \
                 patch.object(AcousticShadowObserver, "_observe_subtitle", return_value=raw):
                obs = observer.observe(context=context, source_path=source, execution_path="cached")
            self.assertEqual(obs.report["review_policy"]["status_counts"], {"VETO_KEEP_ORIGINAL": 1})
            self.assertEqual(obs.records[0]["ranking"], before["ranking"])
            self.assertEqual(obs.records[0]["review_policy"]["automatic_action"], "ABSTAIN")
            self.assertEqual(json.loads(obs.report_path.read_text())["review_policy"]["review_queue"], [])
            self.assertEqual(context.document, doc)


if __name__ == "__main__":
    unittest.main()
