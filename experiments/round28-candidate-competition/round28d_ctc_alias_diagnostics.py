#!/usr/bin/env python3
"""Development-only CTC spelling alternatives; no repair or candidate selection.
Run beside round28d_joint_diagnostics.py. No frozen source is modified.
"""
import argparse
import json
import math
from pathlib import Path

from round28d_joint_diagnostics import (
    RATE, PCMCache, file_digest, pcm_digest, require, read, bind, check_clip,
    WhisperXBackend, emission, ctc_log_probability, finite_or_none, delta,
)

# Explicit lexical alternatives for this development experiment only. These are
# not a general Japanese reading converter, nor inferred from greedy output.
READINGS = {
    'ほんと': ('ほんと', 'ほんとう', '本当'),
    '一': ('一', 'いち'),
    '二': ('二', 'に'),
    '三': ('三', 'さん'),
    '三番': ('三番', 'さんばん'),
}


def log_union(values):
    finite = [v for v in values if math.isfinite(v)]
    if not finite:
        return -math.inf
    m = max(finite)
    return m + math.log(sum(math.exp(v-m) for v in finite))


def score_aliases(lp, target, dictionary, blank, greedy_ids, greedy_tokens):
    aliases = READINGS.get(target, (target,))
    variants, unsupported, seen = [], [], set()
    # Optional trailing word delimiter is an alternative output sequence,
    # not an acoustic phoneme. Never remove internal delimiters silently.
    for word in aliases:
        for surface in (word, word+'|'):
            ids = tuple(dictionary.get(t) for t in surface)
            if any(type(i) is not int or not 0 <= i < lp.shape[1] or i == blank for i in ids):
                unsupported.append(surface)
                continue
            if ids in seen:
                continue
            seen.add(ids)
            logp = ctc_log_probability(lp, list(ids), blank)
            variants.append(dict(surface=surface, ids=list(ids), logp=finite_or_none(logp)))
    require(bool(variants) and tuple(dictionary.get(t) for t in target) in seen,
            'Original target unsupported')
    h1 = log_union([r['logp'] for r in variants if r['logp'] is not None])
    h0 = ctc_log_probability(lp, [], blank)
    g = ctc_log_probability(lp, greedy_ids, blank)
    # Distinct collapsed token sequences are disjoint CTC events. The union is
    # still not a calibrated completeness or contamination probability.
    require(h1 <= 1e-4, 'Alias probability mass exceeds one')
    clean = ''.join(greedy_tokens).strip('|') if all(isinstance(t,str) for t in greedy_tokens) else None
    relation = 'UNKNOWN'
    suffix = None
    if clean in aliases:
        relation = 'TARGET_MATCH'
    elif clean:
        prefixes = [a for a in aliases if clean.startswith(a) and len(clean)>len(a)]
        if prefixes:
            relation = 'EXTRA_TEXT_HINT'
            suffix = clean[len(max(prefixes,key=len)):]
    return dict(status='OK' if math.isfinite(h1) else 'NO_TARGET_PATH',
                aliases=list(aliases), variants=variants, unsupported_variants=unsupported,
                logp_alias_union=finite_or_none(h1), alias_minus_blank=delta(h1,h0),
                alias_logp_per_frame=finite_or_none(h1/len(lp)),
                alias_minus_greedy=delta(h1,g), greedy_relation=relation,
                greedy_suffix=suffix)


def run(pilot, review, pool, joint, output, backend_factory=WhisperXBackend, cache_factory=PCMCache):
    pilot,review,pool,joint,output = [Path(x).resolve() for x in (pilot,review,pool,joint,output)]
    require(not output.exists(), 'Output exists')
    digests = {x:file_digest(x) for x in (pilot,review,pool,joint)}
    report,rv,pl,prev = map(read, (pilot,review,pool,joint))
    labels = bind(report,rv,pl,digests[pilot],digests[pool])
    require(prev['scope']=='round28d_joint_diagnostics_no_selection' and prev['status']=='OK', 'Invalid joint report')
    for k,path in [('pilot_report_sha256',pilot),('manual_review_sha256',review),('pool_sha256',pool)]:
        require(prev[k]==digests[path], 'Joint input hash mismatch: '+k)
    prev_samples = {s['sample_id']:s for s in prev['samples']}
    recovery = [s for s in report['samples'] if s['role']=='target_audio_pilot']
    require(len(prev_samples)==len(prev['samples'])==len(recovery) and set(prev_samples)=={s['sample_id'] for s in recovery}, 'Sample scope mismatch')
    recs = {r['path']:r for r in report['recordings']}
    require(len(recs)==len(report['recordings']), 'Duplicate recording')
    backend = backend_factory()
    require(backend.metadata==prev['model'], 'Model or runtime metadata changed')
    cache=cache_factory(); out=[]; files={}; decodes=0
    for source in dict.fromkeys(s['source_audio'] for s in recovery):
        r=recs[source]; pcm,src_sha,pcm_sha=cache.get(source); decodes+=1
        require(src_sha==r['current_source_sha256'] and pcm_sha==r['full_pcm_sha256'] and len(pcm)==r['total_samples'], 'Source changed')
        files[Path(source)]=src_sha
        for s in recovery:
            if s['source_audio']!=source: continue
            sid=s['sample_id']; old=prev_samples[sid]
            require(s['stable_id']==old['stable_id'] and s['current_source_sha256']==src_sha and s['target_text']==old['target_text'], 'Identity mismatch')
            target=''.join(old['target_tokens'])
            # The original target must match the prior dictionary encoding.
            require([backend.dictionary.get(t) for t in target]==old['target_ids'], 'Original token IDs changed')
            old_rows={c['review_id']:c for c in old['candidates']}
            require(len(old_rows)==len(old['candidates'])==len(s['candidates']) and set(old_rows)=={c['review_id'] for c in s['candidates']}, 'Candidate scope mismatch')
            measured=[]
            for c in s['candidates']:
                cid=c['review_id']; prior=old_rows[cid]; prior_crop=prior['crop']
                require(all(c[k]==prior[k] for k in ('start_sample','end_sample_exclusive','wav_sha256')), 'Candidate identity mismatch')
                require(labels[sid,cid]==old['labels'][cid], 'Label association mismatch')
                clip=check_clip(pilot.parent,c,pcm); files[pilot.parent/c['audio_path']]=c['wav_sha256']
                if len(clip)<backend.width:
                    require(prior_crop['status']=='BLOCKED', 'Short crop status mismatch')
                    result=dict(status='BLOCKED', reason='PCM shorter than convolution support')
                else:
                    lp=emission(clip,backend.infer,backend.width,backend.hop,backend.vocab)
                    digest=pcm_digest(lp.numpy())
                    require(prior_crop['status']=='OK' and digest==prior_crop['emission_sha256'], 'Emission differs from joint diagnostics; do not mix runs')
                    result=score_aliases(lp,target,backend.dictionary,backend.blank,prior_crop['greedy_ids'],prior_crop['greedy_tokens'])
                    result['emission_sha256']=digest
                measured.append(dict(review_id=cid,start_sample=c['start_sample'],end_sample_exclusive=c['end_sample_exclusive'],wav_sha256=c['wav_sha256'],crop=result))
            out.append(dict(sample_id=sid,stable_id=s['stable_id'],target=target,candidates=measured,labels=old['labels']))
            print(f'{sid:03}: {len(measured)} candidates',flush=True)
        cache.items.clear()
    require(sum(len(s['candidates']) for s in out)==report['candidate_count']==prev['candidate_count'], 'Candidate count mismatch')
    require(all(file_digest(p)==h for p,h in {**digests,**files}.items()), 'Input changed during run')
    result=dict(scope='round28d_ctc_alias_diagnostics_development_only',status='OK',joint_sha256=digests[joint],pilot_report_sha256=digests[pilot],manual_review_sha256=digests[review],pool_sha256=digests[pool],model=backend.metadata,unique_full_decodes=decodes,lexical_alternatives=READINGS,samples=sorted(out,key=lambda x:x['sample_id']))
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False); f.write('\n')
    print('Report:',output); return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('pilot','review','pool','joint','output'): p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    try:
        run(a.pilot,a.review,a.pool,a.joint,a.output)
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,ImportError) as e:
        p.exit(1,f'Alias diagnostics refused: {e}\n')

if __name__=='__main__': main()
