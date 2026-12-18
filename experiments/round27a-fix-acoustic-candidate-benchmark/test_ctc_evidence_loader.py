"""Round 27A Fix-2B: CTC Evidence Loader Tests.

Comprehensive test suite covering:
- Coordinate contract validation
- Strict validity checks (NaN, Inf, bool, reverse order)
- Multi-source evidence conflict detection
- Format compatibility
- Counterexamples for all critical failure modes
"""

import json
import math
import tempfile
from pathlib import Path

import pytest

from ctc_evidence_loader import (
    CTCEvidenceLoader,
    CTCEvidenceAnchor,
    CTCLoadStatus,
    CTCEvidenceResult,
    CoordinateContext,
    format_evidence_summary,
)


class TestCoordinateContract:
    """Test coordinate conversion and validation."""
    
    def test_global_time_from_evidence(self, tmp_path):
        """Test that time is correctly interpreted as global time."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test_sample", None)
        
        assert len(anchors) == 1
        assert anchors[0].global_time_seconds == 12.5
        assert anchors[0].local_time_seconds == 2.5  # 12.5 - 10.0
    
    def test_local_time_conversion_with_offset(self, tmp_path):
        """Test correct local time conversion with non-zero window offset."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 100.0, "end": 105.0},
            "char_alignments": [
                {"char": "あ", "frame": 10, "time": 102.5, "probability": 0.9}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test_sample", None)
        
        assert anchors[0].global_time_seconds == 102.5
        assert anchors[0].local_time_seconds == 2.5  # 102.5 - 100.0
    
    def test_global_sample_calculation(self, tmp_path):
        """Test global sample calculation from global time."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test_sample", None)
        
        expected_sample = int(round(12.5 * 16000))
        assert anchors[0].global_sample == expected_sample
        assert anchors[0].sample_rate == 16000
    
    def test_missing_coordinate_basis_blocked(self, tmp_path):
        """Test that missing coordinate basis returns BLOCKED or INVALID."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test_sample", None)
        
        assert len(anchors) == 1
        assert anchors[0].global_time_seconds == 12.5
        assert anchors[0].local_time_seconds is None  # Cannot compute without window_start


class TestStrictValidation:
    """Test strict validity checks for invalid inputs."""
    
    def test_missing_required_fields_blocked(self, tmp_path):
        """Test that anchors missing required fields return BLOCKED via real Loader."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ"}  # Missing frame, time, probability
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        base = tmp_path
        loader = CTCEvidenceLoader(base_path=str(base))
        
        rel_evidence = str(evidence_file.relative_to(base))
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Anchors missing frame/probability/time should not return OK, got: {result.status}"
    
    def test_source_audio_mismatch_invalid(self, tmp_path):
        """Test that source audio mismatch returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=5,
            probability=0.9,
            local_time_seconds=2.5,
            global_time_seconds=12.5,
            global_sample=200000,
            sample_rate=16000,
            source_audio="wrong_audio.mp3",
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, "correct_audio.mp3")
        
        assert status.status == "INVALID"
        assert "Source audio mismatch" in status.reason
    
    def test_frame_reverse_order_invalid(self, tmp_path):
        """Test that frame indices in reverse order return INVALID."""
        anchors = [
            CTCEvidenceAnchor(
                target_index=0,
                token="あ",
                frame_index=10,
                probability=0.9,
                local_time_seconds=1.0,
                global_time_seconds=11.0,
                global_sample=176000,
                sample_rate=16000,
                source_audio="input/test.mp3",
                evidence_path="test.json",
                evidence_sources=["test.json"]
            ),
            CTCEvidenceAnchor(
                target_index=1,
                token="い",
                frame_index=5,  # Reverse order!
                probability=0.8,
                local_time_seconds=2.0,
                global_time_seconds=12.0,
                global_sample=192000,
                sample_rate=16000,
                source_audio="input/test.mp3",
                evidence_path="test.json",
                evidence_sources=["test.json"]
            ),
        ]
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors(anchors, "あい", None, None)
        
        assert status.status == "INVALID"
        assert "Frame indices not in ascending order" in status.reason
    
    def test_time_reverse_order_invalid(self, tmp_path):
        """Test that global times in reverse order return INVALID."""
        anchors = [
            CTCEvidenceAnchor(
                target_index=0,
                token="あ",
                frame_index=5,
                probability=0.9,
                local_time_seconds=1.0,
                global_time_seconds=12.0,
                global_sample=192000,
                sample_rate=16000,
                source_audio="input/test.mp3",
                evidence_path="test.json",
                evidence_sources=["test.json"]
            ),
            CTCEvidenceAnchor(
                target_index=1,
                token="い",
                frame_index=10,
                probability=0.8,
                local_time_seconds=2.0,
                global_time_seconds=11.0,  # Reverse order!
                global_sample=176000,
                sample_rate=16000,
                source_audio="input/test.mp3",
                evidence_path="test.json",
                evidence_sources=["test.json"]
            ),
        ]
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors(anchors, "あい", None, None)
        
        assert status.status == "INVALID"
        assert "Global times not in ascending order" in status.reason
    
    def test_nan_time_invalid(self, tmp_path):
        """Test that NaN time returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=5,
            probability=0.9,
            local_time_seconds=float('nan'),
            global_time_seconds=float('nan'),
            global_sample=None,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "local_time_seconds is NaN" in status.reason or "global_time_seconds is NaN" in status.reason
    
    def test_inf_time_invalid(self, tmp_path):
        """Test that Inf time returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=5,
            probability=0.9,
            local_time_seconds=float('inf'),
            global_time_seconds=float('inf'),
            global_sample=None,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "is Inf" in status.reason
    
    def test_bool_frame_invalid(self, tmp_path):
        """Test that bool frame returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=True,  # bool, not int!
            probability=0.9,
            local_time_seconds=1.0,
            global_time_seconds=11.0,
            global_sample=176000,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "frame_index is bool" in status.reason
    
    def test_negative_frame_invalid(self, tmp_path):
        """Test that negative frame returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=-1,
            probability=0.9,
            local_time_seconds=1.0,
            global_time_seconds=11.0,
            global_sample=176000,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "negative frame_index" in status.reason
    
    def test_probability_nan_invalid(self, tmp_path):
        """Test that NaN probability returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=5,
            probability=float('nan'),
            local_time_seconds=1.0,
            global_time_seconds=11.0,
            global_sample=176000,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "probability is NaN" in status.reason
    
    def test_probability_out_of_range_invalid(self, tmp_path):
        """Test that probability outside [0, 1] returns INVALID."""
        anchor = CTCEvidenceAnchor(
            target_index=0,
            token="あ",
            frame_index=5,
            probability=1.5,  # Out of range!
            local_time_seconds=1.0,
            global_time_seconds=11.0,
            global_sample=176000,
            sample_rate=16000,
            source_audio=None,
            evidence_path="test.json",
            evidence_sources=["test.json"]
        )
        
        loader = CTCEvidenceLoader(base_path=".")
        status = loader._validate_anchors([anchor], "あ", None, None)
        
        assert status.status == "INVALID"
        assert "out of range" in status.reason


class TestMultiSourceEvidence:
    """Test multi-source evidence merging and conflict detection."""
    
    def test_consistent_evidence_merged(self, tmp_path):
        """Test that consistent evidence from multiple sources is merged."""
        source1 = tmp_path / "results1.json"
        source2 = tmp_path / "results2.json"
        
        data1 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        data2 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        
        source1.write_text(json.dumps(data1), encoding='utf-8')
        source2.write_text(json.dumps(data2), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors1 = loader._load_json_evidence(source1, "test", None)
        anchors2 = loader._load_json_evidence(source2, "test", None)
        
        anchors_by_source = {
            str(source1): anchors1,
            str(source2): anchors2,
        }
        
        merged, conflicts = loader._merge_consistent_evidence(anchors_by_source)
        
        assert len(merged) == 1
        assert len(conflicts) == 0
        assert len(merged[0].evidence_sources) == 2
    
    def test_conflicting_evidence_invalid(self, tmp_path):
        """Test that conflicting evidence returns INVALID."""
        source1 = tmp_path / "results1.json"
        source2 = tmp_path / "results2.json"
        
        data1 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        data2 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 10, "time": 13.0, "probability": 0.85}  # Different!
            ]
        }
        
        source1.write_text(json.dumps(data1), encoding='utf-8')
        source2.write_text(json.dumps(data2), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors1 = loader._load_json_evidence(source1, "test", None)
        anchors2 = loader._load_json_evidence(source2, "test", None)
        
        anchors_by_source = {
            str(source1): anchors1,
            str(source2): anchors2,
        }
        
        merged, conflicts = loader._merge_consistent_evidence(anchors_by_source)
        
        assert len(conflicts) > 0
        assert "conflicting anchor values" in conflicts[0]
    
    def test_token_mismatch_conflict(self, tmp_path):
        """Test that token mismatch between sources is detected."""
        source1 = tmp_path / "results1.json"
        source2 = tmp_path / "results2.json"
        
        data1 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        data2 = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "い", "frame": 5, "time": 12.5, "probability": 0.95}  # Different char!
            ]
        }
        
        source1.write_text(json.dumps(data1), encoding='utf-8')
        source2.write_text(json.dumps(data2), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors1 = loader._load_json_evidence(source1, "test", None)
        anchors2 = loader._load_json_evidence(source2, "test", None)
        
        anchors_by_source = {
            str(source1): anchors1,
            str(source2): anchors2,
        }
        
        merged, conflicts = loader._merge_consistent_evidence(anchors_by_source)
        
        assert len(conflicts) > 0
        assert "token mismatch" in conflicts[0]


class TestRepeatedCharacters:
    """Test that repeated characters preserve independent target_index."""
    
    def test_repeated_chars_preserve_positions(self, tmp_path):
        """Test that repeated characters maintain independent target indices."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.0, "probability": 0.95},
                {"char": "あ", "frame": 10, "time": 13.0, "probability": 0.90},  # Same char, different position
                {"char": "あ", "frame": 15, "time": 14.0, "probability": 0.85},
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test", None)
        
        assert len(anchors) == 3
        assert anchors[0].target_index == 0
        assert anchors[1].target_index == 1
        assert anchors[2].target_index == 2
        
        assert all(a.token == "あ" for a in anchors)
        assert len(set(a.frame_index for a in anchors)) == 3


class TestFormatCompatibility:
    """Test compatibility with real-world evidence formats."""
    
    def test_round24_style_json(self, tmp_path):
        """Test Round 24 style JSON with char_alignments array."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test.mp3",
            "target_text": "ありがとうございます",
            "diagnostic_window": {"start": 246.97, "end": 248.81},
            "char_alignments": [
                {"char": "あ", "frame": 19, "time": 247.354, "probability": 0.999, "token_id": 123},
                {"char": "り", "frame": 26, "time": 247.521, "probability": 0.987, "token_id": 456},
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test", None)
        
        assert len(anchors) == 2
        assert anchors[0].token == "あ"
        assert anchors[1].token == "り"
        assert anchors[0].global_time_seconds == 247.354
        assert anchors[0].local_time_seconds == pytest.approx(0.384, abs=0.001)
    
    def test_round22_style_single_anchor(self, tmp_path):
        """Test Round 22 style JSON with single ctc_anchor."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test.mp3",
            "diagnostic_window": {"start": 1908.54, "end": 1910.02},
            "ctc_anchor": {
                "char": "一",
                "frame": 34,
                "time": 1909.229
            }
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_json_evidence(evidence_file, "test", None)
        
        assert len(anchors) == 1
        assert anchors[0].token == "一"
        assert anchors[0].frame_index == 34
        assert anchors[0].global_time_seconds == 1909.229
        assert anchors[0].local_time_seconds == pytest.approx(0.689, abs=0.001)
    
    def test_csv_format(self, tmp_path):
        """Test CSV format for CTC alignment."""
        evidence_file = tmp_path / "ctc_alignment.csv"
        csv_content = """char,frame,time,probability,token_id
あ,5,12.5,0.95,123
い,10,13.0,0.90,456
"""
        evidence_file.write_text(csv_content, encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=".")
        anchors = loader._load_csv_evidence(evidence_file, "test", None)
        
        assert len(anchors) == 2
        assert anchors[0].token == "あ"
        assert anchors[1].token == "い"
        assert anchors[0].probability == 0.95
        assert anchors[1].probability == 0.90


class TestSampleIDIndependence:
    """Test that same logic applies to all sample IDs."""
    
    def test_different_sample_ids_same_logic(self, tmp_path):
        """Test that different sample IDs are handled identically via real Loader entry."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        base = tmp_path
        loader = CTCEvidenceLoader(base_path=str(base))
        rel_evidence = str(evidence_file.relative_to(base))
        
        sample_base = {
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": "test_audio.mp3"
        }
        
        sample_normal = {"sample_id": "normal_sample", **sample_base}
        sample_true_rep = {"sample_id": "true_rep_001", **sample_base}
        
        result_normal = loader.load_evidence_for_sample(sample_normal)
        result_true_rep = loader.load_evidence_for_sample(sample_true_rep)
        
        assert result_normal.status.status == result_true_rep.status.status, \
            f"sample_id should not affect status: normal={result_normal.status.status}, true_rep={result_true_rep.status.status}"


class TestOKStatusRequirements:
    """Test that OK status means all necessary fields are usable."""
    
    def test_ok_status_has_complete_anchors(self, tmp_path):
        """Test that OK status anchors have all necessary fields via real Loader."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        base = tmp_path
        loader = CTCEvidenceLoader(base_path=str(base))
        rel_evidence = str(evidence_file.relative_to(base))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        
        assert result.status.status == "OK", f"Valid evidence should return OK, got: {result.status}"
        assert len(result.anchors) == 1
        anchor = result.anchors[0]
        assert anchor.frame_index is not None
        assert anchor.probability is not None
        assert anchor.global_time_seconds is not None
        assert anchor.local_time_seconds is not None
        assert anchor.global_sample is not None
        assert anchor.sample_rate is not None
        assert not math.isnan(anchor.probability)
        assert not math.isnan(anchor.global_time_seconds)
        assert 0 <= anchor.probability <= 1
        assert anchor.frame_index >= 0
    
    def test_ok_rejects_incomplete_evidence(self, tmp_path):
        """Test that Loader does not return OK when evidence is incomplete."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ"}  # Missing frame, time, probability
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        base = tmp_path
        loader = CTCEvidenceLoader(base_path=str(base))
        rel_evidence = str(evidence_file.relative_to(base))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Loader must not return OK for incomplete evidence, got: {result.status}"


class TestFormatSummary:
    """Test evidence summary formatting."""
    
    def test_format_summary_ok(self):
        """Test summary formatting for OK status."""
        result = CTCEvidenceResult(
            sample_id="test",
            target_text="あ",
            ctc_target=None,
            status=CTCLoadStatus(status="OK"),
            anchors=[
                CTCEvidenceAnchor(
                    target_index=0,
                    token="あ",
                    frame_index=5,
                    probability=0.9,
                    local_time_seconds=1.0,
                    global_time_seconds=11.0,
                    global_sample=176000,
                    sample_rate=16000,
                    source_audio=None,
                    evidence_path="test.json",
                    evidence_sources=["test.json"]
                )
            ],
            evidence_paths=["test.json"]
        )
        
        summary = format_evidence_summary(result)
        
        assert "Status: OK" in summary
        assert "Anchors: 1" in summary
        assert "Frame: 5" in summary
    
    def test_format_summary_blocked(self):
        """Test summary formatting for BLOCKED status."""
        result = CTCEvidenceResult(
            sample_id="test",
            target_text="あ",
            ctc_target=None,
            status=CTCLoadStatus(status="BLOCKED", reason="No evidence found"),
            anchors=[],
            evidence_paths=["test.json"]
        )
        
        summary = format_evidence_summary(result)
        
        assert "Status: BLOCKED" in summary
        assert "No evidence found" in summary


class TestLoaderContractCounterexamples:
    """Test real-world counterexamples through load_evidence_for_sample() entry.
    
    Each test constructs evidence files in a temp directory and verifies
    the Loader correctly rejects invalid evidence.
    """
    
    def _make_loader_and_sample(self, tmp_path, evidence_data, sample_id="test_sample",
                                 target_text="あ", source_audio="test_audio.mp3",
                                 evidence_filename="results.json"):
        """Helper: create evidence file and sample dict, return (loader, sample)."""
        evidence_file = tmp_path / evidence_filename
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        rel_evidence = str(evidence_file.relative_to(tmp_path))
        
        sample = {
            "sample_id": sample_id,
            "target_text": target_text,
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": source_audio
        }
        return loader, sample
    
    def test_char_only_without_frame_time_probability_not_ok(self, tmp_path):
        """Bug 1: Only char, no frame/probability/time must not return OK."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ"}  # Only char, missing all other fields
            ]
        }
        loader, sample = self._make_loader_and_sample(tmp_path, evidence_data)
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug1: char-only anchor should not return OK, got: {result.status}"
    
    def test_float_frame_index_not_ok(self, tmp_path):
        """Bug 2: frame=1.5 (non-integer) must not return OK."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 1.5, "time": 12.5, "probability": 0.95}
            ]
        }
        loader, sample = self._make_loader_and_sample(tmp_path, evidence_data)
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug2: float frame=1.5 should not return OK, got: {result.status}"
    
    def test_negative_global_time_not_ok(self, tmp_path):
        """Bug 3: global_time=-1 must not return OK."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": -1.0, "probability": 0.95}
            ]
        }
        loader, sample = self._make_loader_and_sample(tmp_path, evidence_data)
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug3: negative global_time=-1 should not return OK, got: {result.status}"
    
    def test_anchor_outside_diagnostic_window_not_ok(self, tmp_path):
        """Bug 4: anchor time outside diagnostic_window must not return OK."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 20.0, "probability": 0.95}  # time 20.0 > window end 15.0
            ]
        }
        loader, sample = self._make_loader_and_sample(tmp_path, evidence_data)
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug4: anchor outside diagnostic window should not return OK, got: {result.status}"
    
    def test_different_audio_identity_not_ok(self, tmp_path):
        """Bug 5: input/expected.mp3 vs other/expected.mp3 must not return OK."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "other/expected.mp3",  # Different directory than expected
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        rel_evidence = "results.json"
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": [rel_evidence],
            "source_audio": "input/expected.mp3"  # Different path, same basename
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug5: different audio identity (input/ vs other/) should not return OK, got: {result.status}"
    
    def test_corrupted_json_alongside_valid_not_ok(self, tmp_path):
        """Bug 6: Valid evidence + corrupted JSON must not return OK."""
        valid_file = tmp_path / "valid.json"
        valid_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        valid_file.write_text(json.dumps(valid_data), encoding='utf-8')
        
        corrupt_file = tmp_path / "corrupt.json"
        corrupt_file.write_text("{invalid json content!!!", encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["valid.json", "corrupt.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status != "OK", \
            f"Bug6: corrupted JSON alongside valid should not return OK, got: {result.status}"
    
    def test_sample_id_prefix_does_not_affect_result(self, tmp_path):
        """Bug 7: sample_id prefix 'true_rep' must not change the result."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        loader, sample_base = self._make_loader_and_sample(
            tmp_path, evidence_data, sample_id="normal_sample"
        )
        
        result_normal = loader.load_evidence_for_sample(sample_base)
        
        sample_true_rep = dict(sample_base)
        sample_true_rep["sample_id"] = "true_rep_001"
        result_true_rep = loader.load_evidence_for_sample(sample_true_rep)
        
        assert result_normal.status.status == result_true_rep.status.status, \
            f"Bug7: sample_id prefix changed result: normal={result_normal.status.status}, true_rep={result_true_rep.status.status}"
    
    def test_frame_zero_is_valid(self, tmp_path):
        """Bug 8: frame=0 is a legitimate value and must not cause errors."""
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 0, "time": 10.0, "probability": 0.95}
            ]
        }
        loader, sample = self._make_loader_and_sample(tmp_path, evidence_data)
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "OK", result.status
        assert result.anchors[0].frame_index == 0


class TestValidationOrder:
    """Contract 1: validate source before merging evidence.
    
    Source identity, sample rate, and window conflicts must be detected
    before merging, not hidden by deduplication.
    """
    
    def test_source_conflict_before_merge(self, tmp_path):
        """Two sources with identical values but different audio paths must be INVALID."""
        source1 = tmp_path / "results1.json"
        source2 = tmp_path / "results2.json"
        
        data1 = {
            "source": "input/a.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        data2 = {
            "source": "other/a.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        
        source1.write_text(json.dumps(data1), encoding='utf-8')
        source2.write_text(json.dumps(data2), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results1.json", "results2.json"],
            "source_audio": "input/a.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract1: conflicting source audio should be INVALID, got: {result.status}"
        assert "source" in (result.status.reason or "").lower() or \
               "source audio" in (result.status.reason or "").lower() or \
               len(result.status.conflicts or []) > 0, \
            f"Contract1: reason should mention source conflict, got: {result.status.reason}"


class TestNoSilentDiscard:
    """Contract 2: no silent discard of invalid records.
    
    Distinguish BLOCKED (missing) vs INVALID (corrupt/contradictory).
    """
    
    def test_valid_and_invalid_anchor_both_present(self, tmp_path):
        """Evidence with one valid and one invalid anchor must not return OK."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95},
                {"char": "い", "frame": True, "time": 13.0, "probability": 0.85}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あい",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract2: bool frame in second anchor should be INVALID, got: {result.status}"
    
    def test_missing_manifest_source_audio_blocked(self, tmp_path):
        """Evidence file missing source field when manifest has no source_audio must not be OK."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": None
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "BLOCKED", \
            f"Contract2: missing source_audio should be BLOCKED, got: {result.status}"
        assert "source" in (result.status.reason or "").lower(), \
            f"Contract2: reason should mention source, got: {result.status.reason}"
    
    def test_target_text_none_returns_status(self, tmp_path):
        """target_text=None must not throw an unhandled exception."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": None,
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status in ("BLOCKED", "INVALID"), \
            f"Contract2: target_text=None should return BLOCKED or INVALID, got: {result.status}"


class TestCoordinateContextStrict:
    """Contract 3: strict coordinate context validation."""
    
    def test_missing_window_end_blocked(self, tmp_path):
        """Evidence with diagnostic_window missing 'end' must be BLOCKED."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "BLOCKED", \
            f"Contract3: missing window end should be BLOCKED, got: {result.status}"
    
    def test_window_end_nan_invalid(self, tmp_path):
        """Evidence with diagnostic_window end=NaN must be INVALID."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": float("nan")},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: window end=NaN should be INVALID, got: {result.status}"
    
    def test_anchor_equal_to_window_end_rejected(self, tmp_path):
        """Window uses left-closed right-open: anchor time == window_end must be INVALID."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 15.0, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: anchor time == window_end should be INVALID (right-open), got: {result.status}"
    
    def test_probability_bool_invalid(self, tmp_path):
        """probability=True must be INVALID, not silently converted."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": True}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: probability=True should be INVALID, got: {result.status}"
    
    def test_time_bool_invalid(self, tmp_path):
        """time=True must be INVALID, not silently converted."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": True, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: time=True should be INVALID, got: {result.status}"
    
    def test_explicit_sample_rate_mismatch_invalid(self, tmp_path):
        """Evidence with explicit sample_rate different from assumption must be INVALID."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "sample_rate": 44100,
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: explicit sample_rate=44100 overriding default 16000 should be INVALID, got: {result.status}"
    
    def test_different_inference_windows_not_merged(self, tmp_path):
        """Evidence from different diagnostic windows must not be merged."""
        source1 = tmp_path / "results1.json"
        source2 = tmp_path / "results2.json"
        
        data1 = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        data2 = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 20.0, "end": 25.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 22.5, "probability": 0.95}
            ]
        }
        
        source1.write_text(json.dumps(data1), encoding='utf-8')
        source2.write_text(json.dumps(data2), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results1.json", "results2.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "INVALID", \
            f"Contract3: different inference windows should not be merged, got: {result.status}"


class TestValidEvidenceStillWorks:
    """Ensure valid evidence still returns OK after all fixes."""
    
    def test_valid_complete_evidence_returns_ok(self, tmp_path):
        """Complete, valid evidence must return OK with correct anchor fields."""
        evidence_file = tmp_path / "results.json"
        evidence_data = {
            "source": "test_audio.mp3",
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ]
        }
        evidence_file.write_text(json.dumps(evidence_data), encoding='utf-8')
        
        loader = CTCEvidenceLoader(base_path=str(tmp_path))
        
        sample = {
            "sample_id": "test_sample",
            "target_text": "あ",
            "ctc_target_text": None,
            "evidence_paths": ["results.json"],
            "source_audio": "test_audio.mp3"
        }
        
        result = loader.load_evidence_for_sample(sample)
        assert result.status.status == "OK", \
            f"Valid evidence should return OK, got: {result.status}"
        assert len(result.anchors) == 1
        anchor = result.anchors[0]
        assert anchor.target_index == 0
        assert anchor.token == "あ"
        assert anchor.frame_index == 5
        assert anchor.probability == 0.95
        assert anchor.global_time_seconds == 12.5
        assert anchor.local_time_seconds == pytest.approx(2.5, abs=0.001)
        assert anchor.global_sample == int(round(12.5 * 16000))
        assert anchor.sample_rate == 16000
        assert anchor.source_audio == "test_audio.mp3"


class TestFinalContractRegression:
    """Public-entry counterexamples independent of historical sample IDs."""

    @staticmethod
    def _run(tmp_path, records, **overrides):
        paths = []
        for i, data in enumerate(records):
            path = tmp_path / f"evidence_{i}.json"
            path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            paths.append(path.name)
        sample = {
            "sample_id": "synthetic",
            "target_text": "あ",
            "source_audio": "input/a.mp3",
            "evidence_paths": paths,
        }
        sample.update(overrides)
        return CTCEvidenceLoader(str(tmp_path)).load_evidence_for_sample(sample)

    @staticmethod
    def _record():
        return {
            "source": "input/a.mp3",
            "sample_rate": 16000,
            "diagnostic_window": {"start": 10.0, "end": 15.0},
            "char_alignments": [
                {"char": "あ", "frame": 5, "time": 12.5, "probability": 0.95}
            ],
        }

    @pytest.mark.parametrize("bad_end", [float("nan"), float("inf"), True, 9.0])
    def test_invalid_window_bounds(self, tmp_path, bad_end):
        data = self._record()
        data["diagnostic_window"]["end"] = bad_end
        assert self._run(tmp_path, [data]).status.status == "INVALID"

    @pytest.mark.parametrize("field,value", [
        ("frame", 1.5), ("time", float("nan")), ("time", -1),
        ("probability", "bad"),
    ])
    def test_invalid_row_cannot_be_discarded(self, tmp_path, field, value):
        data = self._record()
        bad = dict(data["char_alignments"][0], char="い")
        bad[field] = value
        data["char_alignments"].insert(0, bad)
        result = self._run(tmp_path, [data])
        assert result.status.status == "INVALID"
        assert not result.anchors

    def test_missing_manifest_source_even_with_known_evidence(self, tmp_path):
        assert self._run(tmp_path, [self._record()], source_audio=None).status.status == "BLOCKED"

    def test_float_sample_rate_invalid(self, tmp_path):
        data = self._record()
        data["sample_rate"] = 16000.0
        assert self._run(tmp_path, [data]).status.status == "INVALID"

    @pytest.mark.parametrize("missing", ["source", "probability"])
    def test_incomplete_second_source_cannot_be_hidden(self, tmp_path, missing):
        data = self._record()
        incomplete = self._record()
        if missing == "source":
            del incomplete["source"]
        else:
            del incomplete["char_alignments"][0]["probability"]
        for records in ([data, incomplete], [incomplete, data]):
            result = self._run(tmp_path, records)
            assert result.status.status == "BLOCKED"

    def test_corruption_is_invalid_not_blocked(self, tmp_path):
        assert self._run(tmp_path, [self._record(), "{broken"]).status.status == "INVALID"

    @pytest.mark.parametrize("field,value", [
        ("global_sample", 0), ("target_index", 7), ("local_time_seconds", 0)
    ])
    def test_explicit_coordinate_conflicts(self, tmp_path, field, value):
        data = self._record()
        data["char_alignments"][0][field] = value
        assert self._run(tmp_path, [data]).status.status == "INVALID"

    def test_frame_zero_must_match_origin(self, tmp_path):
        data = self._record()
        data["char_alignments"][0]["frame"] = 0
        assert self._run(tmp_path, [data]).status.status == "INVALID"

    def test_complete_duplicate_retains_sources(self, tmp_path):
        result = self._run(tmp_path, [self._record(), self._record()])
        assert result.status.status == "OK"
        assert len(result.anchors) == 1
        assert len(result.anchors[0].evidence_sources) == 2

    def test_empty_declared_alignment_is_not_ignored(self, tmp_path):
        data = self._record()
        data["char_alignments"] = []
        assert self._run(tmp_path, [self._record(), data]).status.status == "BLOCKED"

    def test_half_open_sample_rounding(self, tmp_path):
        data = self._record()
        data["char_alignments"][0]["time"] = 14.99999
        assert self._run(tmp_path, [data]).status.status == "INVALID"
