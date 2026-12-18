#!/usr/bin/env python3
"""Offline development-only selector. Never changes source audio or Pipeline.
Consumes frozen Round28D diagnostics; labels used only after selection.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
from collections import Counter


def load(path):
    raw = Path(path).read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def index(items, key):
    out = {}
    for item in items:
        k = item[key]
        require(k not in out, f'duplicate {key}: {k}')
        out[k] = item
    return out


def identity(c):
    s, e, h = (c[k] for k in ('start_sample', 'end_sample_exclusive', 'wav_sha256'))
    require(type(s) is int and type(e) is int and 0 <= s < e, 'invalid span')
    require(isinstance(h,str) and len(h)==64 and all(x in '0123456789abcdef' for x in h), 'invalid digest')
    return s,e,h


def choose(rows):
    """No labels, sample IDs, target strings, weights or learned thresholds.
    Conservative consensus of three independent *criteria*, not statistically
    independent evidence. UNKNOWN is never silently considered safe.
    """
    require(bool(rows), 'empty group')
    eligible = [r for r in rows if r['ctc_status']=='OK' and r['relation']!='EXTRA_TEXT_HINT'
                and all(finite(r[k]) for k in ('tail_rms_80','alias_minus_blank','alias_logp_per_frame'))]
    criteria = {'tail_rms_80':min, 'alias_minus_blank':max, 'alias_logp_per_frame':max}
    winners = {}
    for k,fn in criteria.items():
        if eligible:
            v=fn(r[k] for r in eligible)
            winners[k]=[r['review_id'] for r in eligible if r[k]==v]
        else:
            winners[k]=[]
    common = set.intersection(*(set(v) for v in winners.values()))
    # Missing diagnostics on a non-blocked candidate cannot be ignored.
    missing = [r['review_id'] for r in rows if r['ctc_status']=='OK' and r['relation']!='EXTRA_TEXT_HINT' and r not in eligible]
    if missing:
        reason='MISSING_EVIDENCE'
    elif len(common)!=1:
        reason='NO_UNIQUE_CONSENSUS'
    else:
        c=next(r for r in eligible if r['review_id'] in common)
        if c['relation']=='TARGET_MATCH':
            return dict(decision='PROPOSE',selected=c['review_id'],reason='CONSENSUS_TARGET_MATCH',criterion_winners=winners)
        reason='TARGET_UNCONFIRMED'
    return dict(decision='ABSTAIN',selected=None,reason=reason,criterion_winners=winners)


def run(joint,alias,pilot,review,pool_sha,joint_sha,pilot_sha,review_sha):
    require(joint['status']==alias['status']=='OK','non-OK report')
    require(joint['scope']=='round28d_joint_diagnostics_no_selection' and alias['scope']=='round28d_ctc_alias_diagnostics_development_only','unexpected scope')
    require(alias['joint_sha256']==joint_sha,'joint hash mismatch')
    for report in (joint,alias):
        for k,v in [('pilot_report_sha256',pilot_sha),('manual_review_sha256',review_sha),('pool_sha256',pool_sha)]:
            require(report[k]==v,f'{k} mismatch')
    require(pilot['pool_sha256']==pool_sha and review['pilot_report_sha256']==pilot_sha,'parent hash mismatch')
    require(joint['model']==alias['model'],'model mismatch')
    require(pilot['sample_rate']==16000,'sample rate mismatch')
    js=index(joint['samples'],'sample_id'); als=index(alias['samples'],'sample_id'); ps=index(pilot['samples'],'sample_id')
    require(set(js)==set(als)=={k for k,s in ps.items() if s['role']=='target_audio_pilot'},'sample set mismatch')
    rev={}
    controls=[]
    for r in review['records']:
        if r.get('role')=='context_control':
            s=ps[r['sample_id']]; require(s['role']=='context_control' and s['stable_id']==r['stable_id'] and s['context']['wav_sha256']==r['context_wav_sha256'],'control mismatch')
            controls.append({'sample_id':r['sample_id'],'status':'NOT_EXECUTED','manual_boundary_decision':r['boundary_decision']});continue
        key=(r['sample_id'],r['review_id']); require(key not in rev,'duplicate review');rev[key]=r
    require(len(controls)==len({c['sample_id'] for c in controls})==sum(s['role']=='context_control' for s in ps.values()),'control count mismatch')
    results=[]; seen=set(); totals=Counter(); baseline=Counter()
    for sid,s in js.items():
        a=als[sid];p=ps[sid];require(s['stable_id']==a['stable_id']==p['stable_id'],'stable ID mismatch')
        jc=index(s['candidates'],'review_id');ac=index(a['candidates'],'review_id');pc=index(p['candidates'],'review_id')
        require(set(jc)==set(ac)==set(pc)==set(s['labels'])==set(a['labels']),'candidate set mismatch')
        rows=[];labels={}
        for rid,b in jc.items():
            c=ac[rid]; q=pc[rid]; r=rev[sid,rid];seen.add((sid,rid));require(r['stable_id']==s['stable_id'],'review stable ID mismatch')
            require(identity(b)==identity(c)==identity(q)==identity(r),'candidate identity mismatch')
            label={k:r[k] for k in ('span_completeness','extra_speech','target_occurrence','notes')};require(label==s['labels'][rid]==a['labels'][rid],'label mismatch');labels[rid]=label
            x=c['crop'];y=b['crop'];require(x['status']==y['status'] and x['status'] in ('OK','BLOCKED'),'crop status mismatch')
            if x['status']=='OK':
                require(x['emission_sha256']==y['emission_sha256'],'emission mismatch')
                require(x['greedy_relation'] in ('TARGET_MATCH','EXTRA_TEXT_HINT','UNKNOWN'),'invalid relation')
                require(b['end_sample_exclusive']-b['start_sample']>=joint['model']['conv_width'],'short successful crop')
            else:require(b['end_sample_exclusive']-b['start_sample']<joint['model']['conv_width'],'unexpected blocked crop')
            probe=b['tight_reference_probes']['80']['tail_outside']; rms=probe['rms_over_window_peak_rms'] if probe else None
            require(rms is None or (finite(rms) and rms>=0),'invalid RMS')
            rows.append({'review_id':rid,'start_sample':b['start_sample'],'end_sample_exclusive':b['end_sample_exclusive'],'wav_sha256':b['wav_sha256'],'ctc_status':x['status'],'relation':x.get('greedy_relation'),'tail_rms_80':rms,'alias_minus_blank':x.get('alias_minus_blank'),'alias_logp_per_frame':x.get('alias_logp_per_frame')})
        decision=choose(rows)
        def outcome(rid):
            if rid is None:return 'ABSTAIN'
            l=labels[rid]
            if l['span_completeness']=='uncertain' or l['extra_speech']=='uncertain' or l['target_occurrence']=='uncertain':return 'UNKNOWN'
            return 'ACCEPTABLE' if (l['span_completeness'],l['extra_speech'],l['target_occurrence'])==('complete','no','1') else 'UNSAFE'
        result=outcome(decision['selected']);totals[result]+=1
        baselines={}
        for k,fn in [('tail_rms_80',min),('alias_minus_blank',max),('alias_logp_per_frame',max)]:
            valid=[r for r in rows if finite(r[k])]
            best=fn(r[k] for r in valid) if valid else None
            ids=[r['review_id'] for r in valid if r[k]==best]
            selected=ids[0] if len(ids)==1 else None
            o=outcome(selected);baseline[k,o]+=1;baselines[k]={'selected':selected,'outcome':o}
        results.append(dict(sample_id=sid,stable_id=s['stable_id'],candidates=rows,**decision,offline_outcome=result,baselines=baselines,labels_for_evaluation=labels))
    require(seen==set(rev) and len(seen)==pilot['candidate_count']==joint['candidate_count'],'review count mismatch')
    return dict(scope='round28e_selector_v1_development_replay_only',status='OK',inputs=dict(joint_sha256=joint_sha,alias_parent_sha256=alias['joint_sha256'],pilot_sha256=pilot_sha,review_sha256=review_sha,pool_sha256=pool_sha),model=joint['model'],samples=results,context_controls=controls,summary=dict(totals),baseline_summary={k:{o:n for (k2,o),n in baseline.items() if k2==k} for k in ('tail_rms_80','alias_minus_blank','alias_logp_per_frame')})


def main():
    p=argparse.ArgumentParser();
    for k in ('joint','alias','pilot','review','pool','output'):p.add_argument('--'+k,required=True,type=Path)
    a=p.parse_args();j,jh=load(a.joint);al,ah=load(a.alias);pi,ph=load(a.pilot);r,rh=load(a.review);_,poolh=load(a.pool)
    out=run(j,al,pi,r,poolh,jh,ph,rh);out['inputs']['alias_sha256']=ah
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open('x',encoding='utf-8') as f:json.dump(out,f,ensure_ascii=False,indent=2,allow_nan=False)
    for s in out['samples']:print(f"{s['sample_id']:03}: {s['decision']} {s['selected'] or '-'} {s['offline_outcome']} ({s['reason']})")
    print(out['summary']);print('Report:',a.output)

if __name__=='__main__':main()
