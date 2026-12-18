#!/usr/bin/env python3
"""Prepare a recording-disjoint stress probe batch; no scoring or label inference."""
import argparse, base64, json, random
from pathlib import Path
import round28d_prepare_pilot as base


def require(ok, msg):
    if not ok: raise ValueError(msg)


def variants(s, total):
    a,b,l,r,n=[base.sample(s[k]) for k in ('audio_start_seconds','audio_end_seconds','left_sentence_start','left_sentence_end','right_sentence_start')]
    require(0<=a<=l<r<=b<=total and a<=n<b,'invalid source coordinates')
    cut=min(3200,(r-l)//4)
    require(cut>0,'empty trim')
    out={}
    for name,x,y in [('original',l,r),('head_trim_200ms',l+cut,r),('tail_trim_200ms',l,r-cut),('pad_120ms',max(a,l-1920),min(b,r+1920)),('pad_350ms',max(a,l-5600),min(b,r+5600)),('right_context_stress',max(a,l-5600),min(b,max(r+5600,n+4000)))]:
        out.setdefault((x,y),[]).append(name)
    return a,b,out


def prepare(pool_path, freeze_path, root, output):
    raw=pool_path.read_bytes(); pool=json.loads(raw); freeze=json.loads(freeze_path.read_bytes())
    require(freeze['schema']=='round28f_recording_disjoint_plan_v1' and base.sha(raw)==freeze['pool_sha256'],'pool/plan mismatch')
    require(base.sha(Path(base.__file__).read_bytes())==freeze['prepare_helper_sha256'],'preparation helper changed')
    all_samples={s['sample_id']:s for s in pool['samples']}
    require(len(all_samples)==len(pool['samples']),'duplicate sample ID')
    ids=freeze['audio_probe_ids']; require(len(set(ids))==len(ids)>0,'duplicate/empty plan')
    selected=[all_samples[i] for i in ids]
    excluded=set(freeze['excluded_recordings'])
    require(all(s['recording'] not in excluded and s['context_annotation']['boundary_decision']=='keep' and s['context_annotation']['sample_status']=='valid' for s in selected),'invalid holdout scope')
    require(len({s['recording'] for s in selected})==len(selected),'duplicate recording in initial batch')
    output.mkdir(parents=True,exist_ok=False)
    report=dict(schema='round28d_pilot_audio_v1',scope='round28f_recording_disjoint_fixed_span_stress_not_production_generator',pool_sha256=base.sha(raw),plan_sha256=base.sha(freeze_path.read_bytes()),sample_rate=base.SR,recordings=[],samples=[])
    for s in selected:
        p=(root/s['source_path_to_verify']).resolve()
        require(p.is_relative_to(root.resolve()) and p.is_file(),'missing/outside source: '+str(p))
        h=base.sha(p.read_bytes()); pcm=base.decode(p); require(base.sha(p.read_bytes())==h,'source changed')
        report['recordings'].append(dict(path=str(p),current_source_sha256=h,full_pcm_sha256=base.sha(pcm.tobytes()),total_samples=len(pcm)))
        a,b,spans=variants(s,len(pcm)); ident=f"{s['sample_id']:03}"
        item=dict(sample_id=s['sample_id'],stable_id=s['stable_id'],recording=s['recording'],source_audio=str(p),current_source_sha256=h,role='target_audio_pilot',target_text=s['left_text'],left_text=s['left_text'],right_text=s['right_text'],context=base.make_clip(pcm,a,b,output,f'{ident}/context.wav'),candidates=[])
        pairs=list(spans.items()); random.Random(int(base.sha(s['stable_id'].encode())[:16],16)).shuffle(pairs)
        for i,((lo,hi),names) in enumerate(pairs,1):
            rid=f'probe_{i:02d}'; c=base.make_clip(pcm,lo,hi,output,f'{ident}/{rid}.wav'); c.update(review_id=rid,variant_sources=names,label_status='UNASSESSED'); item['candidates'].append(c)
        report['samples'].append(item); del pcm
        print(f'{ident}: {len(item["candidates"])} anonymous probes',flush=True)
    report['candidate_count']=sum(len(s['candidates']) for s in report['samples'])
    raw_report=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False).encode(); (output/'pilot_report.json').write_bytes(raw_report)
    ui=json.loads(raw_report); ui['report_sha256']=base.sha(raw_report)
    for s in ui['samples']:
        for c in [s['context'],*s['candidates']]:
            c.pop('variant_sources',None); wav=(output/c['audio_path']).read_bytes(); require(base.sha(wav)==c['wav_sha256'],'WAV changed'); c['audio_b64']=base64.b64encode(wav).decode()
    payload=json.dumps(ui,ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    html=base.HTML.replace('Round 28D','Round 28F').replace('round28d_pilot_review.json','round28f_holdout_review.json').replace('round28d-pilot-','round28f-holdout-').replace('候选不是算法修复结果。','候选不是算法修复结果。原始文本也可能有错；如目标文案错误，请选择不确定并注明。不要根据音频长短猜测。')
    (output/'pilot_review.html').write_text(html.replace('__DATA__',payload),encoding='utf-8')
    print('Report:',output/'pilot_report.json'); print('Review:',output/'pilot_review.html'); return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('pool','freeze','output-dir'): p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--root',type=Path,default=Path.cwd()); a=p.parse_args(); prepare(a.pool,a.freeze,a.root,a.output_dir)
