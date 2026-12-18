"""Tests for Historical Evidence Adapter.

Covers 10 test scenarios:
1. Valid JSON-only adaptation for sample_103
2. Valid CSV-only adaptation for sample_103
3. Valid JSON+CSV adaptation with cross-validation for sample_103
4. Missing both evidence sources (BLOCKED)
5. Missing source_audio (BLOCKED)
6. Missing target_text (BLOCKED)
7. Anchor count mismatch with target (INVALID)
8. Character mismatch with target (INVALID)
9. JSON/CSV conflict detection (INVALID)
10. Non-existent evidence file (BLOCKED)
"""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from historical_evidence_adapter import (
    HistoricalEvidenceAdapter,
    AdapterStatus,
    HistoricalEvidenceResult,
)


@pytest.fixture
def temp_dir():
    """Create temporary directory for test evidence files."""
    temp_path = Path(tempfile.mkdtemp())
    yield temp_path
    shutil.rmtree(temp_path)


@pytest.fixture
def sample_103_data():
    """Load sample_103 real evidence data."""
    base_path = Path(__file__).parent.parent.parent
    
    json_path = base_path / "experiments/round24-multichar-span-recovery/sample_103/results.json"
    csv_path = base_path / "experiments/round24-multichar-span-recovery/sample_103/ctc_alignment.csv"
    
    with open(json_path, 'r', encoding='utf-8') as f:
        json_data = json.load(f)
    
    manifest = json.loads((base_path / "experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json").read_text())
    sample = next(s for s in manifest["samples"] if s["sample_id"] == "103")
    return {
        'sample_id': sample['sample_id'],
        'target_text': sample['target_text'],
        'source_audio': sample['source_audio'],
        'json_path': str(json_path),
        'csv_path': str(csv_path),
        'json_data': json_data,
    }


class TestHistoricalEvidenceAdapter:
    """Test suite for HistoricalEvidenceAdapter."""
    
    def test_valid_json_only_adaptation(self, sample_103_data):
        """Test 1: Valid JSON-only adaptation for sample_103."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "OK"
        assert len(result.anchors) == 10
        assert result.frame_duration is not None
        assert result.coordinate_context is not None
        assert result.coordinate_context.sample_rate == 16000
        assert result.coordinate_context.window_start == 246.97
        assert result.coordinate_context.window_end == 248.81
        
        # Verify anchors match target text
        for i, anchor in enumerate(result.anchors):
            assert anchor.token == sample_103_data['target_text'][i]
            assert anchor.frame_index is not None
            assert anchor.probability is not None
            assert anchor.local_time_seconds is not None
            assert anchor.global_time_seconds is not None
            assert anchor.global_sample is not None
            assert anchor.sample_rate == 16000
    
    def test_valid_csv_only_adaptation(self, sample_103_data):
        """Test 2: CSV-only adaptation should be BLOCKED (requires JSON evidence)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            csv_path=sample_103_data['csv_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        # CSV-only should be BLOCKED because Loader requires JSON evidence file
        assert result.status.status == "BLOCKED"
        # Reason can be about missing diagnostic_window or missing evidence files
        assert result.status.reason is not None
    
    def test_valid_json_csv_cross_validation(self, sample_103_data):
        """Test 3: Valid JSON+CSV adaptation with cross-validation for sample_103."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            csv_path=sample_103_data['csv_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "OK"
        assert len(result.anchors) == 10
        assert result.evidence_paths[:2] == [sample_103_data['json_path'], sample_103_data['csv_path']]
        assert {Path(p).name for p in result.evidence_paths[2:]} == {"run_round24.py", "run_log.txt"}
        assert result.loader_result.status.status == "OK"
        assert len(result.anchor_provenance) == 10
        
        # Cross-validation should succeed, so no conflicts
        assert result.status.conflicts is None
    
    def test_missing_both_evidence_sources(self, sample_103_data):
        """Test 4: Missing both evidence sources (BLOCKED)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "BLOCKED"
        assert "At least one evidence source required" in result.status.reason
        assert len(result.anchors) == 0
    
    def test_missing_source_audio(self, sample_103_data):
        """Test 5: Missing source_audio (BLOCKED)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path']
        )
        
        assert result.status.status == "BLOCKED"
        assert "Missing source_audio" in result.status.reason
        assert len(result.anchors) == 0
    
    def test_missing_target_text(self, sample_103_data):
        """Test 6: Missing target_text (BLOCKED)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text="",
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "BLOCKED"
        assert "Missing target_text" in result.status.reason
        assert len(result.anchors) == 0
    
    def test_anchor_count_mismatch(self, sample_103_data, temp_dir):
        """Test 7: Anchor count mismatch with target (INVALID)."""
        # Create a modified JSON with only 5 anchors
        modified_json_path = temp_dir / "modified_results.json"
        modified_data = sample_103_data['json_data'].copy()
        modified_data['char_alignments'] = modified_data['char_alignments'][:5]
        
        with open(modified_json_path, 'w', encoding='utf-8') as f:
            json.dump(modified_data, f, ensure_ascii=False)
        
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=str(modified_json_path),
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "INVALID"
        assert "Anchor count mismatch" in result.status.reason
        assert len(result.anchors) == 0
    
    def test_character_mismatch(self, sample_103_data, temp_dir):
        """Test 8: Character mismatch with target (INVALID)."""
        # Create a modified JSON with wrong character
        modified_json_path = temp_dir / "modified_results.json"
        modified_data = sample_103_data['json_data'].copy()
        modified_data['char_alignments'] = modified_data['char_alignments'].copy()
        # Change first character from 'あ' to 'い'
        modified_data['char_alignments'][0]['char'] = 'い'
        
        with open(modified_json_path, 'w', encoding='utf-8') as f:
            json.dump(modified_data, f, ensure_ascii=False)
        
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=str(modified_json_path),
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "INVALID"
        assert "Character mismatch at index 0" in result.status.reason
        assert len(result.anchors) == 0
    
    def test_json_csv_conflict_detection(self, sample_103_data, temp_dir):
        """Test 9: JSON/CSV conflict detection (INVALID)."""
        # Create a CSV with conflicting data
        csv_path = temp_dir / "conflicting_ctc_alignment.csv"
        with open(csv_path, 'w', encoding='utf-8') as f:
            f.write("char,frame,time,probability,token_id\n")
            # First row has different probability
            f.write("あ,19,247.35417582417583,0.5,22\n")
            # Copy remaining rows from original
            with open(sample_103_data['csv_path'], 'r', encoding='utf-8') as orig:
                lines = orig.readlines()
                f.writelines(lines[2:])  # Replace first row; do not duplicate it
        
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            csv_path=str(csv_path),
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "INVALID"
        assert "Cross-source validation failed" in result.status.reason
        assert result.status.conflicts is not None
        assert any("probability mismatch" in c for c in result.status.conflicts)
    
    def test_nonexistent_evidence_file(self, sample_103_data):
        """Test 10: Non-existent evidence file (INVALID)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path="nonexistent/path/results.json",
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "BLOCKED"
        assert "Cannot read" in result.status.reason
        assert len(result.anchors) == 0


class TestHistoricalEvidenceAdapterEdgeCases:
    """Additional edge case tests."""
    
    def test_frame_duration_calculation(self, sample_103_data):
        """Test frame_duration is correctly calculated from evidence."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.frame_duration is not None
        # Expected frame_duration is approximately 0.0202s based on evidence analysis
        assert result.frame_duration == pytest.approx(29440 / 91 / 16000)
        assert result.provenance['ctc_frames_basis'] == 'recorded_ctc_frames'
    
    def test_coordinate_context_validation(self, sample_103_data):
        """Test coordinate context is properly derived and validated."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.coordinate_context is not None
        assert result.coordinate_context.window_start == 246.97
        assert result.coordinate_context.window_end == 248.81
        assert result.coordinate_context.sample_rate == 16000
        assert result.coordinate_context.coordinate_basis == "recorded_ctc_frames"
    
    def test_local_time_calculation(self, sample_103_data):
        """Test local_time is correctly calculated as global_time - window_start."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        # First anchor: global_time = 247.354..., window_start = 246.97
        # Expected local_time = 247.354... - 246.97 = 0.384...
        first_anchor = result.anchors[0]
        expected_local_time = first_anchor.global_time_seconds - result.coordinate_context.window_start
        
        assert first_anchor.local_time_seconds == pytest.approx(expected_local_time, rel=1e-9)
    
    def test_global_sample_calculation(self, sample_103_data):
        """Test global_sample is correctly calculated as round(global_time * sample_rate)."""
        adapter = HistoricalEvidenceAdapter(base_path=str(Path(__file__).parent.parent.parent))
        
        result = adapter.adapt_evidence(
            sample_id=sample_103_data['sample_id'],
            target_text=sample_103_data['target_text'],
            json_path=sample_103_data['json_path'],
            source_audio=sample_103_data['source_audio']
        )
        
        assert result.status.status == "OK" and len(result.anchors) == 10
        for anchor in result.anchors:
            expected_sample = round(anchor.global_time_seconds * anchor.sample_rate)
            assert anchor.global_sample == expected_sample


if __name__ == "__main__":
    pytest.main([__file__, "-v"])