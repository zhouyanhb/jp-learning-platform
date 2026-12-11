"""Compare stored model tracks only inside user-confirmed complete, clean windows."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
from experiments.speaker_turn_sample_probe import dominant, overlaps


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def checked_range(value, lower, upper):
    if (not isinstance(value, list) or len(value) != 2 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value)):
        raise ValueError('Invalid reviewed range')
    a, b = value
    if not lower <= a < b <= upper:
        raise ValueError('Reviewed range outside model context')
    return [a, b]


def evaluate(review, model, holdout=None):
    if review.get('source') != 'utterance-window-review-v1' or not isinstance(review.get('results'), list):
        raise ValueError('Expected an utterance-window review export')
    cases = {c['id']: c for c in model['cases']}
    if holdout is not None:
        cases['holdout-episode2-85-86'] = {
            'id': 'holdout-episode2-85-86', 'audio': holdout['audio'], 'audio_sha256': holdout['audio_sha256'],
            'context_start': holdout['start_seconds'],
            'context_end': holdout['start_seconds'] + holdout['duration_seconds'],
            'turns': holdout['turns'], 'relation': 'different_speakers',
            'relation_evidence': 'SRT character labels; alignment unverified'}
    results=[]; seen=set()
    for item in review['results']:
        ident=item.get('id')
        if ident not in cases or ident in seen:
            raise ValueError(f'Unknown or duplicate review case: {ident}')
        seen.add(ident); case=cases[ident]
        relation=item.get('relation', '')
        if relation not in ('', 'same', 'different', 'uncertain'):
            raise ValueError(f'Invalid speaker relation: {ident}')
        record={'id': ident, 'left_status': item.get('left-proposal'),
                'right_status': item.get('right-proposal'), 'user_relation': relation or 'not_provided',
                'reference_relation': case.get('relation'), 'reference_evidence': case.get('relation_evidence'),
                'user_note': item.get('note', ''), 'comparison_status': 'not_comparable'}
        if item.get('left-proposal') != 'complete_clean' or item.get('right-proposal') != 'complete_clean':
            record['reason']='one_or_both_windows_not_confirmed_complete_and_clean'
            results.append(record);continue
        if relation not in ('same', 'different'):
            record['reason']='user_speaker_relation_not_confirmed'
            results.append(record);continue
        lower,upper=case['context_start'],case['context_end']
        left=checked_range(item.get('left-proposal-range'),lower,upper)
        right=checked_range(item.get('right-proposal-range'),lower,upper)
        if left[1] > right[0]:
            raise ValueError(f'Overlapping verified windows: {ident}')
        if sha256(case['audio']) != case['audio_sha256']:
            raise ValueError(f'Audio hash mismatch: {ident}')
        l=overlaps(*left,case['turns']);r=overlaps(*right,case['turns']);la,ra=dominant(l),dominant(r)
        observation=('same' if la==ra else 'different') if la and ra else 'uncertain'
        ref=case.get('relation');ref_short={'same_speaker':'same','different_speakers':'different'}.get(ref)
        record.update(comparison_status='compared' if observation!='uncertain' else 'model_insufficient_speech',
                      left_range=left,right_range=right,left_overlap=l,right_overlap=r,model_observation=observation,
                      agrees_with_user=None if observation=='uncertain' else observation==relation,
                      reference_conflict=(ref_short is not None and ref_short != relation))
        results.append(record)
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('review',type=Path);p.add_argument('model',type=Path);p.add_argument('--holdout',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.output.exists():p.error('output already exists')
    review=json.loads(a.review.read_text());model=json.loads(a.model.read_text());holdout=json.loads(a.holdout.read_text()) if a.holdout else None
    rows=evaluate(review,model,holdout)
    data={'review':str(a.review),'review_sha256':sha256(a.review),'model':str(a.model),'model_sha256':sha256(a.model),
          'holdout':str(a.holdout) if a.holdout else None,'holdout_sha256':sha256(a.holdout) if a.holdout else None,
          'note':'Only user-confirmed clean complete audio windows can be compared. Local model labels are not person identities; no new model inference or production change.', 'cases':rows}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    for r in rows:print(r['id'],r['comparison_status'],r.get('model_observation',''),r.get('reference_conflict',''))
if __name__=='__main__':main()
