#!/usr/bin/env python3
"""Generate HTML page for manual audio annotation.

Fixes applied (v3):
1. Use candidate's artifact_path directly - no transcript loading
2. Use context.document.segments with exact position matching - no time tolerance
3. Use Sentence time_range.start_seconds/end_seconds for audio extraction
4. Verify text matches between candidate and artifact segments
5. Fail explicitly on missing fields - no defaults or silent degradation
6. Stable IDs from recording + run_version + input_sha256 + segment positions
7. Preserve run_version, artifact_path, input_sha256 in manifest
8. Output to annotation_output_v3, keep old results
"""

import csv
import json
import os
import random
import re
import subprocess
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).parent
PROJECT_DIR = DATA_DIR.parent.parent
INPUT_DIR = PROJECT_DIR / 'input' / 'source'
OUTPUT_DIR = DATA_DIR / 'annotation_output_v3'

RECORDING_TO_BASE = {}
for base in ['jlpt-n2', 'jlpt-n2-202512']:
    base_dir = PROJECT_DIR / 'output' / base
    if base_dir.is_dir():
        for f in base_dir.iterdir():
            if f.suffix == '.json':
                recording = f.stem
                RECORDING_TO_BASE[recording] = base


def load_artifact(candidate: dict) -> dict:
    """Load artifact from candidate's artifact_path.
    
    Raises ValueError if artifact_path is missing or file doesn't exist.
    """
    artifact_path = candidate.get('artifact_path')
    if not artifact_path:
        raise ValueError(f"Candidate missing artifact_path: {candidate.get('recording')} "
                        f"[{candidate.get('left_segment_position')}→{candidate.get('right_segment_position')}]")
    
    path = Path(artifact_path)
    if not path.exists():
        raise ValueError(f"Artifact file not found: {artifact_path}")
    
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def get_segment_by_position(artifact: dict, position: int) -> dict:
    """Get segment by exact position from artifact's context.document.segments.
    
    Raises ValueError if segment not found or position invalid.
    """
    context = artifact.get('context')
    if not context:
        raise ValueError("Artifact missing 'context' field")
    
    document = context.get('document')
    if not document:
        raise ValueError("Artifact context missing 'document' field")
    
    segments = document.get('segments')
    if not segments:
        raise ValueError("Artifact document missing 'segments' field")
    
    if position < 0 or position >= len(segments):
        raise ValueError(f"Segment position {position} out of range (0-{len(segments)-1})")
    
    seg = segments[position]
    actual_position = seg.get('position')
    if actual_position != position:
        raise ValueError(f"Segment position mismatch: expected {position}, got {actual_position}")
    
    return seg


def get_segment_sentence_times(segment: dict, is_left: bool) -> tuple[float, float, str]:
    """Get time range and text from segment's sentences.
    
    For left segment: use LAST sentence's time_range.end_seconds
    For right segment: use FIRST sentence's time_range.start_seconds
    
    Returns: (start_seconds, end_seconds, text)
    Raises ValueError if sentences missing or time_range fields missing.
    """
    sentences = segment.get('sentences')
    if not sentences or len(sentences) == 0:
        raise ValueError(f"Segment {segment.get('position')} has no sentences")
    
    if is_left:
        sent = sentences[-1]
    else:
        sent = sentences[0]
    
    time_range = sent.get('time_range')
    if not time_range:
        raise ValueError(f"Sentence in segment {segment.get('position')} missing time_range")
    
    start_sec = time_range.get('start_seconds')
    end_sec = time_range.get('end_seconds')
    
    if start_sec is None or end_sec is None:
        raise ValueError(f"Sentence time_range missing start_seconds or end_seconds "
                        f"in segment {segment.get('position')}")
    
    text = sent.get('text', segment.get('text', ''))
    
    return float(start_sec), float(end_sec), text


def verify_candidate_text_match(candidate: dict, segment: dict, side: str):
    """Verify that candidate's text matches artifact segment text.
    
    Raises ValueError on mismatch.
    """
    candidate_text = candidate.get(f'{side}_text', '')
    segment_text = segment.get('text', '')
    
    if candidate_text != segment_text:
        raise ValueError(f"Text mismatch for {side} segment {segment.get('position')}:\n"
                        f"  candidate: {candidate_text[:100]}\n"
                        f"  artifact:  {segment_text[:100]}")


def get_audio_range_from_artifact(candidate: dict) -> tuple[float, float, dict, dict]:
    """Calculate audio range using candidate's artifact_path directly.
    
    Returns: (audio_start, audio_end, left_seg, right_seg)
    Raises ValueError on any missing field or mismatch.
    """
    artifact = load_artifact(candidate)
    
    left_pos = int(candidate.get('left_segment_position', -1))
    right_pos = int(candidate.get('right_segment_position', -1))
    
    if left_pos < 0 or right_pos < 0:
        raise ValueError(f"Invalid segment positions: left={left_pos}, right={right_pos}")
    
    left_seg = get_segment_by_position(artifact, left_pos)
    right_seg = get_segment_by_position(artifact, right_pos)
    
    verify_candidate_text_match(candidate, left_seg, 'left')
    verify_candidate_text_match(candidate, right_seg, 'right')
    
    left_start, left_end, left_text = get_segment_sentence_times(left_seg, is_left=True)
    right_start, right_end, right_text = get_segment_sentence_times(right_seg, is_left=False)
    
    candidate_left_end = float(candidate.get('left_end_seconds', 0))
    candidate_right_start = float(candidate.get('right_start_seconds', 0))
    
    if abs(left_end - candidate_left_end) > 0.1:
        raise ValueError(f"Left end time mismatch: candidate={candidate_left_end}, artifact={left_end}")
    
    if abs(right_start - candidate_right_start) > 0.1:
        raise ValueError(f"Right start time mismatch: candidate={candidate_right_start}, artifact={right_start}")
    
    audio_start = max(0.0, left_start - 2.0)
    audio_end = right_end + 2.0
    
    return audio_start, audio_end, left_seg, right_seg


def is_frozen(candidate: dict, known_keys: set) -> bool:
    status = str(candidate.get('manual_annotation_status', ''))
    if 'frozen' in status:
        return True
    key = (candidate.get('recording'), int(candidate.get('left_segment_position', -1)),
           int(candidate.get('right_segment_position', -1)))
    return key in known_keys


def is_standalone_numeric_label(text: str) -> bool:
    compact = text.strip().rstrip('。、！？…')
    patterns = [
        r'^\d+$',
        r'^\d+番$',
        r'^第\d+番$',
        r'^問題\d+$',
        r'^第\d+問$',
    ]
    return any(re.match(p, compact) for p in patterns)


def extract_audio(audio_path: Path, start_sec: float, end_sec: float, output_path: Path) -> bool:
    cmd = ['ffmpeg', '-i', str(audio_path), '-ss', str(start_sec), '-to', str(end_sec),
           '-acodec', 'copy', '-y', str(output_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


def verify_audio_duration(audio_path: Path) -> float | None:
    """Use ffprobe to get actual audio duration."""
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
           '-of', 'default=noprint_wrappers=1:nokey=1', str(audio_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        try:
            return float(result.stdout.strip())
        except ValueError:
            pass
    return None


def load_known_case_keys() -> set:
    kc_path = DATA_DIR / 'known_cases_report_dec8.json'
    with open(kc_path, 'r', encoding='utf-8') as f:
        kc = json.load(f)
    keys = set()
    for data in kc.values():
        for m in data.get('matches', []):
            keys.add((m['recording'], m['left_segment_position'], m['right_segment_position']))
    return keys


def build_known_boundaries(known_keys: set) -> list[dict]:
    """Load known boundaries with full time fields from dec8 JSON.
    
    Must match by recording + version + segment position to get complete original records.
    Never use 0 as default for missing timestamps.
    """
    d8_path = DATA_DIR / 'boundary_candidates_dec8.json'
    with open(d8_path, 'r', encoding='utf-8') as f:
        d8 = json.load(f)

    boundaries = []
    for c in d8['candidates']:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in known_keys:
            if 'left_end_seconds' not in c or 'right_start_seconds' not in c:
                print(f'  Warning: Known case {key} missing time fields, skipping')
                continue
            boundaries.append(c)

    return boundaries


def select_samples() -> dict:
    random.seed(42)

    known_keys = load_known_case_keys()

    hist_path = DATA_DIR / 'boundary_candidates_v2.json'
    d8_path = DATA_DIR / 'boundary_candidates_dec8.json'
    with open(hist_path, 'r', encoding='utf-8') as f:
        hist = json.load(f)
    with open(d8_path, 'r', encoding='utf-8') as f:
        d8 = json.load(f)

    all_candidates = hist['candidates'] + d8['candidates']

    known_boundaries = build_known_boundaries(known_keys)
    known_boundary_keys = {(c['recording'], c['left_segment_position'], c['right_segment_position'])
                           for c in known_boundaries}

    frozen_or_known = [
        c for c in all_candidates
        if is_frozen(c, known_keys) or
           (c['recording'], c['left_segment_position'], c['right_segment_position']) in known_boundary_keys
    ]
    frozen_keys_set = {(c['recording'], c['left_segment_position'], c['right_segment_position'])
                       for c in frozen_or_known}

    excluded_202512 = [c for c in all_candidates if '2025年12月' in c.get('recording', '')]
    excluded_202512_keys = {(c['recording'], c['left_segment_position'], c['right_segment_position'])
                            for c in excluded_202512}

    selected_keys: set = set()

    normal_pool = []
    for c in all_candidates:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in frozen_keys_set:
            continue
        if key in excluded_202512_keys:
            continue
        if not c.get('left_noun_ending'):
            continue
        if c.get('merge_score') != 0:
            continue
        if c.get('veto_conditions'):
            continue
        normal_pool.append(c)

    random.shuffle(normal_pool)
    normal_samples = []
    for c in normal_pool:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in selected_keys:
            continue
        normal_samples.append(c)
        selected_keys.add(key)
        if len(normal_samples) >= 25:
            break

    numeric_pool = []
    for c in all_candidates:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in selected_keys or key in frozen_keys_set:
            continue
        if not c.get('left_noun_ending'):
            continue
        if not (0 <= c.get('alignment_gap_seconds', 99) <= 1.0):
            continue
        if is_standalone_numeric_label(c['left_text']) or is_standalone_numeric_label(c['right_text']):
            numeric_pool.append(c)

    random.shuffle(numeric_pool)
    numeric_samples = []
    for c in numeric_pool:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in selected_keys:
            continue
        numeric_samples.append(c)
        selected_keys.add(key)
        if len(numeric_samples) >= 5:
            break

    control_pool = []
    for c in all_candidates:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in selected_keys or key in frozen_keys_set:
            continue
        if not c.get('left_noun_ending'):
            continue
        has_veto = bool(c.get('veto_conditions'))
        has_score = c.get('merge_score') is not None and c.get('merge_score') != 0
        if has_veto or has_score:
            control_pool.append(c)

    random.shuffle(control_pool)
    control_samples = []
    for c in control_pool:
        key = (c['recording'], c['left_segment_position'], c['right_segment_position'])
        if key in selected_keys:
            continue
        control_samples.append(c)
        selected_keys.add(key)
        if len(control_samples) >= 10:
            break

    return {
        'normal': normal_samples,
        'numeric_controls': numeric_samples,
        'control': control_samples,
        'known_boundaries': known_boundaries,
    }


def generate_stable_id(sample: dict) -> str:
    """Generate stable ID from recording, run_version, input_sha256, and segment positions.
    
    Format: {recording}_{run_version}_{sha256[:8]}_{left_pos}_{right_pos}
    """
    recording = sample.get('recording', 'unknown')
    run_version = sample.get('run_version', 'unknown')
    sha256 = sample.get('input_sha256', 'unknown')
    left_pos = int(sample.get('left_segment_position', -1))
    right_pos = int(sample.get('right_segment_position', -1))
    
    return f"{recording}_{run_version}_{sha256[:8]}_{left_pos}_{right_pos}"


def generate_manifest(samples: dict, output_dir: Path) -> Path:
    """Generate samples_manifest.json with complete metadata from artifacts."""
    manifest = []
    sample_id = 0
    
    categories = [
        ('normal', 'normal_blind'),
        ('numeric_controls', 'numeric_label_control'),
        ('control', 'other_similar_boundary_control'),
        ('known_boundaries', 'known_target_boundary'),
    ]
    
    for category_key, category_label in categories:
        samples_list = samples[category_key]
        if not samples_list:
            continue
        
        for sample in samples_list:
            sample_id += 1
            
            audio_start, audio_end, left_seg, right_seg = get_audio_range_from_artifact(sample)
            
            left_pos = int(sample.get('left_segment_position', -1))
            right_pos = int(sample.get('right_segment_position', -1))
            gap = float(sample.get('alignment_gap_seconds', 0))
            score = sample.get('merge_score', 'N/A')
            stable_id = generate_stable_id(sample)
            
            left_start, left_end, left_text = get_segment_sentence_times(left_seg, is_left=True)
            right_start, right_end, right_text = get_segment_sentence_times(right_seg, is_left=False)
            
            manifest_entry = {
                'sample_id': sample_id,
                'stable_id': stable_id,
                'category': category_label,
                'recording': sample.get('recording', ''),
                'run_version': sample.get('run_version', ''),
                'input_sha256': sample.get('input_sha256', ''),
                'artifact_path': sample.get('artifact_path', ''),
                'left_segment_position': left_pos,
                'right_segment_position': right_pos,
                'left_text': left_text,
                'right_text': right_text,
                'left_end_seconds': left_end,
                'right_start_seconds': right_start,
                'alignment_gap_seconds': gap,
                'merge_score': score,
                'veto_conditions': sample.get('veto_conditions', []),
                'left_noun_ending': sample.get('left_noun_ending', False),
                'manual_annotation_status': sample.get('manual_annotation_status', 'N/A'),
                'audio_file': f'audio/sample_{sample_id:03d}.mp3',
                'audio_start_seconds': audio_start,
                'audio_end_seconds': audio_end,
                'left_sentence_start': left_start,
                'left_sentence_end': left_end,
                'right_sentence_start': right_start,
                'right_sentence_end': right_end,
            }
            
            manifest.append(manifest_entry)
    
    manifest_path = output_dir / 'samples_manifest.json'
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    
    return manifest_path


def generate_html(samples: dict, output_dir: Path):
    output_dir.mkdir(exist_ok=True)
    audio_dir = output_dir / 'audio'
    audio_dir.mkdir(exist_ok=True)

    for f in audio_dir.glob('*.mp3'):
        f.unlink()

    html_parts = ["""
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>裸名词话题边界标注</title>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; background: #f5f5f5; }
        .sample { background: white; margin: 20px 0; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        .sample-header { font-size: 18px; font-weight: bold; margin-bottom: 10px; color: #333; }
        .text-content { margin: 15px 0; padding: 15px; background: #f9f9f9; border-left: 4px solid #4CAF50; }
        .left-text { color: #2196F3; margin-bottom: 8px; }
        .right-text { color: #FF9800; }
        .audio-controls { margin: 15px 0; }
        audio { width: 100%; max-width: 600px; }
        .annotation-section { margin-top: 20px; padding: 15px; background: #e3f2fd; border-radius: 4px; }
        .annotation-label { font-weight: bold; margin-bottom: 10px; }
        .radio-group { margin: 10px 0; }
        .radio-group label { margin-right: 20px; cursor: pointer; }
        .notes-field { width: 100%; min-height: 80px; margin-top: 10px; padding: 10px; border: 1px solid #ddd; border-radius: 4px; }
        .sample-category { display: inline-block; padding: 4px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; margin-left: 10px; }
        .category-normal { background: #4CAF50; color: white; }
        .category-numeric { background: #2196F3; color: white; }
        .category-control { background: #FF9800; color: white; }
        .category-known { background: #9C27B0; color: white; }
        .metadata { font-size: 12px; color: #666; margin-top: 10px; }
        button { background: #4CAF50; color: white; padding: 10px 20px; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
        button:hover { background: #45a049; }
        .export-section { position: fixed; top: 20px; right: 20px; }
        .context-info { font-size: 11px; color: #888; margin-top: 5px; }
    </style>
</head>
<body>
    <h1>裸名词话题边界标注 - 第一轮人工听音</h1>
    <p>请仔细听每个样本，判断边界处是否应该切分。所有控制候选均为待确认样本，不预设为应切开。</p>
    <div class="export-section">
        <button onclick="exportAnnotations()">导出标注结果</button>
    </div>
"""]

    sample_id = 0
    categories = [
        ('normal', '普通盲听样本', 'category-normal'),
        ('numeric_controls', '独立数字标签控制', 'category-numeric'),
        ('control', '其他相似边界控制', 'category-control'),
        ('known_boundaries', '已知目标边界验证', 'category-known'),
    ]

    for category_key, category_name, category_class in categories:
        samples_list = samples[category_key]
        if not samples_list:
            continue

        html_parts.append(f'<h2>{category_name} ({len(samples_list)}个样本)</h2>')

        for sample in samples_list:
            sample_id += 1

            recording = sample.get('recording', 'Unknown')
            left_pos = int(sample.get('left_segment_position', -1))
            right_pos = int(sample.get('right_segment_position', -1))
            gap = float(sample.get('alignment_gap_seconds', 0))
            score = sample.get('merge_score', 'N/A')
            veto = sample.get('veto_conditions', [])
            if isinstance(veto, str):
                try:
                    veto = json.loads(veto)
                except Exception:
                    pass
            status = sample.get('manual_annotation_status', 'N/A')
            num_label = sample.get('numeric_label_detail', sample.get('numeric_label_flag', 'N/A'))

            audio_start, audio_end, left_seg, right_seg = get_audio_range_from_artifact(sample)
            
            left_start, left_end, left_text = get_segment_sentence_times(left_seg, is_left=True)
            right_start, right_end, right_text = get_segment_sentence_times(right_seg, is_left=False)

            audio_filename = f'sample_{sample_id:03d}.mp3'
            audio_path = audio_dir / audio_filename

            audio_file = INPUT_DIR / f'{recording}.mp3'
            if audio_file.exists():
                extract_audio(audio_file, audio_start, audio_end, audio_path)
            else:
                print(f'  Warning: Audio file not found: {audio_file}')

            left_time_str = f'{left_start:.2f}s-{left_end:.2f}s'
            right_time_str = f'{right_start:.2f}s-{right_end:.2f}s'

            html_parts.append(f"""
    <div class="sample" data-sample-id="{sample_id}" data-category="{category_key}">
        <div class="sample-header">
            样本 #{sample_id:03d} - {recording} [{left_pos}→{right_pos}]
            <span class="sample-category {category_class}">{category_name}</span>
        </div>
            <div class="text-content">
                <div class="left-text">左句: {left_text}</div>
                <div class="right-text">右句: {right_text}</div>
            </div>
        <div class="audio-controls">
            <audio controls preload="metadata">
                <source src="audio/{audio_filename}" type="audio/mpeg">
                您的浏览器不支持音频播放。
            </audio>
            <p class="metadata">
                音频范围: {audio_start:.2f}s - {audio_end:.2f}s |
                边界间隔: {gap:.3f}s |
                合并分数: {score}
            </p>
            <p class="context-info">
                左句时间: {left_time_str} | 右句时间: {right_time_str}
            </p>
        </div>
        <div class="annotation-section">
            <div class="annotation-label">请判断：边界处是否应该切分？</div>
            <div class="radio-group">
                <label><input type="radio" name="sample_{sample_id}_decision" value="should_split"> 应该切分</label>
                <label><input type="radio" name="sample_{sample_id}_decision" value="should_not_split"> 不应该切分</label>
                <label><input type="radio" name="sample_{sample_id}_decision" value="uncertain"> 不确定</label>
            </div>
            <div class="annotation-label" style="margin-top: 15px;">备注（可选）：</div>
            <textarea class="notes-field" name="sample_{sample_id}_notes" placeholder="如有特殊观察，请在此记录..."></textarea>
        </div>
        <div class="metadata">
            状态: {status} | 否决条件: {veto} | 数字标签: {num_label}
        </div>
    </div>
""")

    html_parts.append("""
    <script>
        function exportAnnotations() {
            const annotations = [];
            const samples = document.querySelectorAll('.sample');
            samples.forEach(sample => {
                const sampleId = sample.dataset.sampleId;
                const category = sample.dataset.category;
                const decision = sample.querySelector(`input[name="sample_${sampleId}_decision"]:checked`);
                const notes = sample.querySelector(`textarea[name="sample_${sampleId}_notes"]`);
                annotations.push({
                    sample_id: parseInt(sampleId),
                    category: category,
                    decision: decision ? decision.value : null,
                    notes: notes ? notes.value : ''
                });
            });
            const dataStr = JSON.stringify(annotations, null, 2);
            const dataBlob = new Blob([dataStr], {type: 'application/json'});
            const url = URL.createObjectURL(dataBlob);
            const link = document.createElement('a');
            link.href = url;
            link.download = 'annotations_' + new Date().toISOString().slice(0,10) + '.json';
            link.click();
            URL.revokeObjectURL(url);
        }
    </script>
</body>
</html>
""")

    html_content = '\n'.join(html_parts)
    html_path = output_dir / 'annotation_page.html'
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(html_content)

    return html_path


def main():
    print('=== Generating Annotation HTML Page (v3) ===\n')

    print('Selecting samples...')
    samples = select_samples()
    print(f'  Normal samples: {len(samples["normal"])}')
    print(f'  Numeric controls: {len(samples["numeric_controls"])}')
    print(f'  Control samples: {len(samples["control"])}')
    print(f'  Known boundaries: {len(samples["known_boundaries"])}')
    total = sum(len(v) for v in samples.values())
    print(f'  Total: {total}')

    print('\nGenerating HTML page and extracting audio...')
    html_path = generate_html(samples, OUTPUT_DIR)
    print(f'  Generated: {html_path}')
    print(f'  Audio dir: {OUTPUT_DIR / "audio"}')

    print('\nGenerating samples manifest...')
    manifest_path = generate_manifest(samples, OUTPUT_DIR)
    print(f'  Generated: {manifest_path}')

    print('\nVerifying audio durations and source data with ffprobe...')
    audio_dir = OUTPUT_DIR / 'audio'
    manifest = json.load(open(manifest_path, 'r', encoding='utf-8'))
    
    verification_passed = True
    issues = []
    for entry in manifest:
        audio_path = OUTPUT_DIR / entry['audio_file']
        
        if not audio_path.exists():
            issues.append(f"  {entry['stable_id']}: audio file missing")
            verification_passed = False
            continue
        
        duration = verify_audio_duration(audio_path)
        expected_duration = entry['audio_end_seconds'] - entry['audio_start_seconds']
        
        if duration is None:
            issues.append(f"  {entry['stable_id']}: ffprobe failed")
            verification_passed = False
        elif abs(duration - expected_duration) > 0.5:
            issues.append(f"  {entry['stable_id']}: expected {expected_duration:.2f}s, got {duration:.2f}s")
            verification_passed = False
        
        if not entry.get('artifact_path'):
            issues.append(f"  {entry['stable_id']}: missing artifact_path")
            verification_passed = False
        
        if not entry.get('run_version'):
            issues.append(f"  {entry['stable_id']}: missing run_version")
            verification_passed = False
        
        if not entry.get('input_sha256'):
            issues.append(f"  {entry['stable_id']}: missing input_sha256")
            verification_passed = False
    
    if issues:
        print(f'  ✗ Verification FAILED: {len(issues)} issues:')
        for issue in issues[:20]:
            print(issue)
        if len(issues) > 20:
            print(f'  ... and {len(issues) - 20} more issues')
    else:
        print(f'  ✓ All {len(manifest)} samples verified successfully')
        print(f'    - Audio durations match expected ranges')
        print(f'    - All artifact_paths present')
        print(f'    - All run_versions present')
        print(f'    - All input_sha256 present')
    
    print('\n=== Generation Complete ===')
    if verification_passed:
        print(f'✓ SUCCESS: Open {html_path} in a web browser to start annotation.')
    else:
        print(f'✗ FAILED: Verification issues found. Check output above.')


if __name__ == '__main__':
    main()
