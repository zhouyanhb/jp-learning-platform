"""Round 28C: exploratory CTC measurements, not a selector or repair decision."""
import argparse
import hashlib
import importlib.metadata
import json
import math
import sys
from pathlib import Path

import numpy as np
import torch
from pcm_preflight import (MANIFEST, RATE, PCMCache, PreflightError, check_hashes,
                           file_digest, pcm_digest, require, slice_pcm)
from candidate_generation import compare_preflight
from candidate_feature_diagnostics import bind_reviews, verify_wav
from ctc_core import ctc_log_probability


def geometry(kernels, strides):
    require(len(kernels) == len(strides) and bool(kernels), 'Invalid convolution geometry')
    width, hop = 1, 1
    for k, s in zip(kernels, strides):
        require(type(k) is int and type(s) is int and k > 0 and s > 0, 'Invalid convolution geometry')
        width += (k-1)*hop
        hop *= s
    return width, hop


def frame_mask(n, width, hop, lo, hi, mode):
    require(all(type(x) is int for x in (n,width,hop,lo,hi)) and n>=0 and width>0 and hop>0 and 0<=lo<hi, 'Invalid frame mask inputs')
    starts = torch.arange(n, dtype=torch.int64)*hop
    if mode == 'center':
        centers2 = 2*starts + width - 1
        return (2*lo <= centers2) & (centers2 < 2*hi)
    if mode == 'full_conv_support':
        return (lo <= starts) & (starts+width <= hi)
    raise ValueError('Unknown frame mask mode')


def restricted_logp(lp, ids, blank, mask):
    """Outside mask only original blank logP is allowed; never renormalize."""
    require(mask.dtype == torch.bool and tuple(mask.shape)==(lp.shape[0],), 'Invalid mask')
    masked=lp.clone()
    masked[~mask] = -torch.inf
    masked[~mask,blank] = lp[~mask,blank]
    return ctc_log_probability(masked,ids,blank)


def finite_or_none(x):
    return float(x) if math.isfinite(x) else None


def delta(a,b):
    return finite_or_none(a-b)


def strict_ids(tokens, dictionary, blank):
    require(bool(tokens) and all(t in dictionary for t in tokens), 'Unsupported CTC target token', 'BLOCKED')
    ids=[dictionary[t] for t in tokens]
    require(all(type(i) is int and i>=0 and i!=blank for i in ids), 'Invalid CTC token IDs')
    return ids


def emission(pcm, infer, width, hop, vocab):
    require(len(pcm)>=width, 'PCM shorter than model convolution support', 'BLOCKED')
    lp=infer(pcm)
    require(isinstance(lp,torch.Tensor) and lp.device.type=='cpu' and lp.ndim==2 and tuple(lp.shape)==((len(pcm)-width)//hop+1,vocab), 'Unexpected emission shape; geometry unverified', 'BLOCKED')
    require(bool(torch.isfinite(lp).all()) and bool(torch.allclose(torch.logsumexp(lp,dim=-1),torch.zeros(lp.shape[0],dtype=lp.dtype),atol=1e-4,rtol=0)), 'Invalid log probabilities')
    return lp


def score_sample(pcm, offset, candidates, tokens, dictionary, blank, vocab, width, hop, infer):
    """Label-free measurements. No cross-sample threshold or candidate selection."""
    ids=strict_ids(tokens,dictionary,blank)
    require(type(blank) is int and 0<=blank<vocab and all(i<vocab for i in ids), 'Token outside emission vocabulary')
    whole=emission(pcm,infer,width,hop,vocab)
    full=ctc_log_probability(whole,ids,blank)
    require(math.isfinite(full), 'Target has no finite path in diagnostic window', 'BLOCKED')
    rows=[]
    for c in candidates:
        a,b=c['start_sample']-offset,c['end_sample_exclusive']-offset
        crop=slice_pcm(pcm,a,b)
        # Short crops are explicitly unscorable; never zero-fill or extend them.
        crop_result={'status':'BLOCKED','reason':'PCM shorter than convolution support'}
        if len(crop)>=width:
            lp=emission(crop,infer,width,hop,vocab)
            h0,h1,h2=[ctc_log_probability(lp,t,blank) for t in ([],ids,ids+ids)]
            crop_result=dict(status='OK' if math.isfinite(h1) else 'NO_TARGET_PATH', frames=lp.shape[0],
                             emission_sha256=pcm_digest(lp.numpy()), logp_blank=finite_or_none(h0),
                             logp_target=finite_or_none(h1),logp_double_target=finite_or_none(h2),
                             target_minus_blank=delta(h1,h0),target_minus_double=delta(h1,h2),
                             logp_target_per_frame=finite_or_none(h1/lp.shape[0]))
        restrictions={}
        for mode in ('center','full_conv_support'):
            mask=frame_mask(whole.shape[0],width,hop,a,b,mode)
            restricted=restricted_logp(whole,ids,blank,mask)
            require(not math.isfinite(restricted) or restricted<=full+1e-4, 'Restricted mass exceeds full mass')
            restrictions[mode]=dict(allowed_frames=int(mask.sum()),status='OK' if math.isfinite(restricted) else 'NO_TARGET_PATH',
                                    logp=finite_or_none(restricted),log_mass_fraction=delta(restricted,full),
                                    mass_fraction=math.exp(min(0,restricted-full)) if math.isfinite(restricted) else 0.0)
        rows.append(dict(candidate_id=c['candidate_id'],start_sample=c['start_sample'],end_sample_exclusive=c['end_sample_exclusive'],
                         wav_sha256=c['wav_sha256'],crop=crop_result,restricted=restrictions))
    return dict(target_tokens=tokens,target_ids=ids,full_frames=whole.shape[0],full_emission_sha256=pcm_digest(whole.numpy()),full_logp_target=full,candidates=rows)


class WhisperXBackend:
    def __init__(self):
        import whisperx
        self.model, meta=whisperx.load_align_model(language_code='ja',device='cpu')
        self.model.eval()
        cfg=self.model.config
        require(getattr(cfg,'model_type',None)=='wav2vec2' and not getattr(cfg,'add_adapter',False), 'Unsupported model geometry', 'BLOCKED')
        self.width,self.hop=geometry(list(cfg.conv_kernel),list(cfg.conv_stride))
        self.dictionary=meta['dictionary']; self.blank=self.dictionary['<pad>']; self.vocab=cfg.vocab_size
        require(cfg.pad_token_id==self.blank,'Blank ID mismatch','BLOCKED')
        h=hashlib.sha256()
        for name,t in sorted(self.model.state_dict().items()):
            t=t.detach().cpu().contiguous()
            h.update(json.dumps([name,str(t.dtype),list(t.shape)],separators=(',',':')).encode()); h.update(t.reshape(-1).view(torch.uint8).numpy().tobytes())
        self.metadata=dict(model_name=cfg._name_or_path,model_type=cfg.model_type,model_state_sha256=h.hexdigest(),
                           config_sha256=hashlib.sha256(cfg.to_json_string().encode()).hexdigest(),
                           dictionary_sha256=hashlib.sha256(json.dumps(self.dictionary,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
                           torch_version=str(torch.__version__),whisperx_version=importlib.metadata.version('whisperx'),
                           transformers_version=importlib.metadata.version('transformers'),device='cpu',
                           blank_id=self.blank,vocab_size=self.vocab,conv_width=self.width,conv_hop=self.hop,
                           input='raw mono float32 16kHz; no external normalization or padding')

    def infer(self,pcm):
        with torch.inference_mode():
            logits=self.model(torch.from_numpy(pcm.copy()).unsqueeze(0)).logits
            return torch.log_softmax(logits.float(),dim=-1)[0].contiguous()


def run(root, report_path, review_path, output, backend_factory=WhisperXBackend):
    root=Path(root).resolve(); report_path=Path(report_path).resolve(); review_path=Path(review_path).resolve(); output=Path(output).resolve()
    require(not output.exists(), 'Output already exists')
    manifest=root/MANIFEST
    report=json.loads(report_path.read_text()); review=json.loads(review_path.read_text())
    report_sha=file_digest(report_path); review_sha=file_digest(review_path); manifest_sha=file_digest(manifest)
    require(report.get('scope')=='exploratory_recovery_candidate_generation' and report.get('status')=='OK' and report.get('manifest_and_preflight_unchanged') is True, 'Unaccepted candidate report')
    require(report['manifest_sha256']==manifest_sha, 'Manifest mismatch')
    preflight_path=Path(report['preflight_path']); preflight_sha=file_digest(preflight_path)
    require(preflight_sha==report['preflight_sha256'], 'Preflight mismatch')
    pre=json.loads(preflight_path.read_text())
    require(pre.get('status')=='OK' and pre.get('manifest_sha256')==manifest_sha, 'Unaccepted preflight')
    previous={s['sample_id']:s for s in pre['samples']}
    require(len(previous)==len(pre['samples'])==len(report['samples']) and set(previous)=={s['sample_id'] for s in report['samples']}, 'Sample scope mismatch')
    labels=bind_reviews(report,review,report_sha)
    cache=PCMCache(); backend=None; rows=[]
    for s in report['samples']:
        sid=s['sample_id']; p=s['pcm_preflight']; compare_preflight(previous[sid],p)
        require(s['status']=='OK','Candidate sample not OK'); check_hashes(p['historical_evidence_sha256'])
        pcm,source_sha,full_sha=cache.get(p['source_audio'])
        require(source_sha==p['source_sha256'] and full_sha==p['full_pcm_sha256'] and len(pcm)==p['total_pcm_samples'],'Source PCM changed')
        offset=p['window_start_sample']; window=slice_pcm(pcm,offset,p['window_end_sample'])
        require(pcm_digest(window)==p['window_pcm_sha256'] and len(window)==p['actual_window_samples'],'Window PCM changed')
        anchors=p['anchors']; positions=[a['global_sample'] for a in anchors]
        require(positions==s['anchor_samples'] and bool(positions) and positions==sorted(positions) and [a['target_index'] for a in anchors]==list(range(len(anchors))), 'Anchor mismatch')
        for c in s['candidates']:
            lo,hi=c['start_sample'],c['end_sample_exclusive']
            require(offset<=lo<=positions[0]<=positions[-1]<hi<=offset+len(window),'Invalid candidate hull')
            path=(report_path.parent/c['audio_path']).resolve(); require(path.is_relative_to(report_path.parent),'WAV outside run directory')
            verify_wav(path,c,slice_pcm(window,lo-offset,hi-offset))
        if backend is None: backend=backend_factory()
        result=score_sample(window,offset,s['candidates'],[a['token'] for a in anchors],backend.dictionary,backend.blank,backend.vocab,backend.width,backend.hop,backend.infer)
        # Labels attached only after all scoring for this sample.
        rows.append(dict(sample_id=sid,**result,labels={c['candidate_id']:labels[sid,c['candidate_id']] for c in s['candidates']}))
        print(f'{sid}: {len(result["candidates"])} candidates scored',flush=True)
    require(backend is not None,'No samples')
    require(all(file_digest(path)==digest for path,digest in ((manifest,manifest_sha),(preflight_path,preflight_sha),(report_path,report_sha),(review_path,review_sha))),'Input changed during scoring')
    for s in report['samples']:
        p=s['pcm_preflight']; check_hashes(p['historical_evidence_sha256']); require(file_digest(p['source_audio'])==p['source_sha256'],'Recording changed')
        for c in s['candidates']: require(file_digest(report_path.parent/c['audio_path'])==c['wav_sha256'],'WAV changed')
    out=dict(scope='round28c_ctc_competition_diagnostic_only',status='OK',candidate_report_sha256=report_sha,manual_review_sha256=review_sha,
             manifest_sha256=manifest_sha,preflight_sha256=preflight_sha,model=backend.metadata,unique_full_decodes=len(cache.items),samples=rows)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as f: json.dump(out,f,ensure_ascii=False,indent=2,allow_nan=False); f.write('\n')
    print(f'Report: {output}',flush=True); return out


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',type=Path,default=Path.cwd()); p.add_argument('--candidates',type=Path,required=True); p.add_argument('--review',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    try: run(a.root,a.candidates,a.review,a.output); return 0
    except (PreflightError,OSError,ValueError,TypeError,KeyError,RuntimeError,ImportError) as e:
        print(f'CTC diagnostics refused: {e}',file=sys.stderr); return 1


if __name__=='__main__': raise SystemExit(main())
