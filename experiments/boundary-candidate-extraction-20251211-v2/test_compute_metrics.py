#!/usr/bin/env python3
"""Test compute_metrics() with real function calls and edge cases."""

import sys
from evaluate_annotations import compute_metrics

def test_null_corrected_text():
    """Test: corrected_left_text and corrected_right_text are null."""
    print("Test 1: null corrected text")
    annotations = [
        {
            'stable_id': 'test_1',
            'sample_status': 'valid',
            'boundary_decision': 'move_boundary',
            'corrected_left_text': None,
            'corrected_right_text': None,
            'speaker_decision': 'same_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['boundary_evaluable_samples'] == 0, \
        f"Expected 0 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    assert metrics['speaker_evaluable_samples'] == 1, \
        f"Expected 1 speaker evaluable, got {metrics['speaker_evaluable_samples']}"
    print("  PASS: null corrected text excluded from boundary evaluation")

def test_empty_string_corrected_text():
    """Test: corrected_left_text and corrected_right_text are empty strings."""
    print("Test 2: empty string corrected text")
    annotations = [
        {
            'stable_id': 'test_2',
            'sample_status': 'valid',
            'boundary_decision': 'move_boundary',
            'corrected_left_text': '',
            'corrected_right_text': '',
            'speaker_decision': 'same_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['boundary_evaluable_samples'] == 0, \
        f"Expected 0 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    print("  PASS: empty string corrected text excluded from boundary evaluation")

def test_move_boundary_one_side_only():
    """Test: move_boundary with only one side filled."""
    print("Test 3: move_boundary with only one side filled")
    annotations = [
        {
            'stable_id': 'test_3a',
            'sample_status': 'valid',
            'boundary_decision': 'move_boundary',
            'corrected_left_text': 'Left text',
            'corrected_right_text': '',
            'speaker_decision': 'same_speaker',
        },
        {
            'stable_id': 'test_3b',
            'sample_status': 'valid',
            'boundary_decision': 'move_boundary',
            'corrected_left_text': '',
            'corrected_right_text': 'Right text',
            'speaker_decision': 'different_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['boundary_evaluable_samples'] == 0, \
        f"Expected 0 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    assert metrics['speaker_evaluable_samples'] == 2, \
        f"Expected 2 speaker evaluable, got {metrics['speaker_evaluable_samples']}"
    print("  PASS: move_boundary with incomplete text excluded from boundary evaluation")

def test_resegment_no_valid_sentences():
    """Test: resegment with null, empty array, empty strings, or whitespace-only sentences."""
    print("Test 4: resegment with no valid sentences")
    annotations = [
        {
            'stable_id': 'test_4a',
            'sample_status': 'valid',
            'boundary_decision': 'resegment',
            'corrected_sentences': None,
            'speaker_decision': 'same_speaker',
        },
        {
            'stable_id': 'test_4b',
            'sample_status': 'valid',
            'boundary_decision': 'resegment',
            'corrected_sentences': [],
            'speaker_decision': 'same_speaker',
        },
        {
            'stable_id': 'test_4c',
            'sample_status': 'valid',
            'boundary_decision': 'resegment',
            'corrected_sentences': ['', '  ', '\t'],
            'speaker_decision': 'same_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['boundary_evaluable_samples'] == 0, \
        f"Expected 0 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    assert metrics['speaker_evaluable_samples'] == 3, \
        f"Expected 3 speaker evaluable, got {metrics['speaker_evaluable_samples']}"
    print("  PASS: resegment with invalid sentences excluded from boundary evaluation")

def test_anomalous_sample_with_valid_boundary_label():
    """Test: anomalous sample (invalid status) with valid boundary label."""
    print("Test 5: anomalous sample with valid boundary label")
    annotations = [
        {
            'stable_id': 'test_5',
            'sample_status': 'invalid',
            'error_types': ['wrong_boundary'],
            'boundary_decision': 'keep',
            'speaker_decision': 'different_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['invalid_samples'] == 1, \
        f"Expected 1 invalid sample, got {metrics['invalid_samples']}"
    assert metrics['boundary_evaluable_samples'] == 1, \
        f"Expected 1 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    assert metrics['speaker_evaluable_samples'] == 1, \
        f"Expected 1 speaker evaluable, got {metrics['speaker_evaluable_samples']}"
    assert metrics['boundary_decision_counts']['keep'] == 1, \
        f"Expected keep count 1, got {metrics['boundary_decision_counts']}"
    print("  PASS: anomalous sample with valid boundary label participates in evaluation")

def test_dimensions_independent():
    """Test: boundary and speaker dimensions are independently evaluated."""
    print("Test 6: dimensions independent evaluation")
    annotations = [
        {
            'stable_id': 'test_6a',
            'sample_status': 'valid',
            'boundary_decision': 'not_applicable',
            'speaker_decision': 'same_speaker',
        },
        {
            'stable_id': 'test_6b',
            'sample_status': 'valid',
            'boundary_decision': 'merge',
            'speaker_decision': 'not_applicable',
        },
        {
            'stable_id': 'test_6c',
            'sample_status': 'valid',
            'boundary_decision': 'keep',
            'speaker_decision': 'different_speaker',
        }
    ]
    metrics = compute_metrics(annotations)
    assert metrics['boundary_evaluable_samples'] == 2, \
        f"Expected 2 boundary evaluable, got {metrics['boundary_evaluable_samples']}"
    assert metrics['speaker_evaluable_samples'] == 2, \
        f"Expected 2 speaker evaluable, got {metrics['speaker_evaluable_samples']}"
    assert metrics['boundary_decision_counts']['merge'] == 1, \
        f"Expected merge count 1, got {metrics['boundary_decision_counts']}"
    assert metrics['boundary_decision_counts']['keep'] == 1, \
        f"Expected keep count 1, got {metrics['boundary_decision_counts']}"
    assert metrics['speaker_decision_counts']['same_speaker'] == 1, \
        f"Expected same_speaker count 1, got {metrics['speaker_decision_counts']}"
    assert metrics['speaker_decision_counts']['different_speaker'] == 1, \
        f"Expected different_speaker count 1, got {metrics['speaker_decision_counts']}"
    print("  PASS: boundary and speaker dimensions evaluated independently")

def main():
    print("=== compute_metrics() Real Function Tests ===\n")
    
    test_null_corrected_text()
    test_empty_string_corrected_text()
    test_move_boundary_one_side_only()
    test_resegment_no_valid_sentences()
    test_anomalous_sample_with_valid_boundary_label()
    test_dimensions_independent()
    
    print("\n=== All tests passed ===\n")

if __name__ == '__main__':
    main()