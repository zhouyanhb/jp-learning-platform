#!/usr/bin/env python3
"""Round 28G-2: matched clean/trim measurements. No gate fitting or repair.
Run beside the frozen Round28D/F modules. Labels joined only after measurement.
"""
import argparse
import hashlib
import json
from pathlib import Path
import math
from collections import Counter
import round28f_replay_frozen_v1 as frozen
import round28e_candidate_selector_v1 as v1

require = v1.require
RATE = 16000

def load(path):
    return json.loads(Path(path).read_bytes())

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def clip_identity(c):
    a,b,h = v1.identity(c)
    require(type(c['frames']) is int and c['frames']==b-a,'Bad frame count')
    p=c['float32_pcm_sha256']
    require(isinstance(p,str) and len(p)==64 and all(x in '0123456789abcdef' for x in p),'Bad PCM hash')
    return a,b,h,p

def labels(review):
    out={}
    for r in review['records']:
        k=(r['sample_id'],r['review_id'])
        require(k not in out,'Duplicate review record')
        require(r['span_completeness'] in ('complete','truncated_start','truncated_end','truncated_both','no_target','uncertain') and r['extra_speech'] in ('yes','no','uncertain') and r['target_occurrence'] in ('0','1','2_plus','uncertain'),'Invalid label')
        out[k]=r
    return out

def preflight(paths):
    digests={k:sha(p) for k,p in paths.items()}
    parent,pr,parents=frozen.preflight(*(paths[k] for k in ('parent_pilot','parent_review','pool','freeze','baseline')))
    p,r,j,h=(load(paths[k]) for k in ('pilot','review','parent_joint','parent_replay'))
    require(p['schema']=='round28d_pilot_audio_v1' and p['scope']=='round28g_matched_clean_control_stress_development_only' and p['sample_rate']==RATE,'Wrong clean pilot')
    require(p['parent_inputs']==parents and p['pool_sha256']==parents['pool'],'Parent mismatch')
    require(r['schema']=='round28d_pilot_audio_review_v1' and r['pilot_report_sha256']==digests['pilot'],'Review hash mismatch')
    require(h['scope']=='round28f_recording_disjoint_frozen_v1_stress_replay' and h['status']=='OK' and h['inputs']==parents and h['joint_sha256']==digests['parent_joint'] and h['frozen_sources']==frozen.FROZEN,'Parent replay mismatch')
    require(j['scope']=='round28d_joint_diagnostics_no_selection' and j['status']=='OK','Bad parent joint report')
    for k,v in [('pilot_report_sha256','pilot'),('manual_review_sha256','review'),('pool_sha256','pool'),('baseline_sha256','baseline')]:require(j[k]==parents[v],'Parent joint mismatch '+k)
    require(v1.index(p['recordings'],'path')==v1.index(parent['recordings'],'path'),'Recording mismatch')
    ps,ns,js=(v1.index(x['samples'],'sample_id') for x in (parent,p,j));require(set(ps)==set(ns)==set(js),'Sample set mismatch')
    old,new=labels(pr),labels(r);expected=set(); hashes=set()
    for sid,s in ns.items():
        o=ps[sid];q=js[sid]
        require(all(s[k]==o[k] for k in ('stable_id','recording','source_audio','current_source_sha256','role','target_text','left_text','right_text')),'Sample mismatch')
        require(q['stable_id']==s['stable_id'] and q['target_text']==s['target_text'],'Parent joint sample mismatch')
        require(s['context']==o['context'],'Context mismatch')
        cs=v1.index(o['candidates'],'review_id'); ref=s['clean_reference'];rid=ref['parent_review_id'];pc=cs[rid]
        require(clip_identity(ref)==clip_identity(pc),'Reference mismatch')
        clean=[c for k,c in cs.items() if tuple(old[sid,k][f] for f in ('span_completeness','extra_speech','target_occurrence'))==('complete','no','1')]
        require(clean and pc==min(clean,key=lambda c:(c['frames'],c['start_sample'],c['end_sample_exclusive'],c['review_id'])) and ref['prior_human_label']=='complete/no/1','Reference not shortest reviewed clean')
        prev=v1.index(q['candidates'],'review_id')[rid];require(v1.identity(prev)==v1.identity(ref) and prev['crop']['status']=='OK','Missing parent reference emission')
        a,b,_,_=clip_identity(ref);cut=min(3200,(b-a)//4)
        spans={'head_trim_from_clean':(a+cut,b),'tail_trim_from_clean':(a,b-cut)};seen=set()
        require(len(s['candidates'])==2,'Expected two paired trims')
        for c in s['candidates']:
            key=sid,c['review_id'];require(key not in expected and key in new,'Missing/duplicate trim');expected.add(key)
            x,y,w,_=clip_identity(c);require(w not in hashes,'Duplicate WAV');hashes.add(w)
            require(len(c['variant_sources'])==1,'Invalid trim provenance');name=c['variant_sources'][0]
            require(name in spans and name not in seen and (x,y)==spans[name],'Trim geometry mismatch');seen.add(name)
            require(new[key]['stable_id']==s['stable_id'] and v1.identity(new[key])==v1.identity(c),'Review mismatch')
    require(set(new)==expected and len(expected)==p['candidate_count'],'Review count mismatch')
    return p,old,new,js,digests

def label_fields(r):
    return {k:r[k] for k in ('span_completeness','extra_speech','target_occurrence','notes')}

def removed_span(ref,c):
    a,b,_=v1.identity(ref);x,y,_=v1.identity(c)
    if a<x<y==b:return 'head',a,x
    if a==x<y<b:return 'tail',y,b
    raise ValueError('Not a one-sided trim')

def run(paths,output):
    p,old,new,js,digests=preflight(paths)
    # Load the frozen PCM and CTC implementation only for actual measurements.
    import round28d_joint_diagnostics as d
    from round28d_ctc_alias_diagnostics import score_aliases
    require(not output.exists(),'Output exists')
    backend=d.WhisperXBackend();parent_model=load(paths['parent_joint'])['model']
    require(backend.metadata==parent_model,'Model/runtime changed')
    cache=d.PCMCache();rows=[];file_checks={};rec=v1.index(p['recordings'],'path')
    for s in p['samples']:
        sid=s['sample_id'];source=s['source_audio'];r=rec[source];q=js[sid]
        pcm,src,decoded=cache.get(source)
        require(src==r['current_source_sha256']==s['current_source_sha256'] and decoded==r['full_pcm_sha256'] and len(pcm)==r['total_samples'],'Recording changed')
        file_checks[Path(source)]=src
        ctx=s['context'];offset=ctx['start_sample'];ref=s['clean_reference'];root=paths['pilot'].parent
        def checked(c):
            x=d.check_clip(root,c,pcm);file_checks[root/c['audio_path']]=c['wav_sha256'];return x
        window=checked(ctx);peak=d.peak_rms(window)
        lo,hi=q['tight_reference_range'];tight=d.peak_rms(d.slice_pcm(pcm,lo,hi))
        require(math.isclose(peak,q['context_peak_rms'],rel_tol=1e-10,abs_tol=1e-12) and math.isclose(tight,q['tight_peak_rms'],rel_tol=1e-10,abs_tol=1e-12),'Parent RMS reference changed')
        tokens=d.target_tokens(s['target_text']);ids=d.strict_ids(tokens,backend.dictionary,backend.blank)
        require(ids==q['target_ids'],'Target IDs changed')
        def measure(c):
            clip=checked(c)
            row=dict(start_sample=c['start_sample'],end_sample_exclusive=c['end_sample_exclusive'],wav_sha256=c['wav_sha256'],float32_pcm_sha256=c['float32_pcm_sha256'],duration_ms=len(clip)/16,boundary_probes=d.acoustic(window,offset,c,peak),tight_reference_probes=d.acoustic(window,offset,c,tight))
            if len(clip)<backend.width:
                row['crop']=dict(status='BLOCKED',reason='PCM shorter than convolution support');return row
            lp=d.emission(clip,backend.infer,backend.width,backend.hop,backend.vocab)
            greedy=d.collapse(lp.argmax(dim=-1).tolist(),backend.blank);inv={v:k for k,v in backend.dictionary.items()};gt=[inv.get(i) for i in greedy]
            result=score_aliases(lp,''.join(tokens),backend.dictionary,backend.blank,greedy,gt)
            result.update(frames=len(lp),emission_sha256=d.pcm_digest(lp.numpy()),greedy_tokens=gt)
            row['crop']=result;return row
        baseline=measure(ref);prior=v1.index(q['candidates'],'review_id')[ref['parent_review_id']]
        require(baseline['crop']['emission_sha256']==prior['crop']['emission_sha256'],'Reference emission changed')
        trims=[]
        for c in s['candidates']:
            row=measure(c);side,a,b=removed_span(ref,c);start,end=a-offset,b-offset
            # Fixed 20 ms slices plus full removed span. Energy is not a speech label.
            removed=d.probe(window,start,end,peak)
            blocks=[dict(start_sample=offset+i,end_sample_exclusive=offset+min(i+320,end),**d.probe(window,i,min(i+320,end),peak)) for i in range(start,end,320)]
            row.update(review_id=c['review_id'],trim_side=side,removed_span=dict(start_sample=a,end_sample_exclusive=b,stats=removed,blocks_20ms=blocks))
            row['delta_vs_reference']={k:row['crop'][k]-baseline['crop'][k] if v1.finite(row['crop'].get(k)) and v1.finite(baseline['crop'].get(k)) else None for k in ('logp_alias_union','alias_minus_blank','alias_logp_per_frame','alias_minus_greedy')}
            trims.append(row)
        # Human labels are for offline assessment only, not feature extraction.
        rows.append(dict(sample_id=sid,stable_id=s['stable_id'],target_text=s['target_text'],context_peak_rms=peak,tight_peak_rms=tight,tight_reference_range=[lo,hi],reference=baseline,trims=trims,labels_for_evaluation={'reference':label_fields(old[sid,ref['parent_review_id']]),**{c['review_id']:label_fields(new[sid,c['review_id']]) for c in s['candidates']}}))
        cache.items.clear();print(f'{sid:03}: reference emission verified, 2 trims measured',flush=True)
    require(all(sha(paths[k])==v for k,v in digests.items()) and all(sha(k)==v for k,v in file_checks.items()),'Input changed during run')
    report=dict(scope='round28g_clean_pair_diagnostics_no_gate_no_repair',status='OK',inputs=digests,model=backend.metadata,samples=rows,reference_count=len(rows),trim_count=sum(len(r['trims']) for r in rows),automatic_action='ABSTAIN')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print('Report:',output);return report

def main():
    a=argparse.ArgumentParser(description=__doc__)
    names=('pilot','review','parent-pilot','parent-review','pool','freeze','baseline','parent-joint','parent-replay')
    for k in names:a.add_argument('--'+k,type=Path,required=True)
    a.add_argument('--output',type=Path);a.add_argument('--preflight-only',action='store_true');x=a.parse_args()
    paths={k.replace('-','_'):getattr(x,k.replace('-','_')).resolve() for k in names}
    try:
        if x.preflight_only:
            p,_,_,_,_=preflight(paths);print(f"Preflight OK: {len(p['samples'])} references, {p['candidate_count']} trims")
        else:
            require(x.output is not None,'--output required');run(paths,x.output.resolve())
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,ImportError) as e:a.exit(1,f'Diagnostics refused: {e}\n')
if __name__=='__main__':main()
