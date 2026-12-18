#!/usr/bin/env python3
"""Extract boundary candidates for bare noun topic merging investigation."""

import json
import csv
from pathlib import Path
from typing import Any, Dict, List, Tuple
from dataclasses import dataclass, asdict
from collections import defaultdict


@dataclass
class BoundaryCandidate:
    """A boundary candidate between two adjacent segments."""
    recording: str
    artifact_path: str
    left_segment_position: int
    right_segment_position: int
    left_text: str
    right_text: str
    left_end_seconds: float
    right_start_seconds: float
    alignment_gap_seconds: float
    left_morpheme_analysis: Dict[str, Any]
    right_morpheme_analysis: Dict[str, Any]
    existing_merge_score: Dict[str, Any]
    evidence: Dict[str, Any]
    numeric_label_direction: str
    manual_annotation_status: str
    
    # Tier classification
    tier_all_boundaries: bool
    tier_noun_ending_left: bool
    tier_within_merge_gap: bool
    tier_structural_label: bool
    tier_non_label: bool


def load_segment_artifact(artifact_path: Path) -> Dict[str, Any]:
    """Load a segment artifact JSON file."""
    with open(artifact_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def extract_words_from_sentence(sentence: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract words from a sentence, returning empty list if words are missing."""
    words = sentence.get('words', [])
    if not words:
        return []
    return words


def is_noun_ending(text: str) -> bool:
    """Check if text ends with a noun-like pattern (coarse filter).
    
    This is a coarse filter for candidate collection only, not a production rule.
    Checks if the text ends with patterns typical of noun phrases.
    """
    import re
    
    # Remove punctuation for analysis
    text_clean = re.sub(r'[。、！？…]\s*$', '', text.strip())
    
    # Noun ending patterns:
    # 1. Ends with の (noun modifier)
    # 2. Ends with ん (common noun ending)
    # 3. Ends with specific noun patterns (さん, たち, etc.)
    # 4. Doesn't end with verb conjugations
    
    # Check for common noun endings
    noun_endings = [
        r'の$',  # の (noun particle)
        r'ん$',  # ん (common noun ending)
        r'さん$',  # さん (honorific)
        r'たち$',  # たち (plural)
        r'たび$',  # たび (time)
        r'かた$',  # かた (person)
        r'もう$',  # もう (more)
    ]
    
    for pattern in noun_endings:
        if re.search(pattern, text_clean):
            return True
    
    # Check if it's a short phrase without verb endings
    # This is a heuristic: if it's short and doesn't end with common verb endings
    # it might be a noun phrase
    verb_endings = [
        r'る$',  # る (verb)
        r'す$',  # す (verb)
        r'う$',  # う (verb)
        r'つ$',  # つ (verb)
        r'ぬ$',  # ぬ (verb)
        r'ぶ$',  # ぶ (verb)
        r'く$',  # く (verb)
        r'ぐ$',  # ぐ (verb)
        r'む$',  # む (verb)
        r'た$',  # た (past tense)
        r'だ$',  # だ (copula)
        r'です$',  # です (polite copula)
        r'ます$',  # ます (polite)
    ]
    
    for pattern in verb_endings:
        if re.search(pattern, text_clean):
            return False
    
    # If it's short (less than 15 chars) and doesn't end with verbs, it might be a noun
    if len(text_clean) < 15:
        return True
    
    return False


def has_numeric_label(text: str) -> bool:
    """Check if text contains numeric label patterns.
    
    Must distinguish between actual exam labels and ordinary numbers.
    """
    # Numeric label patterns: 第X番, 第X題, etc.
    # But NOT ordinary nouns containing numbers
    import re
    
    # Common exam label patterns
    label_patterns = [
        r'第[一二三四五六七八九十0-9]+番',
        r'問題[一二三四五六七八九十0-9]+',
    ]
    
    for pattern in label_patterns:
        if re.search(pattern, text):
            return True
    
    return False


def extract_boundary_candidates(artifact_path: Path, recording: str) -> List[BoundaryCandidate]:
    """Extract all boundary candidates from a segment artifact."""
    artifact = load_segment_artifact(artifact_path)
    segments = artifact.get('context', {}).get('document', {}).get('segments', [])
    
    if not segments:
        return []
    
    candidates = []
    
    # Traverse all adjacent segment boundaries
    for i in range(len(segments) - 1):
        left_seg = segments[i]
        right_seg = segments[i + 1]
        
        left_position = left_seg.get('position')
        right_position = right_seg.get('position')
        
        # Extract sentences from segments
        left_sentences = left_seg.get('sentences', [])
        right_sentences = right_seg.get('sentences', [])
        
        if not left_sentences or not right_sentences:
            continue
        
        # Use the last sentence of left segment and first sentence of right segment
        left_sent = left_sentences[-1]
        right_sent = right_sentences[0]
        
        left_text = left_sent.get('text', '')
        right_text = right_sent.get('text', '')
        
        # Extract time information
        left_time = left_sent.get('time_range', {})
        right_time = right_sent.get('time_range', {})
        
        left_end = left_time.get('end_seconds', 0.0)
        right_start = right_time.get('start_seconds', 0.0)
        
        # Calculate alignment gap
        alignment_gap = right_start - left_end
        
        # Extract words for morpheme analysis
        left_words = extract_words_from_sentence(left_sent)
        right_words = extract_words_from_sentence(right_sent)
        
        # Morpheme analysis (simplified for now)
        left_morpheme = {
            'word_count': len(left_words),
            'has_words': len(left_words) > 0,
        }
        right_morpheme = {
            'word_count': len(right_words),
            'has_words': len(right_words) > 0,
        }
        
        # Existing merge score and evidence (if available)
        existing_merge_score = {}
        evidence = {}
        
        # Determine numeric label direction
        left_has_label = has_numeric_label(left_text)
        right_has_label = has_numeric_label(right_text)
        
        if left_has_label and right_has_label:
            numeric_label_direction = 'both'
        elif left_has_label:
            numeric_label_direction = 'left'
        elif right_has_label:
            numeric_label_direction = 'right'
        else:
            numeric_label_direction = 'none'
        
        # Manual annotation status - default to unknown
        manual_annotation_status = 'unknown'
        
        # Tier classification
        tier_all_boundaries = True
        
        # Coarse filter: noun ending on left
        tier_noun_ending_left = is_noun_ending(left_text)
        
        # Within merge gap range (using existing thresholds if available)
        # For now, use a simple range check
        tier_within_merge_gap = 0.1 <= alignment_gap <= 2.0
        
        # Structural label boundary
        tier_structural_label = left_has_label or right_has_label
        
        # Non-label candidate
        tier_non_label = not left_has_label and not right_has_label
        
        candidate = BoundaryCandidate(
            recording=recording,
            artifact_path=str(artifact_path),
            left_segment_position=left_position,
            right_segment_position=right_position,
            left_text=left_text,
            right_text=right_text,
            left_end_seconds=left_end,
            right_start_seconds=right_start,
            alignment_gap_seconds=alignment_gap,
            left_morpheme_analysis=left_morpheme,
            right_morpheme_analysis=right_morpheme,
            existing_merge_score=existing_merge_score,
            evidence=evidence,
            numeric_label_direction=numeric_label_direction,
            manual_annotation_status=manual_annotation_status,
            tier_all_boundaries=tier_all_boundaries,
            tier_noun_ending_left=tier_noun_ending_left,
            tier_within_merge_gap=tier_within_merge_gap,
            tier_structural_label=tier_structural_label,
            tier_non_label=tier_non_label,
        )
        
        candidates.append(candidate)
    
    return candidates


def find_artifact_for_recording(recording: str, base_output_dir: Path) -> Tuple[Path | None, str]:
    """Find the 04d artifact for a recording.
    
    Returns: (artifact_path, selection_reason)
    """
    # Use absolute path to avoid relative path issues
    project_root = Path(__file__).parent.parent.parent
    output_dir = project_root / 'output'
    
    # Primary run: 20261113_105032_585579 covers all 32 recordings
    primary_run = output_dir / 'jlpt-n2' / '.work' / '20261113_105032_585579' / recording / '04d_transcript_omission_shadow.json'
    
    if primary_run.exists():
        return primary_run, 'primary_complete_run'
    
    # Fallback: search for any 04d artifact
    # This is a fallback for cases where the primary run doesn't have the recording
    search_patterns = [
        output_dir / 'jlpt-n2' / '.work' / '*' / recording / '04d_transcript_omission_shadow.json',
        output_dir / 'jlpt-n2-selected' / '.work' / '*' / recording / '04d_transcript_omission_shadow.json',
        output_dir / 'jlpt-n2-202512' / '.work' / '*' / recording / '04d_transcript_omission_shadow.json',
        output_dir / 'jlpt-n2-2025-12' / '.work' / '*' / recording / '04d_transcript_omission_shadow.json',
    ]
    
    for pattern in search_patterns:
        matches = list(pattern.parent.glob('*') / recording / pattern.name)
        if matches:
            # Use the first match, but could be improved to select latest
            return matches[0], 'fallback_search'
    
    return None, 'not_found'


def check_known_cases(candidates: List[BoundaryCandidate]) -> Dict[str, Any]:
    """Check for known boundary cases."""
    known_cases = {
        '週末の旅行｜バスが遅れて……': {
            'left': '週末の旅行', 
            'right': 'バスが遅れて',
            'notes': 'Exact match expected'
        },
        '林さん｜担当してるゲームの開発': {
            'left': '林さん', 
            'right': '担当してるゲームの開発',
            'notes': 'Exact match expected'
        },
        '担当してるゲームの開発｜スケジュール通り進んでいますか': {
            'left': '担当してるゲームの開発', 
            'right': 'スケジュール通り進んでいますか',
            'notes': 'Exact match expected'
        },
        '小野さん小野さんの卒業論文の締め切り｜来週って言ってたよねなんとかなりそう': {
            'left': '小野さん小野さんの卒業論文の締め切り',
            'right': '来週って言ってたよねなんとかなりそう',
            'notes': 'Original text had repeated "小野さん小野さん", cleaned to "小野さん" in 04b stage. '
                     'Check for "小野さんの卒業論文の締め切り" instead.',
            'left_alternative': '小野さんの卒業論文の締め切り'
        },
    }
    
    results = {}
    
    for case_name, case_def in known_cases.items():
        found = False
        found_candidates = []
        
        # Try exact match first
        left_pattern = case_def['left']
        right_pattern = case_def['right']
        
        for candidate in candidates:
            if (left_pattern in candidate.left_text and 
                right_pattern in candidate.right_text):
                found = True
                found_candidates.append({
                    'recording': candidate.recording,
                    'left_text': candidate.left_text,
                    'right_text': candidate.right_text,
                    'left_segment_position': candidate.left_segment_position,
                    'right_segment_position': candidate.right_segment_position,
                    'match_type': 'exact'
                })
        
        # If not found and has alternative, try alternative
        if not found and 'left_alternative' in case_def:
            left_alt = case_def['left_alternative']
            for candidate in candidates:
                if (left_alt in candidate.left_text and 
                    right_pattern in candidate.right_text):
                    found = True
                    found_candidates.append({
                        'recording': candidate.recording,
                        'left_text': candidate.left_text,
                        'right_text': candidate.right_text,
                        'left_segment_position': candidate.left_segment_position,
                        'right_segment_position': candidate.right_segment_position,
                        'match_type': 'alternative'
                    })
        
        results[case_name] = {
            'found': found,
            'match_count': len(found_candidates),
            'matches': found_candidates,
            'notes': case_def.get('notes', '')
        }
    
    return results


def main():
    """Main extraction function."""
    base_output_dir = Path('./output')
    
    # Define all 32 recordings
    recordings = [
        '2010年07月N2听力', '2010年12月N2听力',
        '2011年07月N2听力', '2011年12月N2听力',
        '2012年07月N2听力', '2012年12月N2听力',
        '2013年07月N2听力', '2013年12月N2听力',
        '2014年07月N2听力', '2014年12月N2听力',
        '2015年07月N2听力', '2015年12月N2听力',
        '2016年07月N2听力', '2016年12月N2听力',
        '2017年07月N2听力', '2017年12月N2听力',
        '2018年07月N2听力', '2018年12月N2听力',
        '2019年07月N2听力', '2019年12月N2听力',
        '2020年12月N2听力',
        '2021年07月N2听力', '2021年12月N2听力',
        '2022年07月N2听力', '2022年12月N2听力',
        '2023年07月N2听力', '2023年12月N2听力',
        '2024年07月N2听力', '2024年12月N2听力',
        '2025年07月N2听力', '2025年12月N2听力',
        '2026年07月N2听力',
    ]
    
    # Track artifacts and missing recordings
    artifact_mapping = {}
    missing_recordings = []
    all_candidates = []
    
    print("=== Finding artifacts for all recordings ===")
    for recording in recordings:
        artifact_path, selection_reason = find_artifact_for_recording(recording, base_output_dir)
        
        if artifact_path:
            artifact_mapping[recording] = {
                'path': str(artifact_path),
                'selection_reason': selection_reason,
            }
            print(f"✓ {recording}: {selection_reason}")
        else:
            missing_recordings.append(recording)
            print(f"✗ {recording}: NOT FOUND")
    
    print(f"\n=== Artifact summary ===")
    print(f"Total recordings: {len(recordings)}")
    print(f"With artifacts: {len(artifact_mapping)}")
    print(f"Missing artifacts: {len(missing_recordings)}")
    
    if missing_recordings:
        print("\nMissing recordings:")
        for rec in missing_recordings:
            print(f"  - {rec}")
    
    print("\n=== Extracting boundary candidates ===")
    for recording, info in artifact_mapping.items():
        artifact_path = Path(info['path'])
        
        try:
            candidates = extract_boundary_candidates(artifact_path, recording)
            all_candidates.extend(candidates)
            print(f"✓ {recording}: {len(candidates)} boundaries extracted")
        except Exception as e:
            print(f"✗ {recording}: ERROR - {e}")
    
    print(f"\n=== Extraction complete ===")
    print(f"Total boundary candidates: {len(all_candidates)}")
    
    # Save to CSV
    output_dir = Path('./experiments/boundary-candidate-extraction-20251211')
    output_dir.mkdir(parents=True, exist_ok=True)
    
    csv_path = output_dir / 'boundary_candidates.csv'
    
    if all_candidates:
        fieldnames = list(asdict(all_candidates[0]).keys())
        
        with open(csv_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for candidate in all_candidates:
                row = asdict(candidate)
                # Convert dicts to JSON strings for CSV
                row['left_morpheme_analysis'] = json.dumps(row['left_morpheme_analysis'])
                row['right_morpheme_analysis'] = json.dumps(row['right_morpheme_analysis'])
                row['existing_merge_score'] = json.dumps(row['existing_merge_score'])
                row['evidence'] = json.dumps(row['evidence'])
                writer.writerow(row)
        
        print(f"\n✓ Saved CSV: {csv_path}")
    
    # Save to JSON
    json_path = output_dir / 'boundary_candidates.json'
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump({
            'artifact_mapping': artifact_mapping,
            'missing_recordings': missing_recordings,
            'total_candidates': len(all_candidates),
            'candidates': [asdict(c) for c in all_candidates],
        }, f, ensure_ascii=False, indent=2)
    
    print(f"✓ Saved JSON: {json_path}")
    
    # Statistics
    print("\n=== Statistics ===")
    
    # Count by tier
    tier_counts = {
        'all_boundaries': sum(1 for c in all_candidates if c.tier_all_boundaries),
        'noun_ending_left': sum(1 for c in all_candidates if c.tier_noun_ending_left),
        'within_merge_gap': sum(1 for c in all_candidates if c.tier_within_merge_gap),
        'structural_label': sum(1 for c in all_candidates if c.tier_structural_label),
        'non_label': sum(1 for c in all_candidates if c.tier_non_label),
    }
    
    print("\nTier counts:")
    for tier, count in tier_counts.items():
        print(f"  {tier}: {count}")
    
    # Numeric label statistics
    label_stats = defaultdict(int)
    for candidate in all_candidates:
        label_stats[candidate.numeric_label_direction] += 1
    
    print("\nNumeric label direction:")
    for direction, count in sorted(label_stats.items()):
        print(f"  {direction}: {count}")
    
    # Check known cases
    print("\n=== Known cases check ===")
    known_case_results = check_known_cases(all_candidates)
    
    for case_name, result in known_case_results.items():
        status = "✓ FOUND" if result['found'] else "✗ NOT FOUND"
        print(f"{status}: {case_name}")
        if result['found']:
            print(f"  Match count: {result['match_count']}")
    
    # Save known cases report
    known_cases_path = output_dir / 'known_cases_report.json'
    with open(known_cases_path, 'w', encoding='utf-8') as f:
        json.dump(known_case_results, f, ensure_ascii=False, indent=2)
    
    print(f"\n✓ Saved known cases report: {known_cases_path}")
    
    # Save summary
    summary_path = output_dir / 'extraction_summary.json'
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump({
            'total_recordings': len(recordings),
            'recordings_with_artifacts': len(artifact_mapping),
            'missing_recordings': missing_recordings,
            'total_candidates': len(all_candidates),
            'tier_counts': tier_counts,
            'numeric_label_stats': dict(label_stats),
            'known_cases_found': sum(1 for r in known_case_results.values() if r['found']),
            'artifact_mapping': artifact_mapping,
        }, f, ensure_ascii=False, indent=2)
    
    print(f"✓ Saved summary: {summary_path}")
    
    print("\n=== Extraction complete ===")


if __name__ == '__main__':
    main()
