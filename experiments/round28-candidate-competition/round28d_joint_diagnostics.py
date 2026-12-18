#!/usr/bin/env python3
"""Round 28D-2: verified pilot PCM and CTC diagnostics, not a selector."""
import argparse
import json
import math
import sys
from pathlib import Path

# Reuse frozen experiments, without changing their anchor requirements.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'round27a-fix-acoustic-candidate-benchmark'))
from pcm_preflight import RATE, PCMCache, file_digest, pcm_digest, require, slice_pcm
from candidate_feature_diagnostics import PROBE_MS, peak_rms, probe, verify_wav
from ctc_candidate_competition import (WhisperXBackend, strict_ids, emission,
    finite_or_none, delta, ctc_log_probability)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def bind(report, review, pool, report_sha, pool_sha):
    require(report['schema']=='round28d_pilot_audio_v1' and report['sample_rate']==RATE, 'Invalid pilot schema/rate')
    require(review['schema']=='round28d_pilot_audio_review_v1' and review['pilot_report_sha256']==report_sha, 'Review/report mismatch')
    require(report['pool_sha256']==pool_sha, 'Pool mismatch')
    by_id={s['sample_id']:s for s in pool['samples']}
    require(len(by_id)==len(pool['samples']), 'Duplicate pool sample')
    expected={}; seen=set(); count=0
    for s in report['samples']:
        sid=s['sample_id']; require(sid not in seen and sid in by_id,'Unexpected sample'); seen.add(sid)
        p=by_id[sid]
        require(all(s[k]==p[k] for k in ('stable_id','recording','left_text','right_text')) and s['target_text']==p['left_text'],'Pool identity mismatch')
        if s['role']=='context_control':
            require(not s['candidates'],'Control must not have recovery candidates')
            expected[sid,None]=(s,s['context'])
        else:
            require(s['role']=='target_audio_pilot' and bool(s['candidates']),'Invalid pilot role')
            for c in s['candidates']:
                key=sid,c['review_id']; require(key not in expected,'Duplicate candidate'); expected[key]=(s,c); count+=1
    require(count==report['candidate_count'],'Candidate count mismatch')
    labels={}
    for r in review['records']:
        key=r['sample_id'],r.get('review_id'); require(key in expected and key not in labels,'Unexpected or duplicate review')
        s,c=expected[key]; require(r['stable_id']==s['stable_id'],'Review stable_id mismatch')
        if key[1] is None:
            require(r.get('role')=='context_control' and r['context_wav_sha256']==c['wav_sha256'],'Control mismatch')
            require(r['boundary_decision'] in ('keep','merge','move_boundary','resegment','uncertain','not_applicable'),'Invalid control label')
            labels[key]={k:r[k] for k in ('boundary_decision','notes')}
        else:
            require(all(r[k]==c[k] for k in ('start_sample','end_sample_exclusive','wav_sha256')),'Review candidate mismatch')
            require(r['span_completeness'] in ('complete','truncated_start','truncated_end','truncated_both','no_target','uncertain') and r['extra_speech'] in ('yes','no','uncertain') and r['target_occurrence'] in ('0','1','2_plus','uncertain'),'Invalid review label')
            labels[key]={k:r[k] for k in ('span_completeness','extra_speech','target_occurrence','notes')}
    require(set(expected)==set(labels),'Missing review records')
    return labels


def target_tokens(text):
    # Explicit narrow normalization, not a general Japanese number verbalizer.
    # Standalone one-digit numbers and one-digit question labels only.
    import re
    t=text.strip().rstrip('。．.').strip()
    m=re.fullmatch(r'([0-9０-９])(番?)',t)
    if m: t='零一二三四五六七八九'[int(m[1])]+m[2]
    require(bool(t),'Empty target')
    return list(t)


def acoustic(window, offset, c, ref):
    a,b=c['start_sample']-offset,c['end_sample_exclusive']-offset
    require(0<=a<b<=len(window),'Invalid candidate span')
    out={}
    for ms in PROBE_MS:
        n=ms*RATE//1000
        out[str(ms)]=dict(head_inside=probe(window,a,a+n,ref) if a+n<=b else None,
            head_outside=probe(window,a-n,a,ref),tail_inside=probe(window,b-n,b,ref) if b-n>=a else None,
            tail_outside=probe(window,b,b+n,ref))
    return out


def collapse(path, blank):
    out=[]; last=None
    for i in path:
        if i!=last and i!=blank: out.append(i)
        last=i
    return out


def crop_scores(pcm, ids, backend):
    if len(pcm)<backend.width:
        return dict(status='BLOCKED',reason='PCM shorter than convolution support')
    lp=emission(pcm,backend.infer,backend.width,backend.hop,backend.vocab)
    blank=backend.blank
    h0,h1,h2=[ctc_log_probability(lp,t,blank) for t in ([],ids,ids+ids)]
    greedy=collapse(lp.argmax(dim=-1).tolist(),blank)
    g=ctc_log_probability(lp,greedy,blank)
    inv={v:k for k,v in backend.dictionary.items()}
    return dict(status='OK' if math.isfinite(h1) else 'NO_TARGET_PATH',frames=len(lp),emission_sha256=pcm_digest(lp.numpy()),
        logp_blank=finite_or_none(h0),logp_target=finite_or_none(h1),logp_double_target=finite_or_none(h2),
        target_minus_blank=delta(h1,h0),target_minus_double=delta(h1,h2),logp_target_per_frame=finite_or_none(h1/len(lp)),
        greedy_ids=greedy,greedy_tokens=[inv.get(i) for i in greedy],greedy_logp=finite_or_none(g),target_minus_greedy=delta(h1,g))


def check_clip(run_dir,c,pcm):
    path=(run_dir/c['audio_path']).resolve()
    require(path.is_relative_to(run_dir),'WAV outside pilot directory')
    clip=slice_pcm(pcm,c['start_sample'],c['end_sample_exclusive'])
    verify_wav(path,dict(c,duration_samples=c['frames'],sample_rate=RATE,channels=1,sample_width=2),clip)
    return clip


def run(report_path, review_path, pool_path, baseline_path, output, backend_factory=WhisperXBackend, cache_factory=PCMCache):
    report_path,review_path,pool_path,baseline_path,output=[Path(p).resolve() for p in (report_path,review_path,pool_path,baseline_path,output)]
    require(not output.exists(),'Output exists')
    inputs={p:file_digest(p) for p in (report_path,review_path,pool_path,baseline_path)}
    report,review,pool,baseline=map(read,inputs)
    labels=bind(report,review,pool,inputs[report_path],inputs[pool_path])
    require(baseline['scope']=='round28c_ctc_competition_diagnostic_only' and baseline['status']=='OK','Invalid baseline')
    recs={r['path']:r for r in report['recordings']}
    require(len(recs)==len(report['recordings']) and set(recs)=={s['source_audio'] for s in report['samples']},'Recording scope mismatch')
    backend=backend_factory()
    for k in ('model_state_sha256','config_sha256','dictionary_sha256','blank_id','vocab_size','conv_width','conv_hop','input'):
        require(backend.metadata[k]==baseline['model'][k],f'Baseline model mismatch: {k}')
    cache=cache_factory(); rows=[]; controls=[]; file_checks={}; decodes=0
    for source,r in recs.items():
        pcm,src_sha,pcm_sha=cache.get(source); decodes+=1
        require(src_sha==r['current_source_sha256'] and pcm_sha==r['full_pcm_sha256'] and len(pcm)==r['total_samples'],'Recording changed')
        file_checks[Path(source)]=src_sha
        for s in report['samples']:
            if s['source_audio']!=source: continue
            sid=s['sample_id']; require(s['current_source_sha256']==src_sha,'Sample source mismatch')
            ctx=s['context']; window=check_clip(report_path.parent,ctx,pcm); offset=ctx['start_sample']
            file_checks[report_path.parent/ctx['audio_path']]=ctx['wav_sha256']
            if s['role']=='context_control':
                controls.append(dict(sample_id=sid,stable_id=s['stable_id'],label=labels[sid,None],decision_status='NOT_EXECUTED')); continue
            tokens=target_tokens(s['target_text']); ids=strict_ids(tokens,backend.dictionary,backend.blank)
            require(all(i<backend.vocab for i in ids),'Target outside vocabulary')
            # Shared reference for all candidates in a sample. The full context is
            # longer than Round 27 diagnostic windows; also report a tight union
            # reference with 80 ms margins, label-free, to expose scale dependence.
            ref=peak_rms(window)
            lo=max(offset,min(c['start_sample'] for c in s['candidates'])-1280)
            hi=min(ctx['end_sample_exclusive'],max(c['end_sample_exclusive'] for c in s['candidates'])+1280)
            tight_ref=peak_rms(slice_pcm(pcm,lo,hi)); measured=[]
            for c in s['candidates']:
                require(offset<=c['start_sample']<c['end_sample_exclusive']<=ctx['end_sample_exclusive'],'Candidate outside context')
                clip=check_clip(report_path.parent,c,pcm); file_checks[report_path.parent/c['audio_path']]=c['wav_sha256']
                measured.append(dict(review_id=c['review_id'],start_sample=c['start_sample'],end_sample_exclusive=c['end_sample_exclusive'],wav_sha256=c['wav_sha256'],
                    duration_ms=len(clip)*1000/RATE,boundary_probes=acoustic(window,offset,c,ref),tight_reference_probes=acoustic(window,offset,c,tight_ref),crop=crop_scores(clip,ids,backend)))
            rows.append(dict(sample_id=sid,stable_id=s['stable_id'],recording=s['recording'],target_text=s['target_text'],target_tokens=tokens,target_ids=ids,
                context_peak_rms=ref,tight_peak_rms=tight_ref,tight_reference_range=[lo,hi],candidates=measured,
                labels={c['review_id']:labels[sid,c['review_id']] for c in s['candidates']}))
            print(f'{sid:03}: {len(measured)} candidates, '+str(sum(c['crop']['status']=='BLOCKED' for c in measured))+' short-crop blocked',flush=True)
        # Bound memory by retaining at most one full decoded recording.
        cache.items.clear()
    require(all(file_digest(p)==h for p,h in {**inputs,**file_checks}.items()),'Input changed during diagnostics')
    rows.sort(key=lambda s:s['sample_id'])
    out=dict(scope='round28d_joint_diagnostics_no_selection',status='OK',pilot_report_sha256=inputs[report_path],manual_review_sha256=inputs[review_path],pool_sha256=inputs[pool_path],baseline_sha256=inputs[baseline_path],model=backend.metadata,unique_full_decodes=decodes,probe_ms=list(PROBE_MS),samples=rows,context_controls=controls,candidate_count=sum(len(s['candidates']) for s in rows))
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as f: json.dump(out,f,ensure_ascii=False,indent=2,allow_nan=False); f.write('\n')
    print(f'Report: {output}',flush=True); return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('pilot','review','pool','baseline','output'): p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    try: run(a.pilot,a.review,a.pool,a.baseline,a.output); return 0
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,ImportError) as e: print(f'Diagnostics refused: {e}',file=sys.stderr); return 1

if __name__=='__main__': raise SystemExit(main())
