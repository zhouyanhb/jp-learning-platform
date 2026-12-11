"""Compare each cue's time range with its sentence and with the words its text covers.

Read-only diagnostic for the final listening JSON (schema 1.8: cues carry
``source_sentence_index``, ``start_char`` and ``end_char``; learning words carry
``source_start_char``/``source_end_char``). A cue is the unit the app plays when a
subtitle is clicked or repeated, so its time range should cover the speech of its text.

Per sentence, issues are:

* ``cue_starts_before/after_sentence``, ``cue_ends_before/after_sentence``: the first or last
  cue leaves the sentence range (for example a display duration limit).
* ``cue_gap``: consecutive cues of one sentence that do not touch.
* ``cue_starts_after_word`` / ``cue_ends_before_word``: a cue contains the first (or last)
  character of a learning word but starts after (or stops before) that word's aligned time.
  A word split over two cues is checked only where its start or end character lies: the first
  cue must reach the word start, the last must reach the word end. Words without a source
  range, a time, or with estimated timing are counted, not checked.
* ``long_word_candidate``: a word whose aligned span is at least ``--long-gap-seconds``.
  Forced alignment often stretches a word across a pause, so this is a time anomaly to listen
  to, not proof of silence or of where it lies.
* ``long_word_gap_candidate``: two consecutive words with at least that much time between them.

Nothing here decides what is correct: sentence and word times come from alignment and may
themselves be wrong, and passing only means cue times cover the aligned word times, not that
the real speech is complete or free of the neighbouring sentence. Counts describe one run and
are not error rates.

    python -m jp_learning_platform.cue_sentence_time_audit output.json \
        --output-csv rows.csv --output-summary summary.json
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys

from jp_learning_platform.domain.subtitle_source import matches_source_slice

TOLERANCE = 0.05


def _sentences(document):
    sentences = {}
    counts = Counter()
    for segment in document.get('segments', []):
        for sentence in segment.get('sentences', []):
            if 'index' in sentence:
                if (not isinstance(sentence['index'], int) or isinstance(sentence['index'], bool)
                        or sentence['index'] < 0):
                    raise ValueError('Sentence index must be a non-negative integer')
                if sentence['index'] in sentences:
                    raise ValueError(f"Duplicate sentence index: {sentence['index']}")
                sentences[sentence['index']] = sentence
            else:
                counts['sentences_without_index'] += 1
    return sentences, counts


def _valid_range(start, end, length):
    return (isinstance(start, int) and not isinstance(start, bool)
            and isinstance(end, int) and not isinstance(end, bool)
            and 0 <= start < end <= length)


def _valid_time(start, end):
    return (isinstance(start, (int, float)) and not isinstance(start, bool)
            and isinstance(end, (int, float)) and not isinstance(end, bool)
            and math.isfinite(start) and math.isfinite(end) and 0 <= start <= end)


def _cue_matches_source(cue, sentence_text):
    a, b = cue.get('start_char'), cue.get('end_char')
    return (_valid_range(a, b, len(sentence_text)) and isinstance(cue.get('text'), str)
            and matches_source_slice(cue['text'], sentence_text[a:b]))


def _word_coverage(items, sentence, tolerance, counts):
    """Audit source mapping before comparing a word's aligned endpoints."""
    issues, details = [], []
    text = sentence['text']
    learning_words = sentence.get('learning_words')
    if not isinstance(learning_words, list):
        counts['sentences_without_learning_words'] += 1
        return [], []
    if not learning_words:
        counts['sentences_without_learning_words'] += 1
        return [], []
    for word_index, word in enumerate(learning_words):
        counts['learning_words_total'] += 1
        if not isinstance(word, dict):
            counts['learning_words_not_checked_invalid_record'] += 1
            issues.append('learning_word_not_checked')
            details.append(f'word {word_index}: invalid record')
            continue
        a, b = word.get('source_start_char'), word.get('source_end_char')
        start, end = word.get('start_seconds'), word.get('end_seconds')
        reason = None
        if a is None or b is None or start is None or end is None:
            reason = 'no_range_or_time'
        elif not _valid_range(a, b, len(text)):
            reason = 'invalid_range'
        elif (not _valid_time(start, end)
              or start < sentence['start_seconds'] - tolerance
              or end > sentence['end_seconds'] + tolerance):
            reason = 'invalid_time'
        elif not isinstance(word.get('text'), str) or ''.join(text[a:b].split()) != ''.join(word['text'].split()):
            reason = 'source_text_mismatch'
        elif word.get('timing_estimated') is True:
            reason = 'estimated_time'
        elif word.get('timing_estimated') is not False:
            reason = 'timing_unknown'
        if reason:
            counts[f'learning_words_not_checked_{reason}'] += 1
            issues.append('learning_word_not_checked')
            details.append(f"word {word_index} {word.get('text', '')!r}: {reason}")
            continue
        overlapping = [cue for cue in items
                       if _cue_matches_source(cue, text)
                       and cue['start_char'] < b and cue['end_char'] > a]
        overlapping.sort(key=lambda cue: (cue['start_char'], cue['end_char']))
        cursor = a
        for cue in overlapping:
            lo, hi = max(a, cue['start_char']), min(b, cue['end_char'])
            if lo != cursor:
                break
            cursor = hi
        else:
            if cursor == b and overlapping:
                first, last = overlapping[0], overlapping[-1]
                if all(_valid_time(cue.get('start_seconds'), cue.get('end_seconds')) for cue in overlapping):
                    counts['learning_words_checked'] += 1
                    counts['learning_words_checked_full' if len(overlapping) == 1
                           else 'learning_words_checked_partial'] += 1
                    issue_count = len(issues)
                    # A time point belongs to the cue only when both cue edges
                    # enclose it. Checking one edge alone misses empty coverage.
                    for cue, point, endpoint in ((first, start, 'start'), (last, end, 'end')):
                        cue_start, cue_end = cue['start_seconds'], cue['end_seconds']
                        if point < cue_start - tolerance:
                            issue = 'cue_starts_after_word'
                            amount = cue_start - point
                            description = 'starts'
                        elif point > cue_end + tolerance:
                            issue = 'cue_ends_before_word'
                            amount = point - cue_end
                            description = 'ends'
                        else:
                            continue
                        issues.append(issue)
                        details.append(f"cue {cue.get('index')} {description} {amount:.3f}s "
                                       f"{'after' if description == 'starts' else 'before'} "
                                       f"word '{word.get('text', '')}' {endpoint}s")
                    counts['learning_words_checked_with_issues' if len(issues) > issue_count
                           else 'learning_words_checked_without_issues'] += 1
                    continue
        counts['learning_words_not_checked_unmapped'] += 1
        issues.append('learning_word_not_checked')
        details.append(f"word {word_index} {word.get('text', '')!r}: unmapped or ambiguous cue range/time")
    return issues, details


def _reviewed_cues(document, artifact, audio_path):
    """Verify provenance before annotating; never remove an underlying issue."""
    if artifact.get('stage') != 'reviewed-subtitle-timing' or artifact.get('status') != 'succeeded':
        raise ValueError('Expected a successful reviewed-subtitle-timing artifact')
    if (not isinstance(document.get('run_id'), str) or not document['run_id']
            or artifact.get('context', {}).get('run_id') != document['run_id']):
        raise ValueError('Reviewed timing artifact and output run IDs differ')
    digest = hashlib.sha256()
    with Path(audio_path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    if artifact.get('data', {}).get('audio_sha256') != digest.hexdigest():
        raise ValueError('Reviewed timing artifact and audio SHA-256 differ or are unavailable')
    saved = artifact.get('context', {}).get('document', {}).get('subtitles')
    cues = document.get('subtitles')
    if not isinstance(saved, list) or not isinstance(cues, list) or len(saved) != len(cues):
        raise ValueError('Reviewed timing artifact and output subtitles differ')
    for source, cue in zip(saved, cues):
        timing = source.get('time_range', {})
        if any(source.get(k) != cue.get(k) for k in ('index', 'text', 'source_sentence_index', 'start_char', 'end_char')) or any(
                timing.get(k) != cue.get(k) for k in ('start_seconds', 'end_seconds')):
            raise ValueError('Reviewed timing artifact and output subtitles differ')
    indexes = set()
    for decision in artifact.get('data', {}).get('decisions', []):
        if decision.get('status') != 'applied':
            continue
        from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage
        try:
            _, _, reviewed_start, reviewed_end = ReviewedSubtitleTimingStage.reviewed_times(decision)
        except (TypeError, ValueError) as error:
            raise ValueError('Invalid applied timing decision') from error
        matches = [cue for cue in cues if cue.get('index') == decision.get('subtitle_index')
                   and cue.get('text') == decision.get('text')
                   and abs(cue.get('start_seconds', -1) - reviewed_start) < .001
                   and abs(cue.get('end_seconds', -1) - reviewed_end) < .001]
        if len(matches) != 1:
            raise ValueError('Applied timing decision does not match a unique output subtitle')
        indexes.add(matches[0]['index'])
    return indexes


def audit(document, *, long_gap_seconds=2.0, tolerance=TOLERANCE, reviewed_timing_artifact=None, reviewed_audio_path=None):
    if (not isinstance(document, dict) or not isinstance(document.get('subtitles'), list)
            or not isinstance(document.get('segments'), list)):
        raise ValueError('Expected a final listening JSON with segments and subtitles')
    if not _valid_time(0, tolerance) or not _valid_time(0, long_gap_seconds) or long_gap_seconds == 0:
        raise ValueError('Tolerance must be finite and non-negative; long gap must be finite and positive')
    if (reviewed_timing_artifact is None) != (reviewed_audio_path is None):
        raise ValueError('Reviewed timing artifact and audio are both required')
    reviewed = (_reviewed_cues(document, reviewed_timing_artifact, reviewed_audio_path)
                if reviewed_timing_artifact is not None else set())
    sentences, counts = _sentences(document)
    counts['reviewed_timing_cues_verified'] = len(reviewed)
    if counts['sentences_without_index']:
        raise ValueError('Every sentence needs a document-level index')
    if document['subtitles'] and not sentences:
        raise ValueError('Sentences carry no index; this needs a listening JSON with schema 1.6 or later')
    for key in ('learning_words_total', 'learning_words_checked', 'learning_words_checked_full',
                'learning_words_checked_partial', 'learning_words_checked_with_issues',
                'learning_words_checked_without_issues', 'learning_words_not_checked_no_range_or_time',
                'learning_words_not_checked_invalid_range', 'learning_words_not_checked_invalid_time',
                'learning_words_not_checked_source_text_mismatch', 'learning_words_not_checked_estimated_time',
                'learning_words_not_checked_timing_unknown', 'learning_words_not_checked_unmapped',
                'learning_words_not_checked_invalid_record', 'sentences_without_learning_words',
                'sentences_without_raw_words', 'raw_words_not_checked_invalid_time'):
        counts[key] += 0
    cues = defaultdict(list)
    for cue in document['subtitles']:
        if not isinstance(cue, dict):
            raise ValueError('Subtitle must be an object')
        counts['cues'] += 1
        index = cue.get('source_sentence_index')
        if index is None:
            counts['cues_without_source_sentence'] += 1
        elif index not in sentences:
            counts['cues_with_dangling_sentence_index'] += 1
        elif not _valid_time(cue.get('start_seconds'), cue.get('end_seconds')):
            counts['cues_with_invalid_time'] += 1
        elif cue.get('start_char') is None or cue.get('end_char') is None:
            counts['cues_without_char_range'] += 1
            cues[index].append(cue)
        else:
            if not _valid_range(cue['start_char'], cue['end_char'], len(sentences[index]['text'])):
                counts['cues_with_invalid_char_range'] += 1
            elif not _cue_matches_source(cue, sentences[index]['text']):
                counts['cues_with_source_text_mismatch'] += 1
            cues[index].append(cue)
    counts['sentences'] = len(sentences)
    rows = []
    for index in sorted(sentences):
        sentence = sentences[index]
        items = sorted(cues.get(index, []), key=lambda cue: (
            cue['start_char'] if isinstance(cue.get('start_char'), int) else -1))
        start, end = sentence.get('start_seconds'), sentence.get('end_seconds')
        if not _valid_time(start, end):
            raise ValueError(f'Invalid sentence time: {index}')
        if not items:
            counts['sentences_without_cues'] += 1
            word_issues, details = _word_coverage([], sentence, tolerance, counts)
            issues = ['sentence_without_cues', *dict.fromkeys(word_issues)]
            for issue in issues:
                counts[issue] += 1
            if details:
                rows.append({'sentence_index': index, 'text': sentence['text'], 'cue_count': 0,
                             'sentence_start': start, 'sentence_end': end,
                             'coverage_detail': '; '.join(details), 'issues': ' '.join(issues),
                             'human_label': '', 'review_note': ''})
            continue
        issues = []
        first_start, last_end = items[0]['start_seconds'], items[-1]['end_seconds']
        if start - first_start > tolerance:
            issues.append('cue_starts_before_sentence')
        elif first_start - start > tolerance:
            issues.append('cue_starts_after_sentence')
        if end - last_end > tolerance:
            issues.append('cue_ends_before_sentence')
        elif last_end - end > tolerance:
            issues.append('cue_ends_after_sentence')
        gaps = [nxt['start_seconds'] - cur['end_seconds'] for cur, nxt in zip(items, items[1:])]
        if any(abs(gap) > tolerance for gap in gaps):
            issues.append('cue_gap')
        word_issues, details = _word_coverage(items, sentence, tolerance, counts)
        issues.extend(dict.fromkeys(word_issues))
        words = sentence.get('words')
        if not isinstance(words, list) or not words:
            counts['sentences_without_raw_words'] += 1
            words = []
        longest = None
        for position, word in enumerate(words):
            if not isinstance(word, dict) or not _valid_time(word.get('start_seconds'), word.get('end_seconds')):
                counts['raw_words_not_checked_invalid_time'] += 1
                continue
            span = word['end_seconds'] - word['start_seconds']
            if longest is None or span > longest[0]:
                longest = (span, word.get('text', ''), position)
        widest = None
        for position, (cur, nxt) in enumerate(zip(words, words[1:])):
            if (not isinstance(cur, dict) or not isinstance(nxt, dict)
                    or not _valid_time(cur.get('start_seconds'), cur.get('end_seconds'))
                    or not _valid_time(nxt.get('start_seconds'), nxt.get('end_seconds'))):
                continue
            gap = nxt['start_seconds'] - cur['end_seconds']
            if widest is None or gap > widest[0]:
                widest = (gap, position)
        if longest is not None and longest[0] >= long_gap_seconds:
            issues.append('long_word_candidate')
        if widest is not None and widest[0] >= long_gap_seconds:
            issues.append('long_word_gap_candidate')
        for issue in issues:
            counts[issue] += 1
        if not issues:
            continue
        reviewed_indexes = [cue['index'] for cue in items if cue.get('index') in reviewed]
        if reviewed_indexes:
            counts['sentences_with_reviewed_timing'] += 1
        rows.append({
            'sentence_index': index, 'text': sentence['text'], 'cue_count': len(items),
            'sentence_start': start, 'sentence_end': end,
            'first_cue_start': first_start, 'last_cue_end': last_end,
            'end_shortfall_seconds': round(end - last_end, 3),
            'longest_word': longest[1] if longest else '',
            'longest_word_seconds': round(longest[0], 3) if longest else '',
            'longest_word_position': longest[2] if longest else '',
            'max_word_gap_seconds': round(widest[0], 3) if widest else '',
            'max_word_gap_after_position': widest[1] if widest else '',
            'coverage_detail': '; '.join(details), 'reviewed_timing_cue_indexes': ' '.join(map(str, reviewed_indexes)),
            'issues': ' '.join(issues), 'human_label': '', 'review_note': ''})
    summary = {'counts': dict(counts), 'long_gap_seconds': long_gap_seconds, 'tolerance': tolerance,
               'note': 'Descriptive counts for one output. Sentence and word times come from alignment and can '
                       'themselves be wrong; a long_word or long_word_gap candidate is a time anomaly to listen to, '
                       'not proof of silence or of its position. Checked words cover aligned endpoint times only; '
                       'unchecked words and absent learning words cannot be considered passing. Cross-cue '
                       'endpoints do not locate individual character sounds. Not an error rate.'}
    return rows, summary


FIELDS = ['sentence_index', 'issues', 'text', 'cue_count', 'sentence_start', 'sentence_end', 'first_cue_start',
          'last_cue_end', 'end_shortfall_seconds', 'longest_word', 'longest_word_seconds',
          'longest_word_position', 'max_word_gap_seconds', 'max_word_gap_after_position', 'coverage_detail',
          'reviewed_timing_cue_indexes', 'human_label', 'review_note']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('output_json', type=Path)
    parser.add_argument('--output-csv', type=Path, required=True)
    parser.add_argument('--output-summary', type=Path, required=True)
    parser.add_argument('--long-gap-seconds', type=float, default=2.0,
                        help='Minimum word duration or aligned gap reported as a time anomaly')
    parser.add_argument('--tolerance', type=float, default=TOLERANCE,
                        help='Allowed endpoint difference in seconds (default: %(default)s)')
    parser.add_argument('--reviewed-timing-artifact', type=Path)
    parser.add_argument('--reviewed-audio', type=Path)
    args = parser.parse_args(argv)
    if not math.isfinite(args.long_gap_seconds) or args.long_gap_seconds <= 0:
        parser.error('--long-gap-seconds must be positive')
    if not math.isfinite(args.tolerance) or args.tolerance < 0:
        parser.error('--tolerance must be finite and non-negative')
    if args.output_csv.resolve() == args.output_summary.resolve():
        parser.error('CSV and summary output paths must differ')
    for path in (args.output_csv, args.output_summary):
        if path.exists():
            parser.error(f'{path} already exists; choose a new path')
    document = json.loads(args.output_json.read_text(encoding='utf-8'))
    try:
        artifact = json.loads(args.reviewed_timing_artifact.read_text(encoding='utf-8')) if args.reviewed_timing_artifact else None
        rows, summary = audit(document, long_gap_seconds=args.long_gap_seconds, tolerance=args.tolerance,
                              reviewed_timing_artifact=artifact, reviewed_audio_path=args.reviewed_audio)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    summary['schema_version'] = document.get('schema_version')
    for path in (args.output_csv, args.output_summary):
        path.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open('x', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    with args.output_summary.open('x', encoding='utf-8') as file:
        json.dump(summary, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write('\n')
    print(f"Wrote {args.output_csv} ({len(rows)} sentences with issues) and {args.output_summary}")
    for key, value in sorted(summary['counts'].items()):
        print(f'  {key}: {value}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
