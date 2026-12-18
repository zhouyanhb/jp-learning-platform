#!/usr/bin/env python3
"""Screen and analyze noun-ending boundary candidates (score=0, gap<=1.0s)."""

import csv
import json
import re
from pathlib import Path
from collections import defaultdict
from dataclasses import asdict
from typing import Any

DATA_DIR = Path(__file__).parent


def normalize_fullwidth_numbers(text: str) -> str:
    """Convert full-width numbers to half-width."""
    fullwidth = '０１２３４５６７８９'
    halfwidth = '0123456789'
    for fw, hw in zip(fullwidth, halfwidth):
        text = text.replace(fw, hw)
    return text


def is_standalone_numeric_label(text: str) -> tuple[bool, str]:
    """Check if text is a standalone numeric label like '5番', '６番', '第5番', or '問題1'.
    
    Returns (is_label, category) where category is:
    - 'standalone': complete label like '5番', '6番', '第5番', '問題1'
    - 'prefix_in_text': label prefix embedded in longer text like '5番のバスに...'
    - 'ordinary_number': number used in ordinary context like '第3番目の資料'
    - 'not_label': no numeric label pattern
    """
    compact = text.strip().rstrip('。、！？…')
    if not compact:
        return False, 'empty'
    
    # Normalize full-width numbers to half-width
    compact_normalized = normalize_fullwidth_numbers(compact)
    
    # Check for standalone exam labels: ^[0-9]+番$ or ^第[0-9]+番$ or ^問題[0-9]+$
    if re.fullmatch(r'[1-9][0-9]*番', compact_normalized):
        return True, 'standalone'
    if re.fullmatch(r'第[1-9][0-9]*番', compact_normalized):
        return True, 'standalone'
    if re.fullmatch(r'問題[1-9][0-9]*', compact_normalized):
        return True, 'standalone'
    
    # Check for label prefix in longer text
    if re.match(r'^[1-9][0-9]*番[のにをがではともへ]', compact_normalized):
        return True, 'prefix_in_text'
    if re.match(r'^第[1-9][0-9]*番[のにをがではともへ]', compact_normalized):
        return True, 'prefix_in_text'
    if re.match(r'^問題[1-9][0-9]*[で到了]', compact_normalized):
        return True, 'prefix_in_text'
    
    # Check for ordinary number expressions (第N番目, etc.)
    if re.search(r'第[1-9][0-9]*番目', compact_normalized):
        return True, 'ordinary_number'
    if re.search(r'[1-9][0-9]*番[め目線地台組号]', compact_normalized):
        return True, 'ordinary_number'
    
    # No label pattern found
    return False, 'not_label'


def screen_candidates(candidates: list[dict], source: str) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Screen candidates and return (included, excluded, numeric_label_controls, stats).
    
    Returns:
        included: candidates that passed all filters
        excluded: candidates excluded by basic filters (not_noun_ending, gap, score)
        numeric_label_controls: true independent numeric label control set (standalone labels only)
        stats: statistics dictionary
    """
    included = []
    excluded = []
    numeric_label_controls = []
    stats = {
        'source': source,
        'total_input': len(candidates),
        'excluded_not_noun_ending': 0,
        'excluded_gap_out_of_range': 0,
        'excluded_score_not_zero': 0,
        'excluded_numeric_label': 0,
        'included': 0,
        'by_recording': defaultdict(int),
    }
    
    for c in candidates:
        # Record label classification FIRST, before other filters
        is_label_left, label_cat_left = is_standalone_numeric_label(c['left_text'])
        is_label_right, label_cat_right = is_standalone_numeric_label(c['right_text'])
        has_standalone_left = is_label_left and label_cat_left == 'standalone'
        has_standalone_right = is_label_right and label_cat_right == 'standalone'
        
        # Filter 1: left_noun_ending must be True
        if not c['left_noun_ending']:
            stats['excluded_not_noun_ending'] += 1
            excluded.append({**c, 'exclusion_reason': 'not_noun_ending'})
            continue
        
        # Filter 2: 0 <= gap <= 1.0
        gap = c['alignment_gap_seconds']
        if not (0 <= gap <= 1.0):
            stats['excluded_gap_out_of_range'] += 1
            excluded.append({**c, 'exclusion_reason': f'gap_out_of_range:{gap:.3f}'})
            continue
        
        # Filter 3: merge_score must be 0
        if c['merge_score'] != 0:
            stats['excluded_score_not_zero'] += 1
            excluded.append({**c, 'exclusion_reason': f'score_not_zero:{c["merge_score"]}'})
            continue
        
        # Filter 4: exclude if EITHER side is a standalone numeric label (OR logic)
        if has_standalone_left or has_standalone_right:
            stats['excluded_numeric_label'] += 1
            # Add to numeric_label_controls (true control set)
            numeric_label_controls.append({
                **c,
                'label_category_left': label_cat_left,
                'label_category_right': label_cat_right,
                'exclusion_reason': f'numeric_label:L={label_cat_left},R={label_cat_right}'
            })
            excluded.append({
                **c, 
                'exclusion_reason': f'numeric_label:L={label_cat_left},R={label_cat_right}'
            })
            continue
        
        # Keep uncertain label cases (prefix_in_text, ordinary_number) but flag them
        label_flag = ''
        if is_label_left or is_label_right:
            label_flag = f'uncertain_label:L={label_cat_left},R={label_cat_right}'
        
        included.append({**c, 'numeric_label_flag': label_flag})
        stats['included'] += 1
        stats['by_recording'][c['recording']] += 1
    
    return included, excluded, numeric_label_controls, stats


def save_csv(data: list[dict], path: Path, fields: list[str] = None):
    """Save list of dicts to CSV."""
    if not data:
        return
    if fields is None:
        fields = list(data[0].keys())
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for row in data:
            # Convert complex types to JSON strings
            clean_row = {}
            for k, v in row.items():
                if k in fields:
                    if isinstance(v, (list, dict)):
                        clean_row[k] = json.dumps(v, ensure_ascii=False)
                    else:
                        clean_row[k] = v
            writer.writerow(clean_row)


def save_json(data: Any, path: Path):
    """Save data to JSON."""
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main():
    print('=== Noun-Ending Boundary Candidate Screening ===\n')
    
    # Load historical data
    hist_path = DATA_DIR / 'boundary_candidates_v2.json'
    if not hist_path.exists():
        print(f'ERROR: {hist_path} not found')
        return 1
    
    hist_data = json.loads(hist_path.read_text())
    hist_candidates = hist_data['candidates']
    print(f'Loaded historical data: {len(hist_candidates)} candidates')
    
    # Load dec8 data
    dec8_path = DATA_DIR / 'boundary_candidates_dec8.json'
    if not dec8_path.exists():
        print(f'ERROR: {dec8_path} not found')
        return 1
    
    dec8_data = json.loads(dec8_path.read_text())
    dec8_candidates = dec8_data['candidates']
    print(f'Loaded dec8 data: {len(dec8_candidates)} candidates\n')
    
    # Screen historical candidates
    print('--- Screening historical data ---')
    hist_included, hist_excluded, hist_label_controls, hist_stats = screen_candidates(hist_candidates, 'nov13')
    print(f'Total input: {hist_stats["total_input"]}')
    print(f'Excluded (not noun ending): {hist_stats["excluded_not_noun_ending"]}')
    print(f'Excluded (gap out of range): {hist_stats["excluded_gap_out_of_range"]}')
    print(f'Excluded (score not zero): {hist_stats["excluded_score_not_zero"]}')
    print(f'Excluded (numeric label): {hist_stats["excluded_numeric_label"]}')
    print(f'Included: {hist_stats["included"]}\n')
    
    # Screen dec8 candidates
    print('--- Screening dec8 data ---')
    dec8_included, dec8_excluded, dec8_label_controls, dec8_stats = screen_candidates(dec8_candidates, 'dec8')
    print(f'Total input: {dec8_stats["total_input"]}')
    print(f'Excluded (not noun ending): {dec8_stats["excluded_not_noun_ending"]}')
    print(f'Excluded (gap out of range): {dec8_stats["excluded_gap_out_of_range"]}')
    print(f'Excluded (score not zero): {dec8_stats["excluded_score_not_zero"]}')
    print(f'Excluded (numeric label): {dec8_stats["excluded_numeric_label"]}')
    print(f'Included: {dec8_stats["included"]}\n')
    
    # Check 276→277 target boundary in dec8
    target_276_277 = [
        c for c in dec8_included
        if c['left_segment_position'] == 276 and c['right_segment_position'] == 277
    ]
    if target_276_277:
        print('✓ Target boundary 276→277 IS included in dec8 screening')
        t = target_276_277[0]
        print(f'  L[{t["left_segment_position"]}]: {t["left_text"]}')
        print(f'  R[{t["right_segment_position"]}]: {t["right_text"]}')
        print(f'  gap={t["alignment_gap_seconds"]:.3f}s, score={t["merge_score"]}')
        print(f'  left_noun_ending={t["left_noun_ending"]}, numeric_label_flag={t.get("numeric_label_flag", "")}')
    else:
        print('✗ Target boundary 276→277 NOT found in dec8 included set')
    
    # Check if it was excluded
    target_excluded = [
        c for c in dec8_excluded
        if c['left_segment_position'] == 276 and c['right_segment_position'] == 277
    ]
    if target_excluded:
        print(f'  (Found in excluded: reason={target_excluded[0]["exclusion_reason"]})')
    
    # Save included candidates
    print('\n--- Saving outputs ---')
    
    hist_included_path = DATA_DIR / 'screened_noun_ending_candidates_hist.csv'
    hist_excluded_path = DATA_DIR / 'all_excluded_candidates_hist.csv'
    hist_controls_path = DATA_DIR / 'numeric_label_controls_hist.csv'
    dec8_included_path = DATA_DIR / 'screened_noun_ending_candidates_dec8.csv'
    dec8_excluded_path = DATA_DIR / 'all_excluded_candidates_dec8.csv'
    dec8_controls_path = DATA_DIR / 'numeric_label_controls_dec8.csv'
    screening_stats_path = DATA_DIR / 'screening_statistics.json'
    sample_20_path = DATA_DIR / 'random_sample_20_candidates.txt'
    
    # Prepare fields for included CSV (with new original fields)
    included_fields = [
        'recording', 'run_version', 'left_segment_position', 'right_segment_position',
        'left_text', 'right_text', 'alignment_gap_seconds', 'merge_score',
        'left_noun_ending', 'left_noun_ending_detail', 'right_noun_ending',
        'right_noun_ending_detail', 'veto_conditions', 'numeric_label_flag',
        'left_end_seconds', 'right_start_seconds', 'artifact_path', 'input_sha256',
        'manual_annotation_status'
    ]
    
    # Prepare fields for excluded CSV (all exclusions)
    excluded_fields = [
        'recording', 'run_version', 'left_segment_position', 'right_segment_position',
        'left_text', 'right_text', 'alignment_gap_seconds', 'merge_score',
        'left_noun_ending', 'exclusion_reason'
    ]
    
    # Prepare fields for numeric label controls CSV
    controls_fields = [
        'recording', 'run_version', 'left_segment_position', 'right_segment_position',
        'left_text', 'right_text', 'alignment_gap_seconds', 'merge_score',
        'left_noun_ending', 'label_category_left', 'label_category_right', 'exclusion_reason'
    ]
    
    save_csv(hist_included, hist_included_path, included_fields)
    print(f'✓ Saved: {hist_included_path.name} ({len(hist_included)} rows)')
    
    save_csv(hist_excluded, hist_excluded_path, excluded_fields)
    print(f'✓ Saved: {hist_excluded_path.name} ({len(hist_excluded)} rows)')
    
    save_csv(hist_label_controls, hist_controls_path, controls_fields)
    print(f'✓ Saved: {hist_controls_path.name} ({len(hist_label_controls)} rows)')
    
    save_csv(dec8_included, dec8_included_path, included_fields)
    print(f'✓ Saved: {dec8_included_path.name} ({len(dec8_included)} rows)')
    
    save_csv(dec8_excluded, dec8_excluded_path, excluded_fields)
    print(f'✓ Saved: {dec8_excluded_path.name} ({len(dec8_excluded)} rows)')
    
    save_csv(dec8_label_controls, dec8_controls_path, controls_fields)
    print(f'✓ Saved: {dec8_controls_path.name} ({len(dec8_label_controls)} rows)')
    
    # Save statistics
    screening_stats = {
        'historical': {
            'total_input': hist_stats['total_input'],
            'excluded_not_noun_ending': hist_stats['excluded_not_noun_ending'],
            'excluded_gap_out_of_range': hist_stats['excluded_gap_out_of_range'],
            'excluded_score_not_zero': hist_stats['excluded_score_not_zero'],
            'excluded_numeric_label': hist_stats['excluded_numeric_label'],
            'included': hist_stats['included'],
            'numeric_label_controls_count': len(hist_label_controls),
            'by_recording': dict(hist_stats['by_recording']),
        },
        'dec8': {
            'total_input': dec8_stats['total_input'],
            'excluded_not_noun_ending': dec8_stats['excluded_not_noun_ending'],
            'excluded_gap_out_of_range': dec8_stats['excluded_gap_out_of_range'],
            'excluded_score_not_zero': dec8_stats['excluded_score_not_zero'],
            'excluded_numeric_label': dec8_stats['excluded_numeric_label'],
            'included': dec8_stats['included'],
            'numeric_label_controls_count': len(dec8_label_controls),
            'by_recording': dict(dec8_stats['by_recording']),
        },
        'target_boundary_276_277': {
            'found_in_dec8_included': len(target_276_277) > 0,
            'found_in_dec8_excluded': len(target_excluded) > 0,
        }
    }
    save_json(screening_stats, screening_stats_path)
    print(f'✓ Saved: {screening_stats_path.name}')
    
    # Generate random sample of 20 candidates
    import random
    random.seed(42)  # Reproducible
    sample_candidates = random.sample(hist_included, min(20, len(hist_included)))
    
    with open(sample_20_path, 'w', encoding='utf-8') as f:
        f.write('Random sample of 20 noun-ending candidates (score=0, gap<=1.0s)\n')
        f.write('=' * 80 + '\n\n')
        for i, c in enumerate(sample_candidates, 1):
            f.write(f'{i}. {c["recording"]} [{c["left_segment_position"]}->{c["right_segment_position"]}]\n')
            f.write(f'   L: {c["left_text"]}\n')
            f.write(f'   R: {c["right_text"]}\n')
            f.write(f'   gap={c["alignment_gap_seconds"]:.3f}s, score={c["merge_score"]}\n')
            f.write(f'   time: {c["left_end_seconds"]:.3f}s -> {c["right_start_seconds"]:.3f}s\n')
            if c.get('numeric_label_flag'):
                f.write(f'   flag: {c["numeric_label_flag"]}\n')
            f.write('\n')
    
    print(f'✓ Saved: {sample_20_path.name}')
    
    print('\n=== Screening complete ===')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())