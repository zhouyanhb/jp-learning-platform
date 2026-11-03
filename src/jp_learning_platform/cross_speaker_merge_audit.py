"""Find subtitle cues or sentences that span two different speakers in a reference script.

The reference script labels turns (``男１：``, ``女：``). Each output unit is aligned to
the reference lines it covers; a unit that carries text from two lines with
different labelled speakers is a *candidate* mis-merge. This is read-only and
needs no model: it measures where the pipeline joins turns, so a fix can target
the stage that did it instead of adding more word lists.

Rows are review candidates. A reference line can itself hold several turns, an
output unit can be mis-aligned, and unaligned units are not examined, so the
counts are neither an error total nor a recall.

    python -m jp_learning_platform.cross_speaker_merge_audit \
        <output.json | stage artifact> <reference.md> \
        --output-csv merges.csv --output-summary merges.json
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata

from jp_learning_platform.homophone_reference_diff import SPEAKER_LABEL_PATTERN, align_sentence, fold

DIFFERENT_SPEAKERS = 'different_labelled_speakers'
LABELLED_VS_UNLABELLED = 'labelled_vs_unlabelled'
ALIGNMENT_UNCERTAIN = 'alignment_uncertain_repeated_text'

# 男, 女, 男１, 女2, 男性, A, Ｂ ... followed by a colon; anything else is not a speaker label.
DEFAULT_SPEAKER_PATTERN = SPEAKER_LABEL_PATTERN


def split_speaker(line, pattern):
    """(label or None, text without the label)."""
    match = pattern.match(line)
    if not match:
        return None, line
    return unicodedata.normalize('NFKC', match.group(1)), line[match.end():]


_CLOSING = {'「': '」', '『': '』', '“': '”', '‘': '’'}


def _quotation_contexts(raw):
    """Track the opening positions containing each character and remaining open quotes."""
    stack, contexts = [], []
    for position, char in enumerate(raw):
        if char == '"':
            if stack and stack[-1][0] == '"':
                stack.pop()
            else:
                stack.append(('"', position))
        elif char in _CLOSING:
            stack.append((_CLOSING[char], position))
        elif stack and char == stack[-1][0]:
            stack.pop()
        contexts.append(tuple(opening for _, opening in stack))
    return contexts, {opening for _, opening in stack}


def quotation_state(raw):
    """Return quote membership for each character and whether any quote remains open."""
    contexts, unclosed = _quotation_contexts(raw)
    return [bool(context) for context in contexts], bool(unclosed)


def reference_lines(text, pattern):
    """Split labelled turns, retaining original line and half-open character ranges."""
    rows = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        labels = []
        inside, _ = quotation_state(raw)
        i = 0
        while i < len(raw):
            eligible = i == 0 or raw[i - 1].isspace() or raw[i - 1] in '。．.!！?？'
            match = pattern.match(raw[i:]) if eligible else None
            if match and not inside[i]:
                label_start = i + match.start(1)
                labels.append((i, i + match.end(), unicodedata.normalize('NFKC', match.group(1)), label_start))
                i += match.end()
                continue
            i += 1
        pieces = []
        if not labels:
            pieces.append((0, 0, len(raw), None))
        else:
            if raw[:labels[0][0]].strip():
                pieces.append((0, 0, labels[0][0], None))
            for j, (start, body, label, _) in enumerate(labels):
                end = labels[j + 1][0] if j + 1 < len(labels) else len(raw)
                pieces.append((start, body, end, label))
        for start, body, end, label in pieces:
            folded, origin = fold(raw[body:end])
            rows.append((folded, [body + n for n in origin], raw[start:end], label,
                         line_no, start, end, body))
    return rows


def _line_number(row):
    return row[4]


def _reference_range(row):
    return f'L{row[4]}:{row[5]}-{row[6]}'


def ambiguous_reference_labels(text, pattern):
    """List label-like text inside quotations; do not infer a speaker change.

    A quotation still open at the end of its line (``unclosed_quotation``) is reported
    separately: it hides every later label on that line from turn parsing.
    """
    result = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        contexts, unclosed = _quotation_contexts(raw)
        for i in range(len(raw)):
            if contexts[i] and (i == 0 or raw[i - 1].isspace() or raw[i - 1] in '。．.!！?？「『“‘"'):
                match = pattern.match(raw[i:])
                if match:
                    result.append({'line': line_no, 'start_char': i + match.start(1),
                                   'end_char': i + match.end(1), 'label': match.group(1),
                                   'reason': 'unclosed_quotation' if unclosed.intersection(contexts[i]) else 'inside_quotation'})
    return result


def units_from_artifact(data):
    """Output units to audit: final JSON cues, or sentences of a stage artifact."""
    if isinstance(data.get('subtitles'), list):
        return 'subtitles', [{'id': f"cue-{index}", 'text': item['text'],
                              'start_seconds': item.get('start_seconds'),
                              'end_seconds': item.get('end_seconds')}
                             for index, item in enumerate(data['subtitles'])]
    document = (data.get('context') or {}).get('document')
    if document and 'segments' in document:
        if document.get('subtitles'):
            return 'subtitles', [{'id': f"cue-{item.get('index', index + 1)}", 'text': item['text'],
                                  'start_seconds': (item.get('time_range') or {}).get('start_seconds'),
                                  'end_seconds': (item.get('time_range') or {}).get('end_seconds')}
                                 for index, item in enumerate(document['subtitles'])]
        units = []
        for segment in document['segments']:
            for index, sentence in enumerate(segment['sentences']):
                time_range = sentence.get('time_range') or {}
                units.append({'id': f"seg-{segment['position']}-{index}", 'text': sentence['text'],
                              'start_seconds': time_range.get('start_seconds'),
                              'end_seconds': time_range.get('end_seconds')})
        return 'sentences', units
    raise ValueError('Expected a final output JSON with subtitles or a stage artifact with document segments')


def line_coverage(text, lines, first, count, min_block):
    """What each reference line of the window explains of ``text``.

    Returns ``{offset: {'chars': n, 'exclusive': m, 'spans': [(a, b), ...]}}`` and the folded length.
    ``exclusive`` counts whole matching blocks absent from other individual reference lines;
    it is not a count of individually unique characters.
    """
    target = fold(text)[0]
    combined, owner = '', []
    for offset in range(count):
        folded = lines[first + offset][0]
        combined += folded
        owner.extend([offset] * len(folded))
    result = {}
    for block in SequenceMatcher(None, target, combined, autojunk=False).get_matching_blocks():
        if block.size < min_block:
            continue
        # A block can straddle two lines only if the cue itself continues across the join.
        for offset in sorted({owner[position] for position in range(block.b, block.b + block.size)}):
            positions = [position for position in range(block.b, block.b + block.size) if owner[position] == offset]
            a = block.a + positions[0] - block.b
            piece = target[a:a + len(positions)]
            entry = result.setdefault(offset, {'chars': 0, 'exclusive': 0, 'spans': []})
            entry['chars'] += len(positions)
            entry['spans'].append((a, a + len(positions)))
            if not any(piece in other[0] for index, other in enumerate(lines) if index != first + offset):
                entry['exclusive'] += len(positions)
    return result, len(target)


def audit(units, reference_text, *, pattern=None, threshold=0.6, min_chars=4, max_join=4):
    pattern = pattern or re.compile(DEFAULT_SPEAKER_PATTERN)
    lines = reference_lines(reference_text, pattern)
    rows, counts, unaligned = [], Counter(), []
    pointer = 0
    for unit in units:
        counts['units'] += 1
        match = align_sentence(unit['text'], lines, pointer, max_join=max_join, threshold=threshold)
        if match is None:
            counts['unaligned'] += 1
            unaligned.append({'id': unit['id'], 'text': unit['text']})
            continue
        first, count, coverage = match[:3]
        pointer = first
        counts['aligned'] += 1
        matched, _ = line_coverage(unit['text'], lines, first, count, min_block=2)
        used = sorted(offset for offset, item in matched.items() if item['chars'] >= min_chars)
        if len(used) < 2:
            # A single selected line can still have an equally plausible speaker elsewhere.
            target = fold(unit['text'])[0]
            if len(used) == 1 and len(target) >= min_chars:
                selected = first + used[0]
                label = lines[selected][3]
                alternatives = [i for i, line in enumerate(lines)
                                if i != selected and target in line[0] and line[3] != label]
                if alternatives:
                    counts[ALIGNMENT_UNCERTAIN] += 1
                    offsets = [selected, *alternatives]
                    rows.append({'id': unit['id'], 'text': unit['text'],
                                 'start_seconds': unit['start_seconds'], 'end_seconds': unit['end_seconds'],
                                 'category': ALIGNMENT_UNCERTAIN,
                                 'speakers': ' / '.join(lines[i][3] or '(none)' for i in offsets),
                                 'reference_lines': ' | '.join(str(_line_number(lines[i])) for i in offsets),
                                 'reference_ranges': ' | '.join(_reference_range(lines[i]) for i in offsets),
                                 'reference_text': ' | '.join(lines[i][2] for i in offsets),
                                 'matched_chars': str(matched[used[0]]['chars']),
                                 'exclusive_chars': str(matched[used[0]]['exclusive']),
                                 'matched_spans': ','.join(f'{a}-{b}' for a, b in matched[used[0]]['spans']),
                                 'repeated_text_lines': ' '.join(str(_line_number(lines[i])) for i in alternatives),
                                 'alignment_coverage': round(coverage, 3), 'human_label': '', 'review_note': ''})
            continue
        labels = [lines[first + offset][3] for offset in used]
        named = {label for label in labels if label}
        if len(named) >= 2:
            category = DIFFERENT_SPEAKERS
        elif named and None in labels:
            category = LABELLED_VS_UNLABELLED
        else:
            counts['multi_line_same_or_unlabelled'] += 1
            continue
        # Every line needs evidence no other reference line could supply; otherwise the
        # second line may only be a repeated phrase (for example a question stem).
        weak = [_line_number(lines[first + offset]) for offset in used if matched[offset]['exclusive'] < min_chars]
        if weak:
            counts['alignment_uncertain_repeated_text'] += 1
            category = ALIGNMENT_UNCERTAIN
        else:
            counts[category] += 1
        rows.append({
            'id': unit['id'], 'text': unit['text'], 'start_seconds': unit['start_seconds'],
            'end_seconds': unit['end_seconds'], 'category': category,
            'speakers': ' / '.join(label or '(none)' for label in labels),
            'reference_lines': ' | '.join(str(_line_number(lines[first + offset])) for offset in used),
            'reference_ranges': ' | '.join(_reference_range(lines[first + offset]) for offset in used),
            'reference_text': ' | '.join(lines[first + offset][2] for offset in used),
            'matched_chars': ' | '.join(str(matched[offset]['chars']) for offset in used),
            'exclusive_chars': ' | '.join(str(matched[offset]['exclusive']) for offset in used),
            'matched_spans': ' | '.join(
                f"L{_line_number(lines[first + offset])}:" + ','.join(f'{a}-{b}' for a, b in matched[offset]['spans']) for offset in used),
            'repeated_text_lines': ' '.join(map(str, weak)),
            'alignment_coverage': round(coverage, 3),
            'human_label': '', 'review_note': ''})
    summary = {'counts': dict(counts), 'rows': len(rows), 'threshold': threshold, 'min_chars': min_chars,
               'unaligned': unaligned,
               'ambiguous_reference_labels': ambiguous_reference_labels(reference_text, pattern),
               'note': 'Rows are review candidates only. A reference line may contain several turns, alignment can '
                       'mismatch, and unaligned units are not examined, so these counts are not an error total '
                       'or a recall. alignment_uncertain_repeated_text rows have a line whose matched text also '
                       'occurs in another reference line; spans are offsets in the folded unit text.'}
    return rows, summary


def stage_trace(rows, source, comparisons):
    """Collect time-overlapping units from the same run; overlap is not lineage proof."""
    identity = (source.get('run_name'), source.get('source_path'))
    if not all(identity):
        raise ValueError('Stage comparison requires a source artifact with run_name and source_path')
    stages = []
    for path, data in comparisons:
        if (data.get('run_name'), data.get('source_path')) != identity:
            raise ValueError(f'Comparison artifact is not from the same run and source: {path}')
        kind, units = units_from_artifact(data)
        stages.append((path, data, kind, units, sha256(path.read_bytes()).hexdigest()))
    result = []
    for row in rows:
        start, end = row['start_seconds'], row['end_seconds']
        trace = {'id': row['id'], 'start_seconds': start, 'end_seconds': end, 'stages': []}
        for path, data, kind, units, digest in stages:
            overlaps = []
            if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end > start:
                for unit in units:
                    a, b = unit['start_seconds'], unit['end_seconds']
                    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and min(end, b) > max(start, a):
                        overlaps.append(unit)
            trace['stages'].append({'artifact': str(path), 'artifact_sha256': digest,
                                    'stage': data.get('stage'), 'unit_kind': kind, 'overlapping_units': overlaps})
        result.append(trace)
    return result


def same_turn_split_candidates(units, reference_text, *, pattern=None, min_chars=8):
    """Find adjacent cues matching one labelled reference sentence, for review only.

    Exact text matching is conservative; failures and ambiguities are not clean
    boundaries, and sentence-internal cuts may be entirely appropriate.
    """
    pattern = pattern or re.compile(DEFAULT_SPEAKER_PATTERN)
    raw_lines = reference_text.splitlines()
    references = []
    for row in reference_lines(reference_text, pattern):
        if not row[3]:
            continue
        raw = raw_lines[row[4] - 1]
        body = raw[row[7]:row[6]]
        for match in re.finditer(r'[^。！？!?]+[。！？!?]?', body):
            original = match.group()
            folded, origin = fold(original)
            if folded:
                references.append((folded, origin, row, row[7] + match.start(), original))
    counts, rows = Counter(), []
    for left, right in zip(units, units[1:]):
        counts['adjacent_pairs'] += 1
        left_text, _ = fold(left['text'])
        right_text, _ = fold(right['text'])
        if not left_text or not right_text or len(left_text + right_text) < min_chars:
            counts['too_short_or_empty'] += 1
            continue
        combined = left_text + right_text
        matches = []
        for folded, origin, row, base, original in references:
            pos = folded.find(combined)
            while pos >= 0:
                matches.append((pos, origin, row, base, original))
                pos = folded.find(combined, pos + 1)
        if len(matches) != 1:
            counts['no_exact_match' if not matches else 'ambiguous_match'] += 1
            continue
        pos, origin, row, base, original = matches[0]
        boundary = pos + len(left_text)
        # Translate the between-character boundary back to the original line.
        start = base + origin[pos]
        end = base + origin[pos + len(combined) - 1] + 1
        before, after = base + origin[boundary - 1] + 1, base + origin[boundary]
        if before > after:
            counts['unrepresentable_boundary'] += 1
            continue
        if any(char in '。！？!?' for char in raw_lines[row[4] - 1][before:after]):
            counts['reference_terminal_boundary'] += 1
            continue
        counts['review_candidates'] += 1
        rows.append({'left_id': left['id'], 'right_id': right['id'],
                     'left_text': left['text'], 'right_text': right['text'],
                     'left_start_seconds': left['start_seconds'], 'left_end_seconds': left['end_seconds'],
                     'right_start_seconds': right['start_seconds'], 'right_end_seconds': right['end_seconds'],
                     'speaker_label': row[3], 'reference_line': row[4],
                     'reference_start_char': start, 'reference_end_char': end,
                     'reference_boundary_before_char': before, 'reference_boundary_after_char': after,
                     'reference_sentence': original, 'human_label': '', 'review_note': ''})
    return rows, dict(counts)


FIELDS = ['id', 'start_seconds', 'end_seconds', 'category', 'speakers', 'text', 'reference_lines', 'reference_ranges',
          'reference_text', 'matched_chars', 'exclusive_chars', 'matched_spans', 'repeated_text_lines',
          'alignment_coverage', 'human_label', 'review_note']
SPLIT_FIELDS = ['left_id', 'right_id', 'left_start_seconds', 'left_end_seconds', 'right_start_seconds',
                'right_end_seconds', 'left_text', 'right_text', 'speaker_label', 'reference_line',
                'reference_start_char', 'reference_end_char', 'reference_boundary_before_char',
                'reference_boundary_after_char', 'reference_sentence', 'human_label', 'review_note']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('artifact', type=Path, help='Final output JSON (subtitles) or a stage artifact (sentences)')
    parser.add_argument('reference', type=Path, help='Reference script with speaker-labelled lines')
    parser.add_argument('--output-csv', type=Path, required=True)
    parser.add_argument('--output-summary', type=Path, required=True)
    parser.add_argument('--output-split-csv', type=Path,
                        help='Optional same-speaker sentence-internal cut candidates for human review')
    parser.add_argument('--threshold', type=float, default=0.6)
    parser.add_argument('--min-chars', type=int, default=4, help='Matched characters a line needs to count as covered')
    parser.add_argument('--speaker-pattern', default=DEFAULT_SPEAKER_PATTERN,
                        help='Regex with one group capturing the speaker label at the start of a line')
    parser.add_argument('--compare-artifact', type=Path, action='append', default=[],
                        help='Same-run stage artifact to compare by overlapping time; may be repeated')
    args = parser.parse_args(argv)
    if not 0 < args.threshold <= 1 or args.min_chars < 1:
        parser.error('Threshold must be in (0, 1] and --min-chars at least 1')
    try:
        pattern = re.compile(args.speaker_pattern)
    except re.error as error:
        parser.error(f'Invalid speaker pattern: {error}')
    output_paths = [args.output_csv, args.output_summary, *([args.output_split_csv] if args.output_split_csv else [])]
    if len({path.resolve() for path in output_paths}) != len(output_paths):
        parser.error('Output paths must be distinct')
    for path in output_paths:
        if path.exists():
            parser.error(f'{path} already exists; choose a new path')
    data = json.loads(args.artifact.read_text(encoding='utf-8'))
    try:
        kind, units = units_from_artifact(data)
    except ValueError as error:
        parser.error(str(error))
    reference_text = args.reference.read_text(encoding='utf-8-sig')
    rows, summary = audit(units, reference_text, pattern=pattern,
                          threshold=args.threshold, min_chars=args.min_chars)
    if args.output_split_csv:
        if kind != 'subtitles':
            parser.error('--output-split-csv requires subtitle units')
        split_rows, split_counts = same_turn_split_candidates(units, reference_text, pattern=pattern)
        summary['sentence_internal_cut_candidates'] = split_counts
    if args.compare_artifact:
        try:
            comparisons = [(path, json.loads(path.read_text(encoding='utf-8'))) for path in args.compare_artifact]
            summary['stage_trace'] = stage_trace(rows, data, comparisons)
        except ValueError as error:
            parser.error(str(error))
    summary['unit_kind'] = kind
    summary['provenance'] = {'artifact': str(args.artifact), 'artifact_sha256': sha256(args.artifact.read_bytes()).hexdigest(),
                             'stage': data.get('stage'), 'schema_version': data.get('schema_version'),
                             'reference': str(args.reference),
                             'reference_sha256': sha256(args.reference.read_bytes()).hexdigest()}
    for path in output_paths:
        path.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open('x', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    with args.output_summary.open('x', encoding='utf-8') as file:
        json.dump(summary, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write('\n')
    if args.output_split_csv:
        with args.output_split_csv.open('x', encoding='utf-8-sig', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=SPLIT_FIELDS, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(split_rows)
    print(f"Wrote {args.output_csv} ({len(rows)} review rows) and {args.output_summary}")
    for key, value in sorted(summary['counts'].items()):
        print(f'  {key}: {value}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
