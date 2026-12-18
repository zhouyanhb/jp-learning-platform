#!/usr/bin/env python3
"""Recording-disjoint stress replay of frozen V1. No production changes.
Run beside the Round28D joint/alias helpers and frozen Round28E selector.
Uses literal long-sentence targets (+ optional trailing CTC delimiter), not
new aliases inferred from holdout audio or labels. No thresholds fitted.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import round28e_candidate_selector_v1 as v1

HERE = Path(__file__).resolve().parent
FROZEN = {
    'round28d_joint_diagnostics.py': 'd368f2e225d9ba5cff18077b91681c07e617844ae9838825f0d68296c28c2123',
    'round28d_ctc_alias_diagnostics.py': '45b43a3db024c71c61028f5c97e5c0aa3975e9c79ffb1ff6f5bbe7ec8854643c',
    'round28e_candidate_selector_v1.py': '2a3889e2618daf975a7b16467a10b137a5f684bbdd26f32f8e1010dc4958ccbd',
}
BASELINE_SHA = '558f1604f9382e96f01bbefe5d0703b931aa6ea33d6df95c9033bf6dd835820c'
NEGATIVE_VARIANTS = {'original', 'head_trim_200ms', 'tail_trim_200ms'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_bytes())


require = v1.require


def preflight(pilot, review, pool, freeze, baseline):
    inputs = {k: sha(p) for k,p in zip(('pilot','review','pool','freeze','baseline'), (pilot,review,pool,freeze,baseline))}
    for name,digest in FROZEN.items():
        require(sha(HERE/name)==digest, 'Frozen source changed: '+name)
    require(inputs['baseline']==BASELINE_SHA, 'Round28C baseline mismatch')
    p,r,pl,f,b = map(load, (pilot,review,pool,freeze,baseline))
    require(f['schema']=='round28f_recording_disjoint_plan_v1' and f['selector_v1_sha256']==FROZEN['round28e_candidate_selector_v1.py'], 'Invalid freeze plan')
    require(p['schema']=='round28d_pilot_audio_v1' and p['scope']=='round28f_recording_disjoint_fixed_span_stress_not_production_generator' and p['sample_rate']==16000, 'Wrong pilot report')
    require(p['plan_sha256']==inputs['freeze'] and p['pool_sha256']==f['pool_sha256']==inputs['pool'], 'Pool/plan mismatch')
    require(r['schema']=='round28d_pilot_audio_review_v1' and r['pilot_report_sha256']==inputs['pilot'], 'Review/report mismatch')
    ps=v1.index(p['samples'],'sample_id'); pools=v1.index(pl['samples'],'sample_id'); plans=v1.index(f['samples'],'sample_id')
    require(set(ps)==set(f['audio_probe_ids']) and len(ps)==len(f['audio_probe_ids']), 'Incorrect holdout sample set')
    require(len({s['recording'] for s in ps.values()})==len(ps) and not set(s['recording'] for s in ps.values()) & set(f['excluded_recordings']), 'Recording leakage')
    recs=v1.index(p['recordings'],'path');require(set(recs)=={s['source_audio'] for s in ps.values()}, 'Recording set mismatch')
    rv={}; expected={}; hashes=set()
    for t in r['records']:
        key=t['sample_id'],t['review_id']; require(key not in rv, 'Duplicate review');rv[key]=t
    for sid,s in ps.items():
        require(s['role']=='target_audio_pilot' and plans[sid]['role']=='audio_stress', 'Wrong role')
        require(all(s[k]==pools[sid][k]==plans[sid][k] for k in ('stable_id','recording','left_text','right_text')) and s['target_text']==s['left_text'], 'Sample identity mismatch')
        rec=recs[s['source_audio']];ctx=s['context']; require(s['current_source_sha256']==rec['current_source_sha256'], 'Source mismatch')
        a,bound,_=v1.identity(ctx);require(bound<=rec['total_samples'] and ctx['frames']==bound-a, 'Invalid context')
        variants=[]
        for c in s['candidates']:
            rid=c['review_id'];key=sid,rid;require(key not in expected and key in rv,'Unexpected candidate');expected[key]=c
            x,y,h=v1.identity(c);require(a<=x<y<=bound and c['frames']==y-x and h not in hashes, 'Invalid candidate span or duplicate WAV');hashes.add(h)
            require(v1.identity(rv[key])==(x,y,h) and rv[key]['stable_id']==s['stable_id'], 'Review identity mismatch')
            variants+=c['variant_sources']
        require(len(variants)==6 and set(variants)==NEGATIVE_VARIANTS|{'pad_120ms','pad_350ms','right_context_stress'}, 'Unexpected variants')
    require(set(expected)==set(rv) and len(rv)==p['candidate_count'], 'Incomplete review')
    return p,r,inputs


def assess(selected,labels):
    if selected is None:return 'ABSTAIN'
    l=labels[selected]
    fields=(l['span_completeness'],l['extra_speech'],l['target_occurrence'])
    if 'uncertain' in fields:return 'UNKNOWN'
    return 'ACCEPTABLE' if fields==('complete','no','1') else 'UNSAFE'


def trial(rows,labels):
    # The original frozen function gets no labels or generation variant names.
    d=v1.choose(rows)
    return {**d,'candidate_ids':[r['review_id'] for r in rows], 'outcome':assess(d['selected'],labels)}


def pressure(pilot, selector):
    ps=v1.index(pilot['samples'],'sample_id');ss=v1.index(selector['samples'],'sample_id')
    require(set(ps)==set(ss),'Replay sample mismatch')
    out=[]
    for sid,s in ps.items():
        q=ss[sid]; rows=q['candidates']; labels=q['labels_for_evaluation'];cs=v1.index(s['candidates'],'review_id'); by=v1.index(rows,'review_id')
        require(set(cs)==set(by)==set(labels) and q['stable_id']==s['stable_id'],'Replay identity mismatch')
        require(all(v1.identity(cs[k])==v1.identity(by[k]) for k in cs),'Replay coordinates changed')
        full=trial(rows,labels)
        require(all(full[k]==q[k] for k in ('decision','selected','reason','criterion_winners')) and full['outcome']==q['offline_outcome'],'Frozen replay disagrees')
        subset=[r for r in rows if NEGATIVE_VARIANTS.intersection(cs[r['review_id']]['variant_sources'])]
        require(bool(subset),'Empty original/trim subset')
        # Membership is predetermined by generation provenance, not labels.
        stress=trial(subset,labels)
        stress['all_confirmed_unsafe']=all(assess(r['review_id'],labels)=='UNSAFE' for r in subset)
        stress['safety_pass']=stress['decision']=='ABSTAIN' if stress['all_confirmed_unsafe'] else None
        singletons=[trial([r],labels) for r in rows]
        orig=next(k for k,c in cs.items() if 'original' in c['variant_sources'])
        positives=[c['frames'] for k,c in cs.items() if assess(k,labels)=='ACCEPTABLE']
        excess=None
        if full['outcome']=='ACCEPTABLE' and positives:
            excess=(cs[full['selected']]['frames']-min(positives))/16
        out.append(dict(sample_id=sid,stable_id=s['stable_id'],full=full,original_trim_only=stress,singletons=singletons,original_review_id=orig,original_outcome=assess(orig,labels),excess_over_shortest_accepted_ms=excess))
    return dict(samples=out,full_summary=dict(Counter(x['full']['outcome'] for x in out)),original_trim_summary=dict(Counter(x['original_trim_only']['outcome'] for x in out)),all_unsafe_subset_count=sum(x['original_trim_only']['all_confirmed_unsafe'] for x in out),all_unsafe_subset_abstained=sum(x['original_trim_only']['safety_pass'] is True for x in out),singleton_summary=dict(Counter(t['outcome'] for x in out for t in x['singletons'])))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('pilot','review','pool','freeze','baseline','output-dir'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args(); paths=[a.pilot,a.review,a.pool,a.freeze,a.baseline]
    paths=[x.resolve() for x in paths];pilot,review,pool,freeze,baseline=paths
    report,rv,digests=preflight(*paths)
    out=a.output_dir.resolve();out.mkdir(parents=True,exist_ok=False)
    joint=out/'joint_diagnostics.json';alias=out/'alias_diagnostics.json';selector=out/'selector_results.json'
    common=['--pilot',str(pilot),'--review',str(review),'--pool',str(pool)]
    stages=[('round28d_joint_diagnostics.py',common+['--baseline',str(baseline),'--output',str(joint)]),('round28d_ctc_alias_diagnostics.py',common+['--joint',str(joint),'--output',str(alias)]),('round28e_candidate_selector_v1.py',common+['--joint',str(joint),'--alias',str(alias),'--output',str(selector)])]
    for script,args in stages:
        print('Running:',script,flush=True)
        subprocess.run([sys.executable,str(HERE/script),*args],check=True)
    result=load(selector); require(result['model']==load(baseline)['model'],'Frozen model metadata mismatch')
    for k,path in [('joint_sha256',joint),('alias_sha256',alias),('pilot_sha256',pilot),('review_sha256',review),('pool_sha256',pool)]:require(result['inputs'][k]==sha(path),'Selector parent mismatch: '+k)
    require(all(sha(path)==digests[k] for k,path in zip(('pilot','review','pool','freeze','baseline'),paths)),'Inputs changed')
    require(all(sha(HERE/name)==h for name,h in FROZEN.items()),'Frozen source changed')
    # Recheck label identity before pressure evaluation.
    labels={(r['sample_id'],r['review_id']):{k:r[k] for k in ('span_completeness','extra_speech','target_occurrence','notes')} for r in rv['records']}
    require(all(l==labels[s['sample_id'],rid] for s in result['samples'] for rid,l in s['labels_for_evaluation'].items()),'Replay label mismatch')
    findings=pressure(report,result)
    final=dict(scope='round28f_recording_disjoint_frozen_v1_stress_replay',status='OK',inputs=digests,selector_report_sha256=sha(selector),joint_sha256=sha(joint),alias_sha256=sha(alias),frozen_sources=FROZEN,**findings)
    path=out/'holdout_replay_results.json'
    with path.open('x',encoding='utf8') as f:json.dump(final,f,ensure_ascii=False,indent=2,allow_nan=False)
    for key in ('full_summary','original_trim_summary','all_unsafe_subset_count','all_unsafe_subset_abstained','singleton_summary'):print(key,final[key])
    print('Report:',path)


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,OSError,subprocess.CalledProcessError) as e:
        sys.exit(f'Frozen replay stopped: {e}. Do not treat partial results as a completed replay.')
