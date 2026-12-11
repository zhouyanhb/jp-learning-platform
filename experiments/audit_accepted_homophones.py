"""Inventory policy-selected decisions; distinguish proposals from applied edits."""
import argparse
from copy import deepcopy
from difflib import SequenceMatcher
from collections import defaultdict
import csv
import hashlib
import json
import unicodedata
from pathlib import Path

from jp_learning_platform.homophone_artifact_mode import artifact_application_view
from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as file:
        for part in iter(lambda: file.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if not c.isspace())


def inventory(input_artifact, output_artifact):
    before = json.loads(input_artifact.read_text(encoding='utf-8'))
    after = json.loads(output_artifact.read_text(encoding='utf-8'))
    decisions, application = artifact_application_view(after)
    if (before.get('status') != 'succeeded' or after.get('status') != 'succeeded'
            or after.get('stage') != 'homophone-resolution'):
        raise ValueError('Expected succeeded aligned input and homophone output')
    if (not isinstance(before.get('run_name'), str) or not before['run_name']
            or not isinstance(before.get('source_path'), str) or not before['source_path']
            or before['run_name'] != after.get('run_name')
            or before['source_path'] != after.get('source_path')):
        raise ValueError('Input and output must belong to the same saved run and source')
    segments = {s['position']: s for s in before['context']['document']['segments']}
    output_segments = {s['position']: s for s in after['context']['document']['segments']}
    selected_by_sentence = defaultdict(list)
    # Check selected coordinates even when the policy made no actual text edit.
    for decision in decisions:
        if decision.get('accepted') is not True:
            continue
        position, index = decision['segment_position'], decision['sentence_index']
        segment = segments.get(position)
        if segment is None or type(index) is not int or not 0 <= index < len(segment['sentences']):
            raise ValueError('Decision target sentence not found')
        text = segment['sentences'][index]['text']
        lo, hi = decision['target_start'], decision['target_end']
        if type(lo) is not int or type(hi) is not int or not 0 <= lo < hi <= len(text):
            raise ValueError('Invalid decision target offsets')
        if text[lo:hi] != decision['original_text']:
            raise ValueError('Decision target does not match original')
        selected_by_sentence[position, index].append(decision)
    _validate_input_matches_output(before, after, allow_review_only=True)
    rows = []
    for (position, index), selections in selected_by_sentence.items():
        source = segments[position]['sentences'][index]
        text = source['text']
        # All selections use original coordinates; apply right to left once per sentence.
        prospective, last = text, len(text)
        for decision in sorted(selections, key=lambda d: d['target_start'], reverse=True):
            start, end = decision['target_start'], decision['target_end']
            if end > last:
                raise ValueError('Overlapping selected decisions')
            prospective = prospective[:start] + decision['selected_text'] + prospective[end:]
            last = start
        output_text = output_segments[position]['sentences'][index]['text']
        for decision in selections:
            rows.append(dict(
                segment=position, sentence_index=index,
                source_start_seconds=source['time_range']['start_seconds'],
                source_end_seconds=source['time_range']['end_seconds'],
                original=decision['original_text'], selected=decision['selected_text'],
                original_sentence=text, expected_replacement_context=output_text,
                prospective_policy_context=prospective, application_mode=application['application_mode'],
                applied=decision['applied'], actual_output_sentence=output_text,
                target_start=decision['target_start'], target_end=decision['target_end'],
                reason=decision.get('reason'), score_ratio=decision.get('score_ratio'),
                reference_status='unreviewed', reference_line='', reference_text='',
                audio_review='not_reviewed', review_note='',
            ))
    return rows, {
        **application,
        'context_meaning': ('expected_replacement_context is the validated actual sentence including all applied edits; '
                            'prospective_policy_context includes all policy selections, not applied text or verified correction'),
        'applied_count': sum(d['applied'] for d in decisions),
        'input_artifact': str(input_artifact), 'input_sha256': digest(input_artifact),
        'homophone_artifact': str(output_artifact), 'homophone_sha256': digest(output_artifact),
        'run_name': before['run_name'], 'source_path': before['source_path'],
        'decision_count': len(decisions), 'accepted_count': len(rows),
    }


def compare_selected_reference(rows, reference_text):
    """Read-only reference controls for selected decisions, not error labels.

    Reuse the reference-diff normalizer. An exact matching block must contain
    the entire target and context on both sides unless at a source-sentence
    edge. Its whole context must occur only once in the reference. Other
    spellings, uncertain alignment and repeated contexts are not forced.
    """
    from jp_learning_platform.homophone_reference_diff import fold, mask_speaker_labels, _orthography_kind

    masked = mask_speaker_labels(reference_text)
    reference, positions = fold(masked)

    def evidence(text, start, end):
        folded, _ = fold(text)
        lo, hi = len(fold(text[:start])[0]), len(fold(text[:end])[0])
        found = []
        if not lo < hi:
            return found
        for block in SequenceMatcher(None, folded, reference, autojunk=False).get_matching_blocks():
            if not (block.a <= lo < hi <= block.a + block.size):
                continue
            if (block.size <= hi - lo or (lo > 0 and block.a == lo)
                    or (hi < len(folded) and block.a + block.size == hi)):
                continue
            context = folded[block.a:block.a + block.size]
            occurrences, cursor = [], 0
            while True:
                index = reference.find(context, cursor)
                if index < 0:
                    break
                occurrences.append(index)
                cursor = index + 1
            target_start = block.b + lo - block.a
            target_end = block.b + hi - block.a
            raw_start, raw_end = positions[target_start], positions[target_end - 1] + 1
            context_start, context_end = positions[block.b], positions[block.b + block.size - 1] + 1
            found.append({
                'unique_context': len(occurrences) == 1,
                'context_occurrences': len(occurrences),
                'normalized_context': context,
                'reference_context': reference_text[context_start:context_end],
                'reference_target': reference_text[raw_start:raw_end],
                'reference_start_char': raw_start, 'reference_end_char': raw_end,
                'reference_first_line': reference_text.count('\n', 0, raw_start) + 1,
                'reference_last_line': reference_text.count('\n', 0, raw_end - 1) + 1,
            })
        return found

    result = deepcopy(rows)
    for row in result:
        text, lo, hi = row['original_sentence'], row['target_start'], row['target_end']
        if text[lo:hi] != row['original']:
            raise ValueError('Selected reference control source range mismatch')
        source = evidence(text, lo, hi)
        # This is a single-target textual alternative, not an applied-output rebuild.
        alternative = text[:lo] + row['selected'] + text[hi:]
        selected = evidence(alternative, lo, lo + len(row['selected']))
        if fold(row['original'])[0] == fold(row['selected'])[0]:
            status = 'normalized_equivalent_strings'
        elif any(not e['unique_context'] for e in (*source, *selected)):
            status = 'ambiguous_reference_context'
        elif source and selected:
            status = 'both_forms_have_reference_contexts'
        elif source:
            status = 'reference_supports_source_candidate'
        elif selected:
            status = 'reference_supports_selected_candidate'
        else:
            status = 'unresolved_reference_mapping'
        row['reference_control'] = {
            'status': status,
            'source_evidence': source, 'selected_evidence': selected,
            'surface_relation': _orthography_kind(row['original'], row['selected']),
            'counterexample_candidate': status == 'reference_supports_source_candidate',
            'meaning': 'Mechanical reference consistency only, not an ASR error, harmful replacement or human confirmation. '
                       'A same-reading/writing difference is not automatically harmless. '
                       'The original input and single-target alternative are compared, not an actual output claim.',
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('aligned', type=Path)
    parser.add_argument('resolved', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    rows, meta = inventory(args.aligned, args.resolved)
    args.output.mkdir(parents=True)
    fields = ['segment', 'sentence_index', 'source_start_seconds', 'source_end_seconds', 'original', 'selected',
              'original_sentence', 'expected_replacement_context', 'prospective_policy_context', 'application_mode',
              'applied', 'actual_output_sentence', 'target_start', 'target_end', 'reason', 'score_ratio',
              'reference_status', 'reference_line', 'reference_text', 'audio_review', 'review_note']
    with (args.output / 'accepted.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    (args.output / 'summary.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n')
    print('policy selected', len(rows), 'of', meta['decision_count'], '; applied', meta['applied_count'],
          '; mode', meta['application_mode'])


if __name__ == '__main__':
    main()
