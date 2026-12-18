#!/usr/bin/env python3
"""Matched controls derived from already-reviewed clean crops, not new holdout.
The shortest accepted crop is chosen offline using prior human labels; only
new trims need audio labels. No labels inferred from trimming geometry.
"""
import argparse,base64,json,random
from pathlib import Path
import round28d_prepare_pilot as base
import round28f_replay_frozen_v1 as frozen
import round28e_candidate_selector_v1 as v1


def trim_spans(lo,hi):
    v1.require(type(lo) is int and type(hi) is int and 0<=lo<hi,'invalid reference')
    cut=min(3200,(hi-lo)//4)
    v1.require(cut>0,'reference too short')
    return [('head_trim_from_clean',lo+cut,hi),('tail_trim_from_clean',lo,hi-cut)]


def plan(pilot,review):
    rv={(r['sample_id'],r['review_id']):r for r in review['records']};out=[]
    for s in pilot['samples']:
        clean=[]
        for c in s['candidates']:
            l=rv[s['sample_id'],c['review_id']]
            if tuple(l[k] for k in ('span_completeness','extra_speech','target_occurrence'))==('complete','no','1'):clean.append(c)
        v1.require(bool(clean),'no verified clean reference')
        c=min(clean,key=lambda x:(x['frames'],x['start_sample'],x['end_sample_exclusive'],x['review_id']))
        out.append((s,c))
    return out


def prepare(pilot,review,pool,freeze,baseline,output):
    p,r,inputs=frozen.preflight(pilot,review,pool,freeze,baseline)
    groups=plan(p,r);recs=v1.index(p['recordings'],'path');output.mkdir(parents=True,exist_ok=False)
    report=dict(schema='round28d_pilot_audio_v1',scope='round28g_matched_clean_control_stress_development_only',pool_sha256=inputs['pool'],parent_inputs=inputs,sample_rate=16000,recordings=[],samples=[])
    for s,ref in groups:
        source=Path(s['source_audio']);rec=recs[str(source)];raw=source.read_bytes();v1.require(base.sha(raw)==rec['current_source_sha256'],'source hash mismatch');pcm=base.decode(source)
        v1.require(base.sha(source.read_bytes())==rec['current_source_sha256'] and base.sha(pcm.tobytes())==rec['full_pcm_sha256'] and len(pcm)==rec['total_samples'],'PCM/source mismatch')
        report['recordings'].append(rec); sid=f"{s['sample_id']:03d}"
        ctx=s['context'];context=base.make_clip(pcm,ctx['start_sample'],ctx['end_sample_exclusive'],output,f'{sid}/context.wav')
        v1.require(v1.identity(context)==v1.identity(ctx) and context['float32_pcm_sha256']==ctx['float32_pcm_sha256'],'context mismatch')
        lo,hi,_=v1.identity(ref);reference=base.make_clip(pcm,lo,hi,output,f'{sid}/reference.wav')
        v1.require(v1.identity(reference)==v1.identity(ref) and reference['float32_pcm_sha256']==ref['float32_pcm_sha256'],'reference mismatch')
        item={k:s[k] for k in ('sample_id','stable_id','recording','source_audio','current_source_sha256','role','target_text','left_text','right_text')};item.update(context=context,candidates=[],clean_reference=dict(reference,parent_review_id=ref['review_id'],prior_human_label='complete/no/1'))
        spans=trim_spans(lo,hi);random.Random(int(base.sha(s['stable_id'].encode())[:16],16)).shuffle(spans)
        for i,(name,x,y) in enumerate(spans,1):
            rid=f'probe_{i:02d}'; c=base.make_clip(pcm,x,y,output,f'{sid}/{rid}.wav');c.update(review_id=rid,variant_sources=[name],label_status='UNASSESSED');item['candidates'].append(c)
        report['samples'].append(item);del pcm
        print(f'{sid}: clean reference verified, 2 new anonymous trims')
    report['candidate_count']=sum(len(s['candidates']) for s in report['samples']);raw=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False).encode();(output/'pilot_report.json').write_bytes(raw)
    ui=json.loads(raw);ui['report_sha256']=base.sha(raw)
    for s in ui['samples']:
        for c in [s['context'],s['clean_reference'],*s['candidates']]:
            c.pop('variant_sources',None);b=(output/c['audio_path']).read_bytes();v1.require(base.sha(b)==c['wav_sha256'],'WAV mismatch');c['audio_b64']=base64.b64encode(b).decode()
    payload=json.dumps(ui,ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    html=base.HTML.replace('Round 28D','Round 28G').replace('round28d-pilot-','round28g-clean-').replace('round28d_pilot_review.json','round28g_clean_controls_review.json').replace('audio(section,s.context);','audio(section,s.context); el("p",section,"此前已验收完整的参考音频（无需重新标注）："); audio(section,s.clean_reference);').replace('候选不是算法修复结果。','候选由完整参考音频裁剪而成。请按真实听音判断首尾是否缺失，不要根据裁剪方式推断标签。')
    (output/'pilot_review.html').write_text(html.replace('__DATA__',payload),encoding='utf8');return report

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for k in ('pilot','review','pool','freeze','baseline','output-dir'):a.add_argument('--'+k,type=Path,required=True)
    x=a.parse_args();prepare(x.pilot,x.review,x.pool,x.freeze,x.baseline,x.output_dir)
