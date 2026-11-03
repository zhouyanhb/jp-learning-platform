"""Compare speaker overlap observations with manually linked reference cues.

This is a diagnostic, not a rule for splitting or merging subtitles.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata


def reference_speaker(line):
    match = re.match(r'^\s*(男|女)(\d*)\s*:', unicodedata.normalize('NFKC', line))
    return match.group(1) + match.group(2) if match else None


def overlaps(start, end, turns):
    durations = {}
    for turn in turns:
        value = max(0.0, min(end, turn['end_seconds']) - max(start, turn['start_seconds']))
        if value:
            durations[turn['speaker']] = durations.get(turn['speaker'], 0.0) + value
    return {key: round(value, 6) for key, value in sorted(durations.items())}


def evaluate(manifest, final, reference_lines, probe):
    cues = {cue['index']: cue for cue in final['subtitles']}
    rows = []
    seen = set()
    for item in manifest['annotations']:
        index, line = item['subtitle_index'], item['reference_line']
        if index in seen or index not in cues or not 1 <= line <= len(reference_lines):
            raise ValueError('Duplicate or invalid subtitle/reference location')
        seen.add(index)
        cue = cues[index]
        speaker = reference_speaker(reference_lines[line-1])
        if not speaker or item['anchor'] not in cue['text'] or item['anchor'] not in reference_lines[line-1]:
            raise ValueError(f'Reference anchor or speaker mismatch for subtitle {index}')
        start, end = cue['start_seconds'], cue['end_seconds']
        if start < probe['start_seconds'] or end > probe['start_seconds'] + probe['duration_seconds']:
            raise ValueError(f'Subtitle {index} is not wholly inside the probe')
        evidence = overlaps(start, end, probe['turns'])
        ranked = sorted(evidence, key=lambda k: evidence[k], reverse=True)
        dominant = ranked[0] if ranked and (len(ranked)==1 or evidence[ranked[0]] > evidence[ranked[1]]) else None
        rows.append({'subtitle_index': index, 'text': cue['text'], 'start_seconds': start, 'end_seconds': end,
                     'reference_line': line, 'reference_speaker': speaker, 'reference_anchor': item['anchor'],
                     'speaker_overlap_seconds': evidence, 'dominant_speaker': dominant,
                     'multiple_speakers_in_interval': len(evidence) > 1})
    boundaries = []
    for left, right in zip(rows, rows[1:]):
        if right['subtitle_index'] != left['subtitle_index'] + 1:
            raise ValueError('Annotations must contain consecutive subtitle indexes')
        expected = 'same' if left['reference_speaker'] == right['reference_speaker'] else 'different'
        actual = ('same' if left['dominant_speaker'] == right['dominant_speaker'] else 'different') if left['dominant_speaker'] and right['dominant_speaker'] else 'unknown'
        boundaries.append({'left_subtitle': left['subtitle_index'], 'right_subtitle': right['subtitle_index'],
                           'reference': expected, 'dominant_overlap_observation': actual,
                           'agrees_with_reference': None if actual == 'unknown' else expected == actual})
    return {'scope': 'Descriptive cue overlap against reference labels; not a calibrated boundary classifier.',
            'subtitle_labels': rows, 'boundaries': boundaries,
            'counts': {'boundaries': len(boundaries), 'agree': sum(x['agrees_with_reference'] is True for x in boundaries),
                       'disagree': sum(x['agrees_with_reference'] is False for x in boundaries),
                       'unknown': sum(x['agrees_with_reference'] is None for x in boundaries)},
            'limitations': ['One short conversation, not an independent evaluation set.',
                            'Reference speaker labels and cue alignments are not individually confirmed by listening.',
                            'Dominant overlap is not a calibrated confidence; a cue may include multiple model labels or silence.',
                            'Speaker IDs are local to the crop and not person identities.',
                            'No production decision or subtitle change.']}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('probe', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    manifest = json.loads(args.manifest.read_text())
    probe = json.loads(args.probe.read_text())
    final_path, reference_path = Path(manifest['final_output']), Path(manifest['reference'])
    final = json.loads(final_path.read_text())
    if not Path(final['source_path']).is_file() or digest(Path(final['source_path'])) != probe['audio_sha256']:
        parser.error('probe audio does not match final output source')
    result = evaluate(manifest, final, reference_path.read_text().splitlines(), probe)
    result.update(manifest=str(args.manifest), manifest_sha256=digest(args.manifest),
                  probe=str(args.probe), probe_sha256=digest(args.probe),
                  final_output=str(final_path), final_output_sha256=digest(final_path),
                  reference=str(reference_path), reference_sha256=digest(reference_path))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(f"Wrote {args.output}; {result['counts']}")


if __name__ == '__main__':
    main()
