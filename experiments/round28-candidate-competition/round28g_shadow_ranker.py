#!/usr/bin/env python3
"""V2-A shadow ranking only. No automatic repair authorization.
Reuses V1 verified evidence joins. Labels used only for evaluation.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import round28e_candidate_selector_v1 as v1


def rank(rows):
    """Compare two boundary energies, with CTC extra text as a review veto.
    Equal weights are an exploratory baseline, not a fitted safety threshold.
    Never converts a ranking or missing CTC evidence into absolute acceptance.
    """
    v1.require(bool(rows), 'empty candidate group')
    v1.index(rows, 'review_id')
    eligible=[]
    for r in rows:
        v1.identity(r)
        if r['ctc_status']!='OK' or r['relation']=='EXTRA_TEXT_HINT':continue
        if any(not v1.finite(r.get(k)) or r[k]<0 for k in ('head_rms_80','tail_rms_80')):
            return dict(review_candidate=None, ranking_status='MISSING_BOUNDARY_EVIDENCE', action='ABSTAIN')
        if r['relation'] not in ('UNKNOWN','TARGET_MATCH'):
            raise ValueError('invalid relation')
        eligible.append(r)
    if not eligible:return dict(review_candidate=None,ranking_status='NO_ELIGIBLE',action='ABSTAIN')
    best=min(r['head_rms_80']+r['tail_rms_80'] for r in eligible)
    winners=[r['review_id'] for r in eligible if r['head_rms_80']+r['tail_rms_80']==best]
    return dict(review_candidate=winners[0] if len(winners)==1 else None,
                ranking_status='REVIEW_ONLY' if len(winners)==1 else 'TIE',action='ABSTAIN')


def outcome(rid,labels):
    if rid is None:return 'ABSTAIN'
    l=labels[rid]; fields=tuple(l[k] for k in ('span_completeness','extra_speech','target_occurrence'))
    return 'UNKNOWN' if 'uncertain' in fields else 'ACCEPTABLE' if fields==('complete','no','1') else 'UNSAFE'


def run(joint,alias,pilot,review,pool_sha,joint_sha,pilot_sha,review_sha):
    verified=v1.run(joint,alias,pilot,review,pool_sha,joint_sha,pilot_sha,review_sha)
    js=v1.index(joint['samples'],'sample_id');ps=v1.index(pilot['samples'],'sample_id'); result=[]
    for s in verified['samples']:
        sid=s['sample_id']; features=v1.index(js[sid]['candidates'],'review_id'); variants=v1.index(ps[sid]['candidates'],'review_id'); rows=[]
        for r in s['candidates']:
            probe=features[r['review_id']]['tight_reference_probes']['80']['head_outside']
            rows.append(dict(r,head_rms_80=probe['rms_over_window_peak_rms'] if probe else None))
        labels=s['labels_for_evaluation']
        def evaluate(group):
            d=rank(group);return dict(d,review_outcome=outcome(d['review_candidate'],labels),candidate_ids=[r['review_id'] for r in group])
        full=evaluate(rows); subsets=[r for r in rows if set(variants[r['review_id']]['variant_sources'])&{'original','head_trim_200ms','tail_trim_200ms'}]
        stress=evaluate(subsets) if subsets else None
        singletons=[evaluate([r]) for r in rows]
        v1_unsafe_singletons=[r['review_id'] for r in rows if v1.choose([r])['decision']=='PROPOSE' and outcome(r['review_id'],labels)=='UNSAFE']
        result.append(dict(sample_id=sid,stable_id=s['stable_id'],full=full,original_trim_only=stress,singletons=singletons,v1_unsafe_singletons=v1_unsafe_singletons))
    return dict(scope='round28g_v2a_shadow_review_only_not_automatic_repair',status='OK',samples=result,review_summary=dict(Counter(s['full']['review_outcome'] for s in result)),action_summary=dict(Counter(s['full']['action'] for s in result)),unsafe_v1_singletons=sum(len(s['v1_unsafe_singletons']) for s in result))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('joint','alias','pilot','review','pool','output'):p.add_argument('--'+k,type=Path,required=True)
    x=p.parse_args();j,jh=v1.load(x.joint);a,ah=v1.load(x.alias);pi,ph=v1.load(x.pilot);r,rh=v1.load(x.review);_,poolh=v1.load(x.pool)
    out=run(j,a,pi,r,poolh,jh,ph,rh);out['inputs']=dict(joint_sha256=jh,alias_sha256=ah,pilot_sha256=ph,review_sha256=rh,pool_sha256=poolh)
    x.output.parent.mkdir(parents=True,exist_ok=True)
    with x.output.open('x',encoding='utf8') as f:json.dump(out,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(out['review_summary'],out['action_summary'])
if __name__=='__main__':main()
