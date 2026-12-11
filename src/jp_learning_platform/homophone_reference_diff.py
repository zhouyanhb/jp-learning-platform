"""List places where the transcript differs from a reference script by reading.

This proposes reference differences for review without language-model scoring.
It cannot establish the total number of errors or formal recall. Every row
is a *candidate* for human review: surface differences that share a reading also
include harmless orthography (kana vs kanji, 蜂蜜/ハチミツ) and acceptable
variants. Nothing here decides that a replacement is correct.

Rows are same-reading (or dictionary-alternative-reading) differences. Differences
whose readings are close under the resolver's own reading-unit distance are kept
separately as ``near_reading``: a retrieval grouping, not evidence of acoustic
similarity or that a correction is needed (see ``near_reading_evidence``).

Run it on the stage that feeds the homophone stage and its saved result:

    python -m jp_learning_platform.homophone_reference_diff \
        <02_align.json> <04_homophone_resolution.json> <reference.md> \
        --output-csv reference_diff.csv --output-summary reference_diff.json
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import sys
import re
import unicodedata

from jp_learning_platform.homophone_artifact_mode import artifact_mode, decision_applied
from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output

# 男, 女, 男１, 女2, 男性, A, Ｂ followed by a colon at the start of a reference line.
SPEAKER_LABEL_PATTERN = r'^\s*((?:男|女)(?:の人|性)?[0-9０-９一二三]?|[A-ZＡ-Ｚ][0-9０-９]?)\s*[：:]\s*'
_SPEAKER_LABEL = re.compile(SPEAKER_LABEL_PATTERN)

SAME_READING = 'same_reading'
DICTIONARY_ALTERNATIVE = 'dictionary_alternative_reading'
DIFFERENT_READING = 'different_reading'
NEAR_READING = 'near_reading'
NEAR_READING_BASIS = ('resolver reading units: hiragana, NFD, voicing marks removed '
                      '(_devoiced_reading_units); near = length differs by at most 1 and edit distance at most 1 '
                      '(_plausible_asr_reading_variant)')

_HIRAGANA = range(0x3041, 0x3097)
_KATAKANA = range(0x30A1, 0x30FB)


def fold(text):
    """Comparison form without spaces, punctuation or markup, with a map to original offsets."""
    chars, origin = [], []
    for index, character in enumerate(text):
        for piece in unicodedata.normalize('NFKC', character):
            if piece.isspace() or unicodedata.category(piece)[0] in 'PS' or piece in '#*>-|':
                continue
            chars.append(piece)
            origin.append(index)
    return ''.join(chars), origin


def mask_speaker_labels(text):
    """Blank out leading speaker labels (男１： ...) without moving any other character."""
    def blank(line):
        match = _SPEAKER_LABEL.match(line)
        return ' ' * match.end() + line[match.end():] if match else line
    return '\n'.join(blank(line) for line in text.split('\n'))


def near_reading_evidence(left, right):
    """Reading-unit evidence for two readings, using the resolver's own functions.

    Returns None when either side has no reading units. ``near`` is the resolver's
    ``_plausible_asr_reading_variant`` verdict; units and distance are recorded so a
    reader can see what was compared. Removing voicing marks merges pairs such as
    か/が, so this is a coarse grouping and not a claim about how the audio sounds.
    """
    from jp_learning_platform.infrastructure.homophone_resolver import (
        _devoiced_reading_units, _edit_distance, _plausible_asr_reading_variant)
    left_units, right_units = _devoiced_reading_units(left), _devoiced_reading_units(right)
    if not left_units or not right_units:
        return None
    return {'near': _plausible_asr_reading_variant(left, right), 'distance': _edit_distance(left_units, right_units),
            'transcript_units': ''.join(left_units), 'reference_units': ''.join(right_units),
            'unit_basis': NEAR_READING_BASIS}


LOOKUP_NOT_REQUESTED = 'not_requested'
LOOKUP_NOT_UNIQUE = 'not_unique_mapping'
LOOKUP_NOT_ELIGIBLE = 'not_eligible'
LOOKUP_EMPTY = 'ok_empty'
LOOKUP_OK = 'ok'
LOOKUP_FAILED = 'failed'
TRACE_PROVENANCE = ('recomputed with the current code and configuration on the saved input; '
                    'not a restoration of the candidates or decisions of the historical run')


class TargetTrace:
    """Per-row trace of how the current homophone path treats the target morpheme.

    The real predicates are called (``_should_consider``, ``_surface_confidence``,
    ``_should_record_generation_audit``, ``_is_inflected_content_morpheme``, ``_is_proper_noun``);
    nothing is re-implemented. ``lookup`` is an optional ``target -> candidates`` callable (the
    generator's ``lexical_candidates_for``); without it the lookup state is ``not_requested``,
    which is not the same as an empty result. That lookup is the same-reading lookup only: when
    a syntax verifier is configured the production path may add inflected candidates, which this
    trace does not reproduce.

    The generation-audit gate has three separate conditions in production (confidence,
    inflected content word, proper noun). Each is reported on its own by the real predicate and
    they are deliberately not combined into one "would be recorded" value. The saved audits,
    shadow candidates and decisions are excerpts of the artifact, each with its own target range
    and whether it matches the span exactly or only overlaps it.
    """

    def __init__(self, analyzer, *, lookup=None, min_token_chars=None):
        from jp_learning_platform.infrastructure.homophone_resolver import DEFAULT_HOMOPHONE_MIN_TOKEN_CHARS
        self.analyzer = analyzer
        self.lookup = lookup
        self.min_token_chars = DEFAULT_HOMOPHONE_MIN_TOKEN_CHARS if min_token_chars is None else min_token_chars

    def describe(self, sentence, position, sentence_index, start, end, decisions, audits, shadows):
        from types import SimpleNamespace
        from jp_learning_platform.infrastructure.homophone_resolver import (
            BertHomophoneResolver, HomophoneTarget, _is_inflected_content_morpheme, _is_proper_noun,
            _should_record_generation_audit, _surface_confidence)
        text = sentence['text']
        overlapping = [m for m in self.analyzer.analyze(text) if m.start < end and m.end > start]
        trace = {'requested': True, 'provenance': TRACE_PROVENANCE, 'span': [start, end]}
        def excerpt(items, fields):
            """Records on this sentence whose range overlaps the span, with their own range and match kind."""
            found = []
            for item in items:
                first, last = item.get('target_start'), item.get('target_end')
                if ((item.get('segment_position'), item.get('sentence_index')) != (position, sentence_index)
                        or first is None or last is None or not (first < end and last > start)):
                    continue
                entry = {name: item.get(name) for name in fields}
                entry.update(target_start=first, target_end=last,
                             range_match='exact' if (first, last) == (start, end) else 'overlap_only')
                found.append(entry)
            return found
        trace['recorded_audits'] = excerpt(audits, ('reason', 'status', 'surface'))
        trace['recorded_shadow_candidates'] = excerpt(
            shadows, ('strategy', 'surface', 'generated_candidates', 'filtered_out_candidates'))
        trace['recorded_decisions'] = excerpt(
            decisions, ('original_text', 'selected_text', 'accepted', 'applied', 'reason'))
        if len(overlapping) != 1 or (overlapping[0].start, overlapping[0].end) != (start, end):
            trace.update(mapping='not_unique', eligible=None, asr_confidence=None,
                         candidate_lookup={'state': LOOKUP_NOT_UNIQUE, 'candidates': None})
            return trace
        morpheme = overlapping[0]
        words = [SimpleNamespace(text=w['text'], confidence=w.get('confidence')) for w in sentence.get('words', [])]
        eligible = BertHomophoneResolver._should_consider(SimpleNamespace(min_token_chars=self.min_token_chars), morpheme)
        confidence = _surface_confidence(tuple(words), morpheme.surface) if words else None
        trace.update(mapping='unique_morpheme', surface=morpheme.surface, reading=morpheme.reading,
                     part_of_speech=list(morpheme.part_of_speech), eligible=bool(eligible),
                     eligible_basis=f'current _should_consider with min_token_chars={self.min_token_chars}',
                     asr_confidence=confidence,
                     asr_confidence_source='_surface_confidence over the words of the saved input sentence',
                     audit_gate_confidence_condition_met=(
                         bool(_should_record_generation_audit(tuple(words), morpheme.surface)) if words else None),
                     audit_gate_inflected_content_word=bool(_is_inflected_content_morpheme(morpheme)),
                     audit_gate_proper_noun=bool(_is_proper_noun(morpheme)),
                     audit_gate_note='production records a no-candidate audit when ANY of the three conditions holds; '
                                     'they are reported separately and not combined')
        if not eligible:
            lookup = {'state': LOOKUP_NOT_ELIGIBLE, 'candidates': None}
        elif self.lookup is None:
            lookup = {'state': LOOKUP_NOT_REQUESTED, 'candidates': None}
        else:
            target = HomophoneTarget(text=morpheme.surface, reading=morpheme.reading,
                                     part_of_speech=tuple(morpheme.part_of_speech), start=morpheme.start, end=morpheme.end)
            try:
                found = tuple(self.lookup(target))
            except Exception as error:  # a failed lookup is reported, never read as an empty result
                lookup = {'state': LOOKUP_FAILED, 'candidates': None, 'error_type': type(error).__name__,
                          'error': str(error)[:200]}
            else:
                lookup = {'state': LOOKUP_OK if found else LOOKUP_EMPTY, 'candidates': list(found)}
        trace['candidate_lookup'] = lookup
        return trace


def _kana_only(text):
    return bool(text) and all(ord(c) in _HIRAGANA or ord(c) in _KATAKANA or c == 'ー' for c in text)


def _orthography_kind(left, right):
    def kind(value):
        if _kana_only(value):
            return 'kana'
        if value and all('CJK UNIFIED IDEOGRAPH' in unicodedata.name(c, '') for c in value):
            return 'kanji'
        return 'other'
    a, b = kind(left), kind(right)
    return ('kana_vs_kanji' if {a, b} == {'kana', 'kanji'} else
            'kanji_vs_kanji' if a == b == 'kanji' else
            'kana_vs_kana' if a == b == 'kana' else 'mixed_or_numeric')


def to_hiragana(text):
    return ''.join(chr(ord(c) - 0x60) if ord(c) in _KATAKANA and ord(c) <= 0x30F6 else c
                   for c in unicodedata.normalize('NFKC', text))


def _coverage(target, combined):
    """Share of the sentence explained by runs of two or more matching characters."""
    blocks = SequenceMatcher(None, target, combined, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks if block.size >= 2) / len(target)


def align_sentence(sentence, reference_lines, pointer, *, window=40, max_join=3, threshold=0.6):
    """Best reference window for one sentence: (first_line, line_count, coverage) or None.

    A transcript sentence is often only a fragment of a long reference line, so
    the score is how much of the *sentence* the window explains, not a symmetric
    similarity. Among windows that explain it equally well the shortest wins.
    """
    target, _ = fold(sentence)
    if not target:
        return None
    best = None

    def consider(start):
        nonlocal best
        combined = ''
        for count in range(1, max_join + 1):
            if start + count > len(reference_lines):
                break
            combined += reference_lines[start + count - 1][0]
            quick = SequenceMatcher(None, target, combined, autojunk=False)
            if quick.real_quick_ratio() * (len(target) + len(combined)) / (2 * len(target)) < threshold:
                continue
            coverage = _coverage(target, combined)
            if best is None or coverage > best[2] + 0.02:
                best = (start, count, coverage)

    low, high = max(0, pointer - 10), min(len(reference_lines), pointer + window)
    for start in range(low, high):
        consider(start)
    if best is None or best[2] < threshold:
        best = None
        for start in range(len(reference_lines)):
            if not low <= start < high:
                consider(start)
    return best if best and best[2] >= threshold else None


def _reading_text(analyzer, text):
    tokens = analyzer.analyze(text)
    if not tokens or any(not m.reading for m in tokens):
        return ''
    return fold(to_hiragana(''.join(m.reading for m in tokens)))[0]


def _phonetic_alignment(sentence, analyzer, reference_readings):
    """Only accept a unique full-reading match; homophones remain unverified."""
    target = _reading_text(analyzer, sentence)
    if len(target) < 6:
        return None
    matches = [index for index, reading in enumerate(reference_readings) if reading and target == reading]
    return (matches[0], 1, 1.0) if len(matches) == 1 else None


def _readings(analyzer, text, start, end):
    """Morphemes overlapping [start, end): their joined surface/reading and exact span."""
    overlapping = [m for m in analyzer.analyze(text) if m.start < end and m.end > start]
    if not overlapping:
        return None
    first, last = overlapping[0].start, overlapping[-1].end
    return {'start': first, 'end': last, 'surface': text[first:last],
            'reading': ''.join(m.reading for m in overlapping)}


def diff_spans(sentence, reference_text, skipped=None, original_reference=None):
    """Replacement spans between the sentence and the reference text it was matched to.

    The reference side is cut to the part that lines up with the sentence (plus
    the room the unmatched ends need), so the rest of a long reference line is
    never paired with sentence characters. Differences that are not listed are
    appended to ``skipped`` (when given) with their kind, the folded text (no
    spaces or punctuation) and the original text and offsets: pure insertions
    and deletions, and replacements longer than eight characters. Insertions
    after the last matched text are outside the compared window and not listed.
    ``original_reference`` is the unmasked reference text (same offsets as
    ``reference_text``); original reference fragments are cut from it.
    """
    left, left_origin = fold(sentence)
    right, right_origin = fold(reference_text)
    blocks = [b for b in SequenceMatcher(None, left, right, autojunk=False).get_matching_blocks() if b.size >= 2]
    if not blocks:
        if skipped is not None:
            # No coordinates exist: the exact difference cannot be located.
            skipped.append({'kind': 'no_common_block', 'located': False, 'source': fold(sentence)[0],
                            'reference': right, 'source_original': sentence,
                            'reference_original': original_reference if original_reference is not None else reference_text})
        return []
    first, last = blocks[0], blocks[-1]
    low = max(0, first.b - first.a)
    high = min(len(right), last.b + last.size + (len(left) - last.a - last.size))
    original_reference = reference_text if original_reference is None else original_reference
    spans = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, left, right[low:high], autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        if tag != 'replace' or i2 - i1 > 8 or j2 - j1 > 8:
            if skipped is not None:
                kind = {'insert': 'insertion', 'delete': 'deletion'}.get(tag, 'long_replacement')

                def bounds(origin, a, b, size):
                    if b > a:
                        return origin[a], origin[b - 1] + 1
                    point = origin[a] if a < len(origin) else size
                    return point, point
                s_start, s_end = bounds(left_origin, i1, i2, len(sentence))
                r_start, r_end = bounds(right_origin, low + j1, low + j2, len(reference_text))
                skipped.append({'kind': kind, 'located': True, 'source': left[i1:i2], 'reference': right[low + j1:low + j2],
                                'source_start': s_start, 'source_end': s_end,
                                'reference_start': r_start, 'reference_end': r_end,
                                'source_original': sentence[s_start:s_end],
                                'reference_original': original_reference[r_start:r_end]})
            continue
        spans.append({'start': left_origin[i1], 'end': left_origin[i2 - 1] + 1,
                      'ref_start': right_origin[low + j1], 'ref_end': right_origin[low + j2 - 1] + 1})
    return spans


def formal_outcome(decisions, audits, position, sentence_index, start, end, reference_surface, source_surface=None):
    """How the formal homophone stage treated the input span.

    ``reference_diff`` passes decisions whose ``applied`` has been resolved from the
    artifact's application mode. A decision without that key keeps the historical
    meaning for direct callers (accepted means applied). A selected-but-not-applied
    decision is reported as such; it says what the acceptance policy selected, not
    that the selection is correct.
    """
    reference_fold = fold(reference_surface)[0]
    matching = []
    for item in decisions:
        if (item['segment_position'], item['sentence_index']) != (position, sentence_index):
            continue
        if item['target_start'] is None or item['target_end'] is None or not (item['target_start'] < end and item['target_end'] > start):
            continue
        matching.append(item)
    if matching:
        if (source_surface is None or len(source_surface) != end-start or
                any(item['target_start'] < start or item['target_end'] > end for item in matching)):
            return 'formal_ambiguous', 'decision_extends_beyond_reference_target'
        if any(source_surface[item['target_start']-start:item['target_end']-start] != item['original_text']
               for item in matching):
            return 'formal_ambiguous', 'decision_source_mismatch'
        accepted = [item for item in matching if item['accepted']]
        if not accepted:
            return ('formal_kept', str(matching[0].get('reason'))) if len(matching) == 1 else ('formal_ambiguous', 'multiple_overlapping_decisions')
        states = {bool(item.get('applied', True)) for item in accepted}
        if len(states) > 1:
            return 'formal_ambiguous', 'mixed_application_state'
        applied = states.pop()
        rebuilt = source_surface
        last = end
        for item in sorted(accepted, key=lambda x: x['target_start'], reverse=True):
            a, b = item['target_start'], item['target_end']
            if b > last or source_surface[a-start:b-start] != item['original_text']:
                return 'formal_ambiguous', 'overlapping_or_invalid_decisions'
            rebuilt = rebuilt[:a-start] + item['selected_text'] + rebuilt[b-start:]
            last = a
        matches = fold(rebuilt)[0] == reference_fold
        if not applied:
            outcome = ('formal_selected_not_applied_matches_reference' if matches
                       else 'formal_selected_not_applied_other')
            return outcome, f'{source_surface}->{rebuilt}'
        return ('formal_fixed' if matches else 'formal_changed_other', f'{source_surface}->{rebuilt}')
    for audit in audits:
        if ((audit['segment_position'], audit['sentence_index']) == (position, sentence_index)
                and audit['target_start'] < end and audit['target_end'] > start):
            return 'formal_audit_only', str(audit['reason'])
    return 'no_formal_record', ''


def _formal_application(outcome):
    if outcome.startswith('formal_selected_not_applied'):
        return 'not_applied'
    return 'applied' if outcome in ('formal_fixed', 'formal_changed_other') else ''


def reference_diff(source, stage, reference_text, analyzer, dictionary_readings, *, reference_name='reference',
                   threshold=0.6, include_near_rows=False, trace=None):
    """Rows and a summary; ``analyzer`` and ``dictionary_readings`` are injectable for tests.

    ``trace`` (a ``TargetTrace``) adds a ``target_trace`` to every listed row.
    ``near_reading`` differences are always listed in ``summary['near_reading_rows']``;
    they are added to ``rows`` (and so to the CSV) only with ``include_near_rows``,
    because other tools read the CSV rows as same-reading candidates. The
    ``different_reading`` count keeps its meaning and still includes them.
    """
    mode, mode_basis = artifact_mode(stage)
    decisions, application_basis = [], Counter()
    for decision in stage['data']['decisions']:
        # Unknown or inconsistent application state raises; it is never assumed applied.
        applied, basis = decision_applied(decision, mode)
        application_basis[basis] += 1
        decisions.append({**decision, 'applied': applied})
    reference_lines = [fold(mask_speaker_labels(line)) + (line,) for line in reference_text.splitlines()]
    audits = stage['data'].get('candidate_generation_audits', [])
    shadows = stage['data'].get('shadow_candidates', [])
    rows, counts = [], Counter()
    near_rows = []
    unaligned = []
    skipped_differences = []
    reference_readings = None
    seen = set()
    pointer = 0
    for segment in source['context']['document']['segments']:
        for sentence_index, sentence in enumerate(segment['sentences']):
            text = sentence['text']
            counts['sentences'] += 1
            match = align_sentence(text, reference_lines, pointer, threshold=threshold)
            method = 'surface'
            if match is None:
                if reference_readings is None:
                    reference_readings = [_reading_text(analyzer, _SPEAKER_LABEL.sub('', line[2])) for line in reference_lines]
                match = _phonetic_alignment(text, analyzer, reference_readings)
                method = 'unique_full_reading'
            if match is None:
                counts['unaligned_sentences'] += 1
                unaligned.append({'segment': segment['position'], 'sentence_index': sentence_index, 'text': text})
                continue
            first, count, coverage = match
            pointer = first
            lines = reference_lines[first:first + count]
            joined = '\n'.join(line[2] for line in lines)
            # Offsets in `joined` (original characters) -> reference line number.
            line_starts, cursor = [], 0
            for line in lines:
                line_starts.append(cursor)
                cursor += len(line[2]) + 1
            counts['aligned_sentences'] += 1
            masked = mask_speaker_labels(joined)
            skipped_here = []
            spans = diff_spans(text, masked, skipped_here, original_reference=joined)
            for item in skipped_here:
                counts[f"skipped_{item['kind']}"] += 1
                record = {'segment': segment['position'], 'sentence_index': sentence_index, **item,
                          'alignment_coverage': round(coverage, 3), 'alignment_method': method}
                if item['located']:
                    start_line = max(i for i, offset in enumerate(line_starts) if offset <= item['reference_start'])
                    end_line = max(i for i, offset in enumerate(line_starts)
                                   if offset <= max(item['reference_start'], item['reference_end'] - 1))
                    # Each end is an offset inside its own reference line (0-based, original characters).
                    record.update(reference_start_line=first + start_line + 1,
                                  reference_start=item['reference_start'] - line_starts[start_line],
                                  reference_end_line=first + end_line + 1,
                                  reference_end=item['reference_end'] - line_starts[end_line])
                else:
                    record.update(reference_start_line=first + 1, reference_end_line=first + count)
                record['needs_alignment_review'] = (
                    method != 'surface' or len(item['source']) > 8 or len(item['reference']) > 8
                    or not item['located'])
                skipped_differences.append(record)
            for span in spans:
                counts['difference_spans'] += 1
                source_side = _readings(analyzer, text, span['start'], span['end'])
                reference_side = _readings(analyzer, joined, span['ref_start'], span['ref_end'])
                if source_side is None or reference_side is None:
                    counts['unanalysable_spans'] += 1
                    continue
                # Expand only over identical adjacent text, so one compound
                # token can match a multi-token reference without guessing.
                prefix = text[source_side['start']:span['start']]
                suffix = text[span['end']:source_side['end']]
                a, b = span['ref_start'], span['ref_end']
                if prefix and a >= len(prefix) and joined[a-len(prefix):a] == prefix:
                    a -= len(prefix)
                if suffix and joined[b:b+len(suffix)] == suffix:
                    b += len(suffix)
                reference_side = _readings(analyzer, joined, a, b)
                if reference_side is None:
                    counts['unanalysable_spans'] += 1
                    continue
                left, right = to_hiragana(source_side['reading']), to_hiragana(reference_side['reading'])
                if not left or not right:
                    counts['unanalysable_spans'] += 1
                    continue
                if left == right:
                    category = SAME_READING
                elif set(dictionary_readings(source_side['surface'])) & set(dictionary_readings(reference_side['surface'])):
                    category = DICTIONARY_ALTERNATIVE
                else:
                    category = DIFFERENT_READING
                near = None
                if category == DIFFERENT_READING:
                    counts[category] += 1
                    near = near_reading_evidence(left, right)
                    if near is None or not near['near']:
                        continue
                    category = NEAR_READING
                outcome, detail = formal_outcome(decisions, audits, segment['position'], sentence_index,
                                                 source_side['start'], source_side['end'], reference_side['surface'], source_side['surface'])
                line_index = max(i for i, offset in enumerate(line_starts) if offset <= reference_side['start'])
                if reference_side['end'] > line_starts[line_index] + len(lines[line_index][2]):
                    counts['cross_reference_line_spans'] += 1
                    continue
                key = (segment['position'], sentence_index, source_side['start'], source_side['end'],
                       first + line_index, reference_side['start'], reference_side['end'])
                if key in seen:
                    counts['duplicate_spans_suppressed'] += 1
                    continue
                seen.add(key)
                kind = _orthography_kind(text[span['start']:span['end']], joined[span['ref_start']:span['ref_end']])
                counts[category] += 1
                counts[f'{category}:{kind}'] += 1
                counts[f'{category}:{outcome}'] += 1
                row = {
                    'id': f"ref-{segment['position']}-{sentence_index}-{source_side['start']}-{source_side['end']}",
                    'segment': segment['position'], 'sentence_index': sentence_index,
                    'start_char': source_side['start'], 'source_sentence': text,
                    'reference_source': reference_name, 'reference_line': first + line_index + 1,
                    'reference_text': lines[line_index][2], 'target_surface': source_side['surface'],
                    'candidate': reference_side['surface'], 'category': category, 'orthography': kind,
                    'transcript_reading': left, 'reference_reading': right,
                    'formal_outcome': outcome, 'formal_detail': detail,
                    'formal_application': _formal_application(outcome),
                    'alignment_coverage': round(coverage, 3), 'alignment_lines': count, 'alignment_method': method,
                    'human_label': '', 'review_note': ''}
                if trace is not None:
                    row['target_trace'] = trace.describe(sentence, segment['position'], sentence_index, source_side['start'],
                                                         source_side['end'], decisions, audits, shadows)
                if near is not None:
                    row.update(near_reading_distance=near['distance'], near_reading_units_transcript=near['transcript_units'],
                               near_reading_units_reference=near['reference_units'], near_reading_basis=near['unit_basis'])
                    near_rows.append(row)
                    if not include_near_rows:
                        continue
                rows.append(row)
    summary = {'application_mode': mode, 'application_mode_basis': mode_basis,
               'decision_application_basis': dict(application_basis),
               'counts': dict(counts), 'rows': len(rows), 'threshold': threshold, 'unaligned_sentences': unaligned,
               'near_reading_rows': near_rows, 'near_reading_rows_in_csv': include_near_rows,
               'skipped_differences': skipped_differences,
               'note': 'Rows are review candidates only. Same-reading differences include harmless orthography and '
                       'acceptable variants; alignment can also mismatch, so check alignment_coverage and reference_text '
                       'before labelling. Unaligned and unlisted differences mean these counts do not measure recall; skipped_differences lists insertions, deletions and long replacements that were not paired. '
                       'Nothing here decides a replacement. formal_selected_not_applied_* means the acceptance policy selected '
                       'a replacement that this run did not apply (review-only, or recorded as unapplied); it is not evidence '
                       'that the selection is correct, and matching the reference does not make the reference correct. '
                       'near_reading rows are a retrieval grouping by reading-unit edit distance after voicing marks are removed '
                       '(see near_reading_basis); they are not evidence of acoustic similarity, of an ASR error, or that a correction '
                       'is needed, and they are a subset of the different_reading count.'}
    return rows, summary


FIELDS = ['id', 'segment', 'sentence_index', 'start_char', 'source_sentence', 'reference_source', 'reference_line',
          'reference_text', 'target_surface', 'candidate', 'category', 'orthography', 'transcript_reading',
          'reference_reading', 'formal_outcome', 'formal_detail', 'formal_application', 'alignment_coverage', 'alignment_lines', 'alignment_method',
          'target_trace', 'confirmation', 'near_reading_distance', 'near_reading_units_transcript', 'near_reading_units_reference', 'near_reading_basis',
          'human_label', 'review_note']


def _sudachi_dictionary_readings():
    from sudachipy import dictionary
    lexicon = dictionary.Dictionary()

    def lookup(surface):
        return {to_hiragana(entry.reading_form()) for entry in lexicon.lookup(surface) if entry.surface() == surface}
    return lookup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('input_artifact', type=Path, help='Actual input to the homophone stage, e.g. 02_align.json')
    parser.add_argument('homophone_artifact', type=Path, help='Saved 04_homophone_resolution.json from the same run')
    parser.add_argument('reference', type=Path, help='Reference script (text or markdown, one line per utterance)')
    parser.add_argument('--output-csv', type=Path, required=True)
    parser.add_argument('--output-summary', type=Path, required=True)
    parser.add_argument('--threshold', type=float, default=0.6, help='Minimum alignment ratio for a sentence')
    parser.add_argument('--confirmations', type=Path,
                        help='Optional explicit human-evidence catalog; exact input hash/source coordinates only, never edits text')
    parser.add_argument('--trace-targets', action='store_true',
                        help='Add a target_trace to each row: mapping to one morpheme, current eligibility, the ASR confidence '
                             'used by the generation-audit gate, and the recorded audits, shadow candidates and decisions. '
                             'No candidate lookup unless --lookup-candidates')
    parser.add_argument('--lookup-candidates', action='store_true',
                        help='Also call the current lexical candidate lookup for uniquely mapped, eligible targets (loads '
                             'the language-model dependencies). A recomputation with the current code and default '
                             'configuration, not the historical candidates')
    parser.add_argument('--include-near-reading-rows', action='store_true',
                        help='Also write near_reading rows to the CSV. They are always listed in the summary; other tools '
                             'read CSV rows as same-reading candidates, so this is off by default')
    args = parser.parse_args(argv)
    if not 0 < args.threshold <= 1:
        parser.error('Threshold must be in (0, 1]')
    for path in (args.output_csv, args.output_summary):
        if path.exists():
            parser.error(f'{path} already exists; choose a new path')
    source = json.loads(args.input_artifact.read_text(encoding='utf-8'))
    stage = json.loads(args.homophone_artifact.read_text(encoding='utf-8'))
    if source.get('run_name') != stage.get('run_name') or source.get('source_path') != stage.get('source_path'):
        parser.error('Artifacts must come from the same run and source')
    if source.get('status') != 'succeeded' or stage.get('status') != 'succeeded' or stage.get('stage') != 'homophone-resolution':
        parser.error('Expected successful input and homophone-resolution artifacts')
    if source.get('stage') not in {'whisper', 'reviewed-transcript-corrections', 'whisperx-alignment', 'qwen-repair'}:
        parser.error('Input must be the stage immediately before homophone resolution')
    try:
        _validate_input_matches_output(source, stage, allow_review_only=True)
    except ValueError as error:
        parser.error(str(error))
    from jp_learning_platform.infrastructure.homophone_resolver import (
        BertMaskedLanguageHomophoneCandidateGenerator, SudachiReadingAnalyzer)
    analyzer = SudachiReadingAnalyzer()
    trace = None
    if args.trace_targets or args.lookup_candidates:
        lookup = None
        if args.lookup_candidates:
            lookup = BertMaskedLanguageHomophoneCandidateGenerator(analyzer=analyzer).lexical_candidates_for
        trace = TargetTrace(analyzer, lookup=lookup)
    rows, summary = reference_diff(source, stage, args.reference.read_text(encoding='utf-8-sig'),
                                   analyzer, _sudachi_dictionary_readings(), trace=trace,
                                   reference_name=str(args.reference), threshold=args.threshold,
                                   include_near_rows=args.include_near_reading_rows)
    if args.confirmations is not None:
        from jp_learning_platform.homophone_confirmation_layer import attach_confirmations
        try:
            rows, summary = attach_confirmations(
                rows, summary, source, sha256(args.input_artifact.read_bytes()).hexdigest(),
                json.loads(args.confirmations.read_text(encoding='utf-8')))
        except (ValueError, TypeError) as error:
            parser.error(str(error))
        summary['confirmation_layer']['catalog_path'] = str(args.confirmations)
        summary['confirmation_layer']['catalog_sha256'] = sha256(args.confirmations.read_bytes()).hexdigest()
    summary['provenance'] = {'input_artifact': str(args.input_artifact), 'input_sha256': sha256(args.input_artifact.read_bytes()).hexdigest(),
                             'homophone_artifact': str(args.homophone_artifact), 'homophone_sha256': sha256(args.homophone_artifact.read_bytes()).hexdigest(),
                             'reference': str(args.reference), 'reference_sha256': sha256(args.reference.read_bytes()).hexdigest(),
                             'run_name': source.get('run_name')}
    for path in (args.output_csv, args.output_summary):
        path.parent.mkdir(parents=True, exist_ok=True)
    with args.output_csv.open('x', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows({**row, **{key: json.dumps(row[key], ensure_ascii=False, sort_keys=True)
                                   if key in row else '' for key in ('target_trace', 'confirmation')}}
                         for row in rows)
    with args.output_summary.open('x', encoding='utf-8') as file:
        json.dump(summary, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write('\n')
    print(f"Wrote {args.output_csv} ({len(rows)} review rows) and {args.output_summary}")
    for key, value in sorted(summary['counts'].items()):
        print(f'  {key}: {value}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
