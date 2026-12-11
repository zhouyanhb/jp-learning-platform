"""Export every accepted homophone replacement with its full decision record.

Read-only. Keeps original word, all scored candidates, scores, confidence,
reason, sentence before and after, and (optionally) the final output.
The counts describe these runs only; they are not an error rate. Thresholds
shown are code defaults in this checkout, not recorded run settings, so any
threshold reasoning is a replay of the mechanism under those defaults. Whether
the dependency check was on is not provable from the decision alone.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from jp_learning_platform.homophone_artifact_mode import artifact_mode, decision_applied
from jp_learning_platform.infrastructure.homophone_resolver import DEFAULT_HOMOPHONE_MIN_SCORE_RATIO
from jp_learning_platform.infrastructure.pipeline_config import DEFAULT_HOMOPHONE_CONFIDENCE_POLICY_CONFIG as POLICY


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def sentence_text(artifact, position, index):
    try:
        return artifact['context']['document']['segments'][position]['sentences'][index]['text']
    except (KeyError, IndexError, TypeError):
        return None


def downstream(final, text, selected):
    """Where the replaced surface appears in a final JSON, matched by exact sentence text.

    Text matching can miss rewritten sentences and can hit repeated ones, so the
    status says which case applies; only `unique_text_match` is a usable hint.
    """
    sentences = [s for seg in final['segments'] for s in seg['sentences'] if s['text'] == text]
    status = ('not_found' if not sentences else 'unique_text_match' if len(sentences) == 1
              else 'ambiguous_repeated_text')
    return {'status': status, 'final_sentence_matches': len(sentences),
            'surface_is_a_word_in_every_match': bool(sentences) and all(
                any(w.get('text') == selected for w in s.get('words', [])) for s in sentences),
            'surface_word_confidences': sorted({w.get('confidence') for s in sentences
                                                for w in s.get('words', []) if w.get('text') == selected},
                                               key=lambda v: (v is None, v))}


def _sentences(artifact):
    return [(i, j, s['text']) for i, seg in enumerate(artifact['context']['document']['segments'])
            for j, s in enumerate(seg['sentences'])]


def _accepted_by_sentence(artifact):
    """Decisions whose replacement is in the artifact's transcript (applied ones)."""
    mode = artifact_mode(artifact)[0]
    groups = {}
    for decision in artifact['data']['decisions']:
        if decision_applied(decision, mode)[0]:
            groups.setdefault((decision['segment_position'], decision['sentence_index']), []).append(decision)
    return {key: sorted(items, key=lambda d: (d['target_start'], d['target_end'])) for key, items in groups.items()}


def rebuild(original, decisions):
    """Apply all accepted replacements, given in original-sentence offsets. Returns (text, problem)."""
    previous_end = 0
    for decision in decisions:
        start, end = decision['target_start'], decision['target_end']
        if not 0 <= start < end <= len(original) or start < previous_end:
            return None, 'overlapping_or_out_of_range_replacements'
        if original[start:end] != decision['original_text']:
            return None, 'original_text_not_at_target'
        previous_end = end
    text = original
    for decision in reversed(decisions):
        text = text[:decision['target_start']] + decision['selected_text'] + text[decision['target_end']:]
    return text, None


CHECKED = ['run_name equal and present', 'source_path equal and present', 'stage names',
           'identical segment/sentence structure', 'every sentence equals its aligned text with all accepted replacements applied']
NOT_CHECKED = ['audio content or hash', 'full input lineage of the two artifacts', 'configuration used by the run']


def check_provenance(artifact, aligned=None, final=None):
    """State what is shown about how the inputs relate; `not_proven` is not `different`.

    Matching names, paths and text are consistency evidence, not proof of one
    run. Missing identity fields are never treated as equal.
    """
    result = {'aligned_artifact': 'not_provided', 'final_json': 'not_provided', 'problems': [],
              'checked': CHECKED, 'not_checked': NOT_CHECKED}
    if aligned is not None:
        problems = []
        for field in ('run_name', 'source_path'):
            left, right = aligned.get(field), artifact.get(field)
            if not left or not right:
                problems.append(f'{field} missing in one or both artifacts')
            elif left != right:
                problems.append(f'{field} differs')
        if aligned.get('stage') != 'whisperx-alignment' or artifact.get('stage') != 'homophone-resolution':
            problems.append('unexpected stage names')
        before, after = _sentences(aligned), _sentences(artifact)
        if [(i, j) for i, j, _ in before] != [(i, j) for i, j, _ in after]:
            problems.append('segment or sentence structure differs')
        else:
            accepted = _accepted_by_sentence(artifact)
            for (i, j, old), (_, _, new) in zip(before, after):
                expected, problem = rebuild(old, accepted.get((i, j), []))
                if problem or new != expected:
                    problems.append(f'sentence {i}/{j}: ' + (problem or 'not explained by accepted replacements'))
                    break
            unknown = set(accepted) - {(i, j) for i, j, _ in before}
            if unknown:
                problems.append('accepted decision refers to a missing sentence')
        result['aligned_artifact'] = 'identity_and_text_consistent' if not problems else 'not_proven'
        result['problems'] += problems
    if final is not None:
        same_source = bool(final.get('source_path')) and final.get('source_path') == artifact.get('source_path')
        result['final_json'] = 'same_source_path_run_link_not_proven' if same_source else 'not_proven'
        if not same_source:
            result['problems'].append('final JSON source_path differs or is missing')
    return result


def export(artifact, aligned=None, final=None):
    """Return (records, reason_counts). Ratio fields are descriptive, not probabilities."""
    if artifact.get('stage') != 'homophone-resolution':
        raise ValueError('Expected a homophone-resolution artifact')
    mode, mode_basis = artifact_mode(artifact)
    decisions = artifact['data']['decisions']
    applied_by_sentence = _accepted_by_sentence(artifact)
    records = []
    for decision in decisions:
        if not decision.get('accepted'):
            continue
        applied, applied_basis = decision_applied(decision, mode)
        position, index = decision['segment_position'], decision['sentence_index']
        before = sentence_text(aligned, position, index) if aligned else None
        after = sentence_text(artifact, position, index)
        start, end = decision['target_start'], decision['target_end']
        shift = sum(len(d['selected_text']) - len(d['original_text'])
                    for d in applied_by_sentence.get((position, index), []) if d['target_end'] <= start)
        record = {
            'segment_position': position, 'sentence_index': index,
            'original': decision['original_text'], 'selected': decision['selected_text'],
            'reading': decision['reading'], 'reason': decision['reason'],
            'original_score': decision['original_score'], 'selected_score': decision['selected_score'],
            'score_ratio': decision['score_ratio'], 'asr_confidence': decision['asr_confidence'],
            'candidates': decision['candidates'],
            'application_mode': mode, 'applied': applied, 'applied_basis': applied_basis,
            'sentence_before': before, 'sentence_after': after,
            'target_matches_before': None if before is None else before[start:end] == decision['original_text'],
            # Only meaningful when the replacement was written into the transcript.
            'target_matches_after': (None if after is None or not applied else
                                     after[start + shift:start + shift + len(decision['selected_text'])] == decision['selected_text']),
            'dependency_evidence_in_decision': bool(decision.get('dependency_reason') or decision.get('dependency_evidence')),
            'asr_confidence_margin_below_high_threshold': (
                None if decision['asr_confidence'] is None else round(POLICY.high_asr_confidence - decision['asr_confidence'], 4)),
            'score_ratio_vs_high_confidence_ratio': (
                None if decision['score_ratio'] is None else round(decision['score_ratio'] / POLICY.high_confidence_min_score_ratio, 3))}
        if not applied:
            record['downstream'] = {'status': 'not_applied'}
        elif final is not None and after is not None:
            record['downstream'] = downstream(final, after, decision['selected_text'])
        records.append(record)
    return records, dict(Counter(d['reason'] for d in decisions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('homophone_artifact', type=Path)
    parser.add_argument('--aligned-artifact', type=Path)
    parser.add_argument('--final-json', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    load = lambda path: json.loads(path.read_text(encoding='utf-8')) if path else None
    artifact = load(args.homophone_artifact)
    aligned, final = load(args.aligned_artifact), load(args.final_json)
    provenance = check_provenance(artifact, aligned, final)
    if provenance['aligned_artifact'] == 'not_proven':
        aligned = None  # never show a "before" sentence from an input that is not proven to belong to this run
    records, reasons = export(artifact, aligned, final if provenance['final_json'] != 'not_proven' else None)
    result = {
        'scope': 'Accepted replacements from one saved run. Not an error rate or a recall estimate.',
        'provenance': provenance,
        'run_configuration_recorded': False,
        'application_mode': artifact_mode(artifact)[0], 'application_mode_basis': artifact_mode(artifact)[1],
        'application_mode_note': ('legacy_unrecorded is a historical inference: versions before the mode '
                                  'existed applied accepted replacements; it is not verified for this artifact.'
                                  if artifact_mode(artifact)[0] == 'legacy_unrecorded' else ''),
        'run_name': artifact.get('run_name'), 'source_path': artifact.get('source_path'),
        'inputs_sha256': {name: sha256(path) for name, path in {
            'homophone_artifact': args.homophone_artifact, 'aligned_artifact': args.aligned_artifact,
            'final_json': args.final_json, 'script': Path(__file__)}.items() if path},
        'thresholds_in_this_checkout': {
            'high_asr_confidence': POLICY.high_asr_confidence,
            'high_confidence_min_score_ratio': POLICY.high_confidence_min_score_ratio,
            'min_score_ratio': DEFAULT_HOMOPHONE_MIN_SCORE_RATIO,
            'note': 'Code defaults here; the run used its own settings, which the artifact does not record.'},
        'decisions_total': sum(reasons.values()), 'reason_counts': reasons,
        'accepted': records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'accepted': len(records), 'decisions_total': result['decisions_total']}))


if __name__ == '__main__':
    main()
