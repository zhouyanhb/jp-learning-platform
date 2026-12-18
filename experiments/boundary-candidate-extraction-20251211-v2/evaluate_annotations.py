#!/usr/bin/env python3
"""Evaluate blind annotation results with anomaly handling support.

Reads exported annotation JSON and computes metrics while properly handling:
- Invalid samples (excluded from boundary/speaker accuracy)
- not_applicable dimensions
- Anomaly statistics for upstream debugging
- Backward compatibility with old format (no error_types)
"""

import json
import sys
from pathlib import Path
from collections import Counter


def load_annotations(json_path):
    """Load exported annotation JSON."""
    with open(json_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def compute_metrics(annotations):
    """Compute evaluation metrics with independent dimension evaluation.
    
    Returns dict with:
    - total_samples: total count
    - valid_samples: samples with sample_status='valid'
    - invalid_samples: samples with sample_status='invalid'
    - uncertain_samples: samples with sample_status='uncertain'
    - unreviewed_samples: samples with sample_status=null
    - error_type_counts: breakdown by error type (independent of dimension evaluation)
    - boundary_evaluable_samples: samples with deterministic boundary labels
    - speaker_evaluable_samples: samples with deterministic speaker labels
    - boundary_decision_counts: distribution of deterministic boundary labels
    - speaker_decision_counts: distribution of deterministic speaker labels
    """
    total = len(annotations)
    
    valid_samples = []
    invalid_samples = []
    uncertain_samples = []
    unreviewed_samples = []
    error_type_counts = Counter()
    
    for ann in annotations:
        sample_status = ann.get('sample_status')
        error_types = ann.get('error_types')
        
        if sample_status == 'valid':
            valid_samples.append(ann)
        elif sample_status == 'invalid':
            invalid_samples.append(ann)
            if error_types and len(error_types) > 0:
                for etype in error_types:
                    error_type_counts[etype] += 1
        elif sample_status == 'uncertain':
            uncertain_samples.append(ann)
        else:
            unreviewed_samples.append(ann)
    
    # Boundary evaluation: independent of speaker dimension
    # Includes samples with deterministic boundary labels (merge, keep, move_boundary, resegment)
    # Excludes: null, uncertain, not_applicable
    # For move_boundary/resegment: requires valid corrected text
    boundary_evaluable = []
    boundary_decision_counts = Counter()
    
    for ann in annotations:
        decision = ann.get('boundary_decision')
        
        if decision in ['merge', 'keep']:
            boundary_evaluable.append(ann)
            boundary_decision_counts[decision] += 1
        elif decision in ['move_boundary', 'resegment']:
            # Check for valid corrected text (null-safe)
            if decision == 'move_boundary':
                left_raw = ann.get('corrected_left_text')
                right_raw = ann.get('corrected_right_text')
                left_text = left_raw.strip() if isinstance(left_raw, str) else ''
                right_text = right_raw.strip() if isinstance(right_raw, str) else ''
                has_valid_text = bool(left_text) and bool(right_text)
            else:  # resegment
                sentences = ann.get('corrected_sentences')
                if isinstance(sentences, list) and len(sentences) > 0:
                    has_valid_text = any(isinstance(s, str) and s.strip() for s in sentences)
                elif isinstance(sentences, str) and sentences.strip():
                    has_valid_text = True
                else:
                    has_valid_text = False
            
            if has_valid_text:
                boundary_evaluable.append(ann)
                boundary_decision_counts[decision] += 1
    
    # Speaker evaluation: independent of boundary dimension
    # Includes samples with deterministic speaker labels (same_speaker, different_speaker)
    # Excludes: null, uncertain, not_applicable
    speaker_evaluable = []
    speaker_decision_counts = Counter()
    
    for ann in annotations:
        decision = ann.get('speaker_decision')
        
        if decision in ['same_speaker', 'different_speaker']:
            speaker_evaluable.append(ann)
            speaker_decision_counts[decision] += 1
    
    return {
        'total_samples': total,
        'valid_samples': len(valid_samples),
        'invalid_samples': len(invalid_samples),
        'uncertain_samples': len(uncertain_samples),
        'unreviewed_samples': len(unreviewed_samples),
        'valid_ratio': len(valid_samples) / total if total > 0 else 0,
        'invalid_ratio': len(invalid_samples) / total if total > 0 else 0,
        'error_type_counts': dict(error_type_counts),
        'boundary_evaluable_samples': len(boundary_evaluable),
        'speaker_evaluable_samples': len(speaker_evaluable),
        'boundary_decision_counts': dict(boundary_decision_counts),
        'speaker_decision_counts': dict(speaker_decision_counts),
    }


def print_metrics(metrics):
    """Pretty-print evaluation metrics."""
    print('\n=== Annotation Evaluation Report ===\n')
    
    print(f"Total samples: {metrics['total_samples']}")
    print(f"Valid samples: {metrics['valid_samples']} ({metrics['valid_ratio']*100:.1f}%)")
    print(f"Invalid samples: {metrics['invalid_samples']} ({metrics['invalid_ratio']*100:.1f}%)")
    print(f"Uncertain samples: {metrics['uncertain_samples']}")
    print(f"Unreviewed samples: {metrics['unreviewed_samples']}")
    
    print('\n--- Anomaly Type Breakdown ---')
    if metrics['error_type_counts']:
        for etype, count in sorted(metrics['error_type_counts'].items()):
            print(f"  {etype}: {count}")
    else:
        print("  No anomalies detected")
    
    print('\n--- Boundary Evaluation ---')
    print(f"Evaluable samples: {metrics['boundary_evaluable_samples']}")
    if metrics['boundary_decision_counts']:
        print('Deterministic boundary labels:')
        for decision, count in sorted(metrics['boundary_decision_counts'].items()):
            print(f"  {decision}: {count}")
    else:
        print("  No deterministic boundary labels")
    
    print('\n--- Speaker Evaluation ---')
    print(f"Evaluable samples: {metrics['speaker_evaluable_samples']}")
    if metrics['speaker_decision_counts']:
        print('Deterministic speaker labels:')
        for decision, count in sorted(metrics['speaker_decision_counts'].items()):
            print(f"  {decision}: {count}")
    else:
        print("  No deterministic speaker labels")
    
    print('\n=== Evaluation Complete ===\n')


def export_anomaly_report(annotations, output_path):
    """Export detailed anomaly report for upstream debugging.
    
    Includes:
    - Original sample data (left/right text, timestamps)
    - Error types identified
    - Human-corrected text (if provided)
    - Notes from annotator
    """
    anomaly_report = []
    
    for ann in annotations:
        error_types = ann.get('error_types')
        if not error_types or len(error_types) == 0:
            continue
        
        anomaly_report.append({
            'stable_id': ann.get('stable_id'),
            'recording': ann.get('recording'),
            'error_types': error_types,
            'corrected_text': ann.get('corrected_text'),
            'notes': ann.get('notes'),
            'boundary_decision': ann.get('boundary_decision'),
            'speaker_decision': ann.get('speaker_decision'),
        })
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(anomaly_report, f, ensure_ascii=False, indent=2)
    
    return len(anomaly_report)


def main():
    if len(sys.argv) < 2:
        print("Usage: evaluate_annotations.py <annotation_export.json> [anomaly_report.json]")
        sys.exit(1)
    
    json_path = Path(sys.argv[1])
    if not json_path.exists():
        print(f"ERROR: File not found: {json_path}")
        sys.exit(1)
    
    print(f"Loading annotations from: {json_path}")
    annotations = load_annotations(json_path)
    
    metrics = compute_metrics(annotations)
    print_metrics(metrics)
    
    if len(sys.argv) > 2:
        anomaly_path = Path(sys.argv[2])
        count = export_anomaly_report(annotations, anomaly_path)
        print(f"Exported anomaly report to: {anomaly_path}")
        print(f"Anomalies in report: {count}")


if __name__ == '__main__':
    main()