"""Read-only replay of the alignment-tail repair on a saved stage artifact.

Use the artifact of the stage that runs *immediately before* ``alignment-tail-repair`` in the
same run (sentence boundaries already resolved). An earlier artifact such as ``02_align``
still holds Whisper segments, so a word that is sentence-final after boundary resolution may
be mid-sentence there and would not be examined.

The production decision functions are imported from ``alignment_tail_repairer`` (outlier test,
baseline, minimum shortening, detection window), not copied. Each examined word reports:

* ``production_default_would_change``: the production rule with its default thresholds and
  the detector result: ``True``, ``False`` or ``unknown`` (the rule's conditions hold but the
  audio check could not be made, so nothing is confirmed). Compare it with the real stage's
  decisions through ``--production-decisions`` before trusting any other column.
* ``experiment_would_change`` / ``suggested_end``: the same rule with the thresholds passed
  on this run, also ``unknown`` when the audio check failed. Only an experiment; it is not the
  production rule when thresholds differ.
* ``detector``: ``quiet_tail_found``; ``no_candidate_in_decoded_audio`` (audio decoded but
  no sustained quiet interval, or too short or too quiet to judge); ``detection_failed``
  (the audio could not be decoded: missing ffmpeg, timeout, bad file or window);
  ``audio_unavailable`` (no audio given); ``not_run`` (no condition asked for it).
* the comparison with real decisions is ``match`` only when every provenance check passes
  (same run and source, successful stages, a known predecessor stage, every word and sentence
  of the input equal to the repair output apart from the recorded repairs, audio file name agrees), no examined candidate is ``unknown``, no key is
  ambiguous, and the two sets of decisions are equal. Otherwise it is ``mismatch`` or
  ``not_verified``; a match only shows the replay reproduces this run's production decisions,
  not that the times are right.
* the next spoken word, searched across sentences and segments, with its location and the
  gap to it. These are alignment times, not verified speech boundaries.

Scopes: ``sentence_final`` is the last spoken word, the only one production examines;
``mid_sentence`` lists other words of at least ``--mid-min-duration`` as a probe (its
``experiment_would_change`` is not a rule production applies; see ``interpretation``), which says
nothing about shorter mid-sentence anomalies or about cue cut points inside a sentence.
A missing ``suggested_end`` does not mean normal; a suggestion is not proof of correctness.

    python -m jp_learning_platform.tail_repair_replay <stage artifact.json> \
        --audio source.mp3 --production-decisions <alignment-tail-repair artifact.json> \
        --output-csv rows.csv --output-summary summary.json
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

from jp_learning_platform.infrastructure.alignment_tail_repairer import (
    EARLIEST_END_OFFSET_SECONDS, MAX_DETECTION_WINDOW_SECONDS, MIN_SHORTENING_SECONDS,
    AudioAlignmentTailRepairer, accepts_detected_end, baseline_per_character, is_outlier_word,
    lexical_indexes,
)

_DEFAULTS = AudioAlignmentTailRepairer()
DEFAULT_MIN_DURATION = _DEFAULTS.minimum_duration_seconds
DEFAULT_OUTLIER_RATIO = _DEFAULTS.outlier_ratio
DEFAULT_MID_MIN_DURATION = 3.0


def default_probe(audio_path, start, end, earliest_end):
    """(state, detected end) using the production decoder and quiet-tail detector."""
    from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window, quiet_tail_end
    samples = decode_audio_window(Path(audio_path), start, end)
    if samples is None:
        return 'detection_failed', None
    detected = quiet_tail_end(samples, start, end, earliest_end)
    return ('quiet_tail_found', detected) if detected is not None else ('no_candidate_in_decoded_audio', None)


def _times(word):
    time_range = word['time_range']
    return time_range['start_seconds'], time_range['end_seconds']


def _flatten(document):
    """Every word in document order with its sentence, segment and spoken flag."""
    flat = []
    for segment in document['segments']:
        for sentence_number, sentence in enumerate(segment['sentences']):
            spoken = set(lexical_indexes([w['text'] for w in sentence['words']]))
            for index, word in enumerate(sentence['words']):
                flat.append({'segment': segment.get('position'), 'sentence': sentence_number, 'sentence_ref': sentence,
                             'index': index, 'word': word, 'spoken': index in spoken,
                             'last_spoken': bool(spoken) and index == max(spoken)})
    return flat


UNKNOWN = 'unknown'
_UNCHECKED = ('audio_unavailable', 'detection_failed')


def _verdict(conditions_met, state, accepted):
    """True / False / 'unknown': a failed or missing audio check never counts as 'no change'."""
    if not conditions_met:
        return False
    if state in _UNCHECKED:
        return UNKNOWN
    return bool(accepted)


def _next_spoken(flat, position):
    here = flat[position]
    for other in flat[position + 1:]:
        if other['spoken']:
            if other['segment'] != here['segment']:
                where = 'next_segment'
            elif other['sentence'] != here['sentence']:
                where = 'next_sentence'
            else:
                where = 'same_sentence'
            return other, where
    return None, ''


def replay(document, audio_path=None, *, min_duration=DEFAULT_MIN_DURATION, outlier_ratio=DEFAULT_OUTLIER_RATIO,
           min_shortening=MIN_SHORTENING_SECONDS, mid_min_duration=DEFAULT_MID_MIN_DURATION, probe=None):
    probe = probe or default_probe
    audio_ok = audio_path is not None and Path(audio_path).is_file()
    flat = _flatten(document)
    rows, counts = [], Counter()
    for position, item in enumerate(flat):
        if not item['spoken']:
            continue
        sentence, index = item['sentence_ref'], item['index']
        words = sentence['words']
        scope = 'sentence_final' if item['last_spoken'] else 'mid_sentence'
        start, end = _times(item['word'])
        duration, length = end - start, len(item['word']['text'])
        if scope == 'mid_sentence' and duration < mid_min_duration:
            continue
        spoken = lexical_indexes([w['text'] for w in words])
        baseline = baseline_per_character(
            [(_times(words[i])[1] - _times(words[i])[0], len(words[i]['text'])) for i in spoken if i != index])
        ratio = duration / max(1, length) / baseline
        default_ok = scope == 'sentence_final' and is_outlier_word(
            duration, length, baseline, DEFAULT_MIN_DURATION, DEFAULT_OUTLIER_RATIO)
        experiment_ok = (is_outlier_word(duration, length, baseline, min_duration, outlier_ratio)
                         if scope == 'sentence_final' else True)
        reasons = []
        if scope == 'sentence_final':
            if duration < min_duration:
                reasons.append('duration_below_minimum')
            if ratio < outlier_ratio:
                reasons.append('ratio_below_threshold')
        state, detected = 'not_run', None
        if default_ok or experiment_ok:
            if not audio_ok:
                state = 'audio_unavailable'
            else:
                state, detected = probe(audio_path, start, min(end, start + MAX_DETECTION_WINDOW_SECONDS),
                                        start + EARLIEST_END_OFFSET_SECONDS)
        default_change = _verdict(default_ok, state, accepts_detected_end(start, end, detected))
        experiment_change = _verdict(experiment_ok, state, accepts_detected_end(start, end, detected, min_shortening))
        if experiment_ok and experiment_change is not True:
            if detected is not None:
                reasons.append('shortening_below_minimum' if detected > start else 'detected_end_before_word')
            else:
                reasons.append(state)
        following, where = _next_spoken(flat, position)
        counts[scope] += 1
        if experiment_change is True:
            counts[f'{scope}_with_suggested_end'] += 1
        if default_change is True:
            counts['production_default_would_change'] += 1
        if default_change == UNKNOWN or experiment_change == UNKNOWN:
            counts['candidates_with_unchecked_audio'] += 1
        counts[f'detector_{state}'] += 1
        next_start = None if following is None else _times(following['word'])[0]
        rows.append({
            'segment': item['segment'], 'sentence': item['sentence'], 'scope': scope,
            'text': sentence['text'], 'word': item['word']['text'], 'word_index': index,
            'start_seconds': start, 'end_seconds': end, 'duration_seconds': round(duration, 3),
            'ratio_to_baseline': round(ratio, 2), 'baseline_per_char': round(baseline, 3),
            'detector': state, 'detected_end': '' if detected is None else round(detected, 3),
            'shortening_seconds': '' if detected is None else round(end - detected, 3),
            'production_default_would_change': default_change,
            'experiment_would_change': experiment_change,
            'suggested_end': round(detected, 3) if experiment_change is True else '',
            'not_changed_because': '' if experiment_change is True else ' '.join(dict.fromkeys(reasons)),
            'next_word': '' if following is None else following['word']['text'],
            'next_location': where,
            'next_segment': '' if following is None else following['segment'],
            'next_start_seconds': '' if next_start is None else next_start,
            'gap_to_next_seconds': '' if next_start is None else round(next_start - end, 3),
            'interpretation': ('production_rule_candidate' if scope == 'sentence_final'
                               else 'probe_only_production_never_examines_mid_sentence_words'),
            'human_label': '', 'review_note': ''})
    return rows, counts


def decisions_from_artifact(data):
    """Decision records of an ``alignment-tail-repair`` stage artifact."""
    payload = data.get('data')
    if isinstance(payload, dict):
        payload = payload.get('decisions')
    if not isinstance(payload, list) or any('repaired_end_seconds' not in item for item in payload):
        raise ValueError('Expected an alignment-tail-repair artifact with a decisions list in data')
    return payload


def _row_key(row):
    return (row['segment'], row['text'], row['word_index'], round(row['start_seconds'], 3), round(row['end_seconds'], 3))


def _decision_key(decision):
    return (decision['segment_position'], decision['text'], decision['word_index'],
            round(decision.get('original_start_seconds', float('nan')), 3),
            round(decision.get('original_end_seconds', float('nan')), 3))


def compare_decisions(rows, decisions, tolerance=0.001):
    """Match the replay's default-rule changes against the real stage's decisions.

    Keys include the word's original start and end, so repeated sentences cannot overwrite each
    other; a key that still occurs twice on either side is reported as ambiguous, not matched.
    """
    replay_groups, real_groups = defaultdict(list), defaultdict(list)
    for row in rows:
        if row['production_default_would_change'] is True:
            replay_groups[_row_key(row)].append(row['detected_end'])
    for decision in decisions:
        real_groups[_decision_key(decision)].append(decision['repaired_end_seconds'])
    ambiguous = sorted({k for g in (replay_groups, real_groups) for k, v in g.items() if len(v) > 1}, key=str)
    usable = [k for k in set(replay_groups) & set(real_groups) if k not in ambiguous]
    end_differs = [k for k in usable if abs(replay_groups[k][0] - real_groups[k][0]) > tolerance]
    unchecked = [_row_key(r) for r in rows if r['production_default_would_change'] == UNKNOWN]
    only_replay = sorted((k for k in replay_groups if k not in real_groups), key=str)
    only_real = sorted((k for k in real_groups if k not in replay_groups), key=str)
    return {'production_decisions': len(decisions), 'replay_default_changes': sum(len(v) for v in replay_groups.values()),
            'matched': len(usable) - len(end_differs),
            'matched_but_end_differs': [list(k) for k in sorted(end_differs, key=str)],
            'only_in_replay': [list(k) for k in only_replay], 'only_in_production': [list(k) for k in only_real],
            'ambiguous_keys': [list(k) for k in ambiguous],
            'unchecked_candidates': [list(k) for k in unchecked]}


def _check(name, status, detail=''):
    return {'name': name, 'status': status, 'detail': detail}


PREDECESSOR_STAGES = ('question-punctuation-candidates', 'punctuation-attribution', 'sentence-boundary-resolution')
LATER_STAGES = ('alignment-tail-repair', 'transcript-anomaly-isolation', 'word-normalization', 'subtitle-builder',
                'subtitle-display-normalization', 'subtitle-merger', 'readability-optimizer', 'subtitle-validator',
                'subtitle-writer')
TIME_TOLERANCE = 1e-6


def _same_time(a, b):
    return a is not None and b is not None and abs(a - b) <= TIME_TOLERANCE


def check_lineage(before, after, decisions):
    """Word-by-word proof that ``after`` is ``before`` plus exactly the recorded repairs.

    Unrepaired sentences must be identical (text, every word's text and times, sentence range,
    learning words). A repaired sentence must differ only as the repairer does: the repaired
    word keeps its text and start and ends at ``repaired_end_seconds``, words after it collapse
    to that time, the sentence ends there and its learning words are cleared.

    A decision belongs to the sentence whose word at ``word_index`` has exactly the decision's
    original start and end, so repeated identical sentences are told apart by time. A sentence
    that two decisions claim, or a decision that two sentences could claim, is ambiguous and
    reported rather than guessed; every decision must be used exactly once.
    """
    problems = []
    decisions = list(decisions)
    claims = [[] for _ in decisions]
    if len(before) != len(after):
        return ['segment count differs']
    for x, y in zip(before, after):
        position = x.get('position')
        if len(x['sentences']) != len(y['sentences']):
            problems.append(f'segment {position}: sentence count differs')
            continue
        for p, q in zip(x['sentences'], y['sentences']):
            tag = f"segment {position} '{p['text'][:10]}'"
            if p['text'] != q['text'] or len(p['words']) != len(q['words']):
                problems.append(f'{tag}: text or word count differs')
                continue
            hits = []
            for number, decision in enumerate(decisions):
                index = decision['word_index']
                if (decision['segment_position'] == position and decision['text'] == p['text']
                        and 0 <= index < len(p['words'])
                        and _same_time(decision.get('original_start_seconds'), _times(p['words'][index])[0])
                        and _same_time(decision.get('original_end_seconds'), _times(p['words'][index])[1])):
                    hits.append(number)
                    claims[number].append(tag)
            if len(hits) > 1:
                problems.append(f'{tag}: ambiguous, {len(hits)} decisions match this sentence and word times')
                continue
            repaired_index = decisions[hits[0]]['word_index'] if hits else None
            repaired_end = decisions[hits[0]]['repaired_end_seconds'] if hits else None
            for index, (u, v) in enumerate(zip(p['words'], q['words'])):
                if u['text'] != v['text']:
                    problems.append(f"{tag}: word {index} text '{u['text']}' vs '{v['text']}'")
                    continue
                (us, ue), (vs, ve) = _times(u), _times(v)
                if repaired_index is not None and index == repaired_index:
                    ok = _same_time(us, vs) and _same_time(repaired_end, ve)
                elif repaired_index is not None and index > repaired_index:
                    ok = _same_time(repaired_end, vs) and _same_time(repaired_end, ve)
                else:
                    ok = _same_time(us, vs) and _same_time(ue, ve)
                if not ok:
                    problems.append(f"{tag}: word {index} '{u['text']}' times {us}-{ue} vs {vs}-{ve}")
            ranges = (p.get('time_range'), q.get('time_range'))
            if any(ranges):
                if None in ranges:
                    problems.append(f'{tag}: sentence time range present on one side only')
                else:
                    end = repaired_end if repaired_index is not None else ranges[0]['end_seconds']
                    if not (_same_time(ranges[0]['start_seconds'], ranges[1]['start_seconds'])
                            and _same_time(end, ranges[1]['end_seconds'])):
                        problems.append(f'{tag}: sentence time range differs')
            expected_learning = [] if repaired_index is not None else p.get('learning_words', [])
            if (q.get('learning_words', [])) != expected_learning:
                problems.append(f'{tag}: learning words differ')
    for number, decision in enumerate(decisions):
        where = f"segment {decision['segment_position']} word {decision['word_index']}"
        if not claims[number]:
            problems.append(f'decision for {where} matches no input sentence with those original times')
        elif len(claims[number]) > 1:
            problems.append(f'decision for {where} is ambiguous: {len(claims[number])} identical sentences match it')
    return problems


def _check(name, status, detail=''):
    return {'name': name, 'status': status, 'detail': detail}


def check_provenance(input_data, repair_data, audio_path=None, decisions=()):
    """Checks that the two artifacts and the audio describe one run; ``pass``, ``fail`` or ``unknown``."""
    checks = []
    for label, data in (('input', input_data), ('repair', repair_data)):
        status = data.get('status')
        checks.append(_check(f'{label}_stage_succeeded', 'pass' if status == 'succeeded' else 'fail', f'status={status!r}'))
    checks.append(_check('repair_artifact_is_alignment_tail_repair',
                         'pass' if repair_data.get('stage') == 'alignment-tail-repair' else 'fail',
                         f"stage={repair_data.get('stage')!r}"))
    stage = input_data.get('stage')
    if stage in PREDECESSOR_STAGES:
        status, detail = 'pass', f'{stage!r} can precede the repair stage'
    elif stage in LATER_STAGES:
        status, detail = 'fail', f'{stage!r} runs at or after the repair stage'
    else:
        status, detail = 'unknown', f'stage {stage!r} is not a known predecessor'
    checks.append(_check('input_stage_precedes_repair', status, detail))
    for field in ('run_name', 'source_path'):
        a, b = input_data.get(field), repair_data.get(field)
        status = 'unknown' if a is None or b is None else ('pass' if a == b else 'fail')
        checks.append(_check(f'same_{field}', status, f'{a!r} vs {b!r}'))
    if audio_path is not None and repair_data.get('source_path'):
        same = Path(audio_path).stem == Path(repair_data['source_path']).stem
        checks.append(_check('audio_file_name_matches_run_source', 'pass' if same else 'unknown',
                             f"{Path(audio_path).name} vs {Path(repair_data['source_path']).name}: file names only; "
                             'the audio content is not compared'))
    before = ((input_data.get('context') or {}).get('document') or {}).get('segments')
    after = ((repair_data.get('context') or {}).get('document') or {}).get('segments')
    if before is None or after is None:
        checks.append(_check('input_words_plus_decisions_equal_repair_output', 'unknown', 'a document is missing'))
    else:
        problems = check_lineage(before, after, decisions)
        checks.append(_check('input_words_plus_decisions_equal_repair_output', 'fail' if problems else 'pass',
                             '; '.join(problems[:3]) + (f' (+{len(problems) - 3} more)' if len(problems) > 3 else '')
                             or 'every word, sentence range and learning-word list matches the input apart from the '
                                'recorded repairs'))
    return checks


def comparison_status(comparison, checks):
    if any(c['status'] == 'fail' for c in checks):
        return 'not_verified'
    if comparison['unchecked_candidates'] or any(c['status'] == 'unknown' for c in checks):
        return 'not_verified'
    if comparison['ambiguous_keys']:
        return 'not_verified'
    equal = not (comparison['only_in_replay'] or comparison['only_in_production'] or comparison['matched_but_end_differs'])
    return 'match' if equal else 'mismatch'


FIELDS = ['segment', 'sentence', 'scope', 'word', 'start_seconds', 'end_seconds', 'duration_seconds',
          'ratio_to_baseline', 'detector', 'detected_end', 'shortening_seconds',
          'production_default_would_change', 'experiment_would_change', 'suggested_end',
          'not_changed_because', 'next_word', 'next_location', 'next_segment', 'next_start_seconds',
          'gap_to_next_seconds', 'interpretation', 'text', 'word_index', 'baseline_per_char', 'human_label',
          'review_note']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('artifact', type=Path)
    parser.add_argument('--audio', type=Path)
    parser.add_argument('--production-decisions', type=Path,
                        help='alignment-tail-repair stage artifact of the same run, to compare with the replay')
    parser.add_argument('--output-csv', type=Path, required=True)
    parser.add_argument('--output-summary', type=Path, required=True)
    parser.add_argument('--min-duration', type=float, default=DEFAULT_MIN_DURATION)
    parser.add_argument('--outlier-ratio', type=float, default=DEFAULT_OUTLIER_RATIO)
    parser.add_argument('--min-shortening', type=float, default=MIN_SHORTENING_SECONDS)
    parser.add_argument('--mid-min-duration', type=float, default=DEFAULT_MID_MIN_DURATION)
    args = parser.parse_args(argv)
    if min(args.min_duration, args.outlier_ratio, args.min_shortening, args.mid_min_duration) <= 0:
        parser.error('Thresholds must be positive')
    for path in (args.output_csv, args.output_summary):
        if path.exists():
            parser.error(f'{path} already exists; choose a new path')
    data = json.loads(args.artifact.read_text(encoding='utf-8'))
    document = (data.get('context') or {}).get('document')
    if not document or 'segments' not in document:
        parser.error('Expected a stage artifact with context.document.segments')
    if args.audio is not None and not args.audio.is_file():
        parser.error(f'Audio file not found: {args.audio}')
    if args.production_decisions is not None and args.audio is None:
        parser.error('--production-decisions needs --audio: the default rule cannot be replayed without it')
    rows, counts = replay(document, args.audio, min_duration=args.min_duration, outlier_ratio=args.outlier_ratio,
                          min_shortening=args.min_shortening, mid_min_duration=args.mid_min_duration)
    comparison, checks = None, None
    if args.production_decisions is not None:
        repair_data = json.loads(args.production_decisions.read_text(encoding='utf-8'))
        try:
            decisions = decisions_from_artifact(repair_data)
        except ValueError as error:
            parser.error(str(error))
        comparison = compare_decisions(rows, decisions)
        checks = check_provenance(data, repair_data, args.audio, decisions)
        comparison['provenance_checks'] = checks
        comparison['status'] = comparison_status(comparison, checks)
    summary = {'counts': dict(counts), 'thresholds': {
                   'min_duration': args.min_duration, 'outlier_ratio': args.outlier_ratio,
                   'min_shortening': args.min_shortening, 'mid_min_duration': args.mid_min_duration},
               'production_comparison': comparison,
               'provenance': {'decisions_artifact': None if args.production_decisions is None else str(args.production_decisions),
                              'decisions_sha256': None if args.production_decisions is None
                              else sha256(args.production_decisions.read_bytes()).hexdigest(),
                              'run_name': data.get('run_name'), 'source_path': data.get('source_path'),
                              'input_status': data.get('status'), 'artifact': str(args.artifact), 'artifact_sha256': sha256(args.artifact.read_bytes()).hexdigest(),
                              'stage': data.get('stage'), 'audio': None if args.audio is None else str(args.audio),
                              'audio_sha256': None if args.audio is None else sha256(args.audio.read_bytes()).hexdigest()},
               'note': 'Read-only replay. production_default_would_change uses production thresholds; '
                       'experiment_would_change and suggested_end use this run\'s thresholds and are experiments. '
                       'A suggested end is a candidate to listen to: the detector finds a sustained quiet interval, '
                       'not proof the word has ended; no suggestion does not mean the timing is normal. '
                       'Counts are not error rates.'}
    for path in (args.output_csv, args.output_summary):
        path.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open('x', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    with args.output_summary.open('x', encoding='utf-8') as file:
        json.dump(summary, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write('\n')
    print(f'Wrote {args.output_csv} ({len(rows)} examined words) and {args.output_summary}')
    for key, value in sorted(counts.items()):
        print(f'  {key}: {value}')
    if comparison is not None:
        print(f"  comparison status: {comparison['status']}; production decisions {comparison['production_decisions']}, "
              f"matched {comparison['matched']}, only in replay {len(comparison['only_in_replay'])}, "
              f"only in production {len(comparison['only_in_production'])}, "
              f"end differs {len(comparison['matched_but_end_differs'])}, ambiguous {len(comparison['ambiguous_keys'])}, "
              f"unchecked {len(comparison['unchecked_candidates'])}")
        for check in checks:
            if check['status'] != 'pass':
                print(f"  provenance {check['status']}: {check['name']} ({check['detail']})")
    return 0


if __name__ == '__main__':
    sys.exit(main())
