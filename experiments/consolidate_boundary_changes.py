"""Consolidate replayed boundary changes into per-event review records.

Read-only. Merges sentence-level and cue-level change rows that describe the
same text coordinate, attaches already existing reference and listening
labels as separate fields, and lists labels that matched no change.

Output is a review worklist whose priorities only reflect the label files
connected on the command line. It is not a complete tiering of all existing
evidence, an error count, precision or recall: a changed boundary is a
candidate, and a label missing from the inputs is "not connected", which does
not mean nobody judged it.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

NEARBY_CHARS = 40
TIME_TOLERANCE = 0.01
LAYERS = ('sentence', 'cue')


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as source:
        return list(csv.DictReader(source))


def load_changes(evaluation_dir, recordings=None):
    """Return {recording: rows} from each `<recording>/changed-boundaries.csv`."""
    result = {}
    for folder in sorted(Path(evaluation_dir).iterdir()):
        path = folder / 'changed-boundaries.csv'
        if folder.is_dir() and path.is_file() and (recordings is None or folder.name in recordings):
            result[folder.name] = read_rows(path)
    return result


def _seconds(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def consolidate(changes, nearby_chars=NEARBY_CHARS):
    """Merge layers into events keyed by recording, offset and change.

    Two rows merge only when the offset and both contexts agree; rows that
    share a key but disagree on text stay separate and are flagged.
    """
    events = []
    for recording, rows in changes.items():
        groups = {}
        for row in rows:
            if row['kind'] not in LAYERS or row['change'] not in ('added', 'removed'):
                raise ValueError(f'Unexpected change row in {recording}: {row["kind"]}/{row["change"]}')
            key = (int(row['character_offset']), row['change'])
            groups.setdefault(key, {}).setdefault((row['left_context'], row['right_context']), []).append(row)
        for (offset, change), by_text in sorted(groups.items()):
            for rows_for_text in by_text.values():
                layers = sorted({r['kind'] for r in rows_for_text}, key=LAYERS.index)
                if len(layers) != len(rows_for_text):
                    raise ValueError(f'Duplicate layer row at {recording}:{offset}:{change}')
                first = rows_for_text[0]
                times = {r['kind']: _seconds(r['left_end_seconds']) for r in rows_for_text}
                known = [t for t in times.values() if t is not None]
                events.append({
                    'recording': recording, 'change': change, 'character_offset': offset,
                    'layers': layers, 'left_end_seconds': known[0] if known else None,
                    'layer_times_differ': bool(known) and max(known) - min(known) > TIME_TOLERANCE,
                    'coordinates_conflict': len(by_text) > 1,
                    'left_context': first['left_context'], 'right_context': first['right_context'],
                    'auto_reference_candidate': first['reference_relation'],
                    'auto_reference_lines': first['reference_lines'],
                    'existing_human_label': ' / '.join(sorted({r['human_label'] for r in rows_for_text if r['human_label']})),
                })
    for number, event in enumerate(events, 1):
        event['event_id'] = f'E{number:03d}'
    for event in events:
        event['nearby_opposite_change_clues'] = [
            other['event_id'] for other in events
            if other['recording'] == event['recording'] and other['change'] != event['change']
            and abs(other['character_offset'] - event['character_offset']) <= nearby_chars]
    return events


def _tail_matches(context, text, from_end):
    text = text.strip()
    return bool(text) and (context.endswith(text) if from_end else context.startswith(text))


def _text_matches(event, left, right):
    return _tail_matches(event['left_context'], left, True) and _tail_matches(event['right_context'], right, False)


def _near_time(event, seconds):
    return (seconds is not None and event['left_end_seconds'] is not None
            and abs(event['left_end_seconds'] - seconds) <= TIME_TOLERANCE)


def _pending(event, label_id, reason):
    event.setdefault('pending_label_matches', []).append({'label': label_id, 'reason': reason})


def attach_reference_cases(events, cases):
    """Attach manually recorded reference relations; keep the evidence string verbatim.

    A label attaches only when recording, boundary time and both sides of the
    text agree and exactly one event qualifies; several candidates stay pending.
    """
    unmatched = []
    for case in cases:
        seconds = _seconds(case['boundary_seconds'])
        same_time = [e for e in events if e['recording'] == case['recording'] and _near_time(e, seconds)]
        hits = [e for e in same_time if _text_matches(e, case['left'], case['right'])]
        label = f"{case['recording']}@{case['boundary_seconds']}:{case['left']}|{case['right']}"
        if len(hits) == 1:
            hits[0].setdefault('reference_cases', []).append(
                {'relation': case['reference_relation'], 'evidence': case['evidence'], 'layer': case['kind']})
            continue
        reason = ('multiple_events' if hits else 'time_match_text_mismatch' if same_time
                  else 'no_changed_boundary_at_this_time')
        for event in (hits or same_time):
            _pending(event, label, reason)
        unmatched.append({**case, 'reason': reason})
    return unmatched


def attach_listening(events, review, diagnostic):
    """Attach user listening results by recording, boundary time and both-side text.

    Speaker relation and window completeness are stored separately and a
    relation is only `usable` when both windows were confirmed complete and
    clean. Several candidate events, or a time match without matching text,
    leave the label unattached and the events marked pending. Whether the cut
    itself sounds right is not part of this input.
    """
    if review.get('source') != 'utterance-window-review-v1':
        raise ValueError('Expected an utterance-window review export')
    cases = {case['id']: case for case in diagnostic['cases']}
    unmatched = []
    for item in review['results']:
        case = cases.get(item.get('id'))
        left, right = item.get('left-proposal-range'), item.get('right-proposal-range')
        record = {'id': item.get('id'), 'user_relation': item.get('relation') or None,
                  'left_window': item.get('left-proposal'), 'right_window': item.get('right-proposal'),
                  'note': item.get('note', '')}
        if case is None or not isinstance(left, list) or not isinstance(right, list):
            unmatched.append({**record, 'reason': 'no_recording_or_range'})
            continue
        boundary = right[0]
        same_time = [e for e in events if e['recording'] == case['recording'] and _near_time(e, boundary)]
        hits = [e for e in same_time if _text_matches(e, case['left'], case['right'])]
        if len(hits) == 1:
            hits[0].setdefault('listening', []).append(
                {**record, 'usable': record['left_window'] == record['right_window'] == 'complete_clean'
                 and record['user_relation'] in ('same', 'different')})
            continue
        reason = ('multiple_events' if hits else 'time_match_text_mismatch' if same_time
                  else 'no_changed_boundary_at_this_time')
        for event in (hits or same_time):
            _pending(event, record['id'], reason)
        unmatched.append({**record, 'recording': case['recording'], 'boundary_seconds': boundary, 'reason': reason})
    return unmatched


def classify(event):
    """Sorting aid only. Never says a boundary is right or wrong."""
    heard = [x for x in event.get('listening', []) if x['usable']]
    reference = {c['relation'] for c in event.get('reference_cases', [])}
    if heard:
        relation = heard[0]['user_relation']
        expected = {'different': 'different_speakers', 'same': 'same_speaker'}[relation]
        if reference and expected not in reference:
            return 'A_heard_relation_conflicts_with_reference'
        return 'E_speaker_relation_heard_cut_not_judged'
    if event['change'] == 'removed':
        return 'B_removed_boundary_not_heard'
    if event['auto_reference_candidate'] != 'unknown' or reference:
        return 'C_added_boundary_reference_candidate_only'
    return 'D_added_boundary_unknown'


def summarize(events):
    counts = Counter(e['review_status'] for e in events)
    per_recording = Counter((e['recording'], e['change']) for e in events)
    return {'events': len(events), 'by_status': dict(sorted(counts.items())),
            'by_recording_and_change': {f'{r}/{c}': n for (r, c), n in sorted(per_recording.items())},
            'events_with_both_layers': sum(len(e['layers']) == 2 for e in events),
            'events_with_nearby_opposite_change_clue': sum(bool(e['nearby_opposite_change_clues']) for e in events)}


FIELDS = ['event_id', 'review_status', 'recording', 'change', 'character_offset', 'layers', 'left_end_seconds',
          'left_context', 'right_context', 'auto_reference_candidate', 'auto_reference_lines',
          'manual_reference_relation', 'manual_reference_evidence', 'user_speaker_relation',
          'user_windows', 'user_relation_usable', 'cut_appropriateness', 'nearby_opposite_change_clues', 'pending_label_matches',
          'layer_times_differ', 'coordinates_conflict', 'existing_human_label']


def flat(event):
    reference = event.get('reference_cases', [])
    heard = event.get('listening', [])
    return {**{k: event.get(k, '') for k in FIELDS},
            'layers': '+'.join(event['layers']),
            'nearby_opposite_change_clues': ' '.join(event['nearby_opposite_change_clues']),
            'manual_reference_relation': ' | '.join(sorted({c['relation'] for c in reference})),
            'manual_reference_evidence': ' | '.join(sorted({c['evidence'] for c in reference})),
            'user_speaker_relation': ' | '.join(x['user_relation'] or '' for x in heard),
            'user_windows': ' | '.join(f"{x['left_window']}/{x['right_window']}" for x in heard),
            'user_relation_usable': ' | '.join(str(x['usable']) for x in heard),
            'cut_appropriateness': 'not_in_connected_inputs',
            'pending_label_matches': ' ; '.join(f"{p['label']}({p['reason']})" for p in event.get('pending_label_matches', []))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evaluation_dir', type=Path)
    parser.add_argument('--reference-cases', type=Path, required=True)
    parser.add_argument('--diagnostic', type=Path, required=True)
    parser.add_argument('--listening-review', type=Path, required=True)
    parser.add_argument('--recordings', nargs='*')
    parser.add_argument('--nearby-chars', type=int, default=NEARBY_CHARS)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    changes = load_changes(args.evaluation_dir, set(args.recordings) if args.recordings else None)
    events = consolidate(changes, args.nearby_chars)
    unmatched_reference = attach_reference_cases(events, read_rows(args.reference_cases))
    unmatched_listening = attach_listening(events, json.loads(args.listening_review.read_text(encoding='utf-8')),
                                           json.loads(args.diagnostic.read_text(encoding='utf-8')))
    for event in events:
        event['review_status'] = classify(event)
    events.sort(key=lambda e: (e['review_status'], e['recording'], e['character_offset']))
    args.output.mkdir(parents=True)
    with (args.output / 'events.csv').open('w', encoding='utf-8-sig', newline='') as target:
        writer = csv.DictWriter(target, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(flat(e) for e in events)
    inputs = {'reference_cases': args.reference_cases, 'diagnostic': args.diagnostic,
              'listening_review': args.listening_review, 'script': Path(__file__)}
    inputs.update({f'changes/{name}': args.evaluation_dir / name / 'changed-boundaries.csv' for name in changes})
    result = {
        'scope': 'Review worklist built from changed boundaries and existing labels. Not error counts, precision or recall.',
        'raw_change_rows': sum(len(rows) for rows in changes.values()),
        'parameters': {'nearby_chars': args.nearby_chars, 'time_tolerance_seconds': TIME_TOLERANCE},
        'inputs_sha256': {name: sha256(path) for name, path in inputs.items()},
        'summary': summarize(events),
        'labels_matching_no_change': {'reference_cases': unmatched_reference, 'listening_results': unmatched_listening},
        'connected_label_sources': ['reference-confirmed-cases csv', 'one utterance-window-review export'],
        'not_connected': ['other earlier listening conclusions', 'final subtitle validation',
                          'cut-position judgements (no input records them)'],
        'limitations': [
            'Statuses are priorities over the connected label files only, not a tiering of all existing evidence.',
            'A label with several candidate events, or a time match without matching text, stays unattached; every event it could refer to is marked pending.',
            'Layers merge only when offset and both contexts match; otherwise events stay separate.',
            'Nearby opposite changes are clues for reading together; they are not evidence of one moved cut.',
            'Reference relations and listening relations are separate fields; neither says the cut position is right.',
            'Replay compares all changes in three modules, not individual rules.',
            'Labels matching no change are positions where the replay did not change a boundary.'],
        'events': events}
    (args.output / 'events.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'raw_change_rows': result['raw_change_rows'], **result['summary']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
