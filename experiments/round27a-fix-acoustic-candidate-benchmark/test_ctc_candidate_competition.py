import itertools
import json
import math

import numpy as np
import pytest
import torch

import ctc_candidate_competition as mod
from ctc_candidate_competition import (geometry, frame_mask, restricted_logp, score_sample,
                                       strict_ids, emission, delta, run)
from candidate_generation import PCM_FIELDS, ANCHOR_FIELDS
from pcm_preflight import MANIFEST, PCMCache, PreflightError, file_digest, pcm_digest
from test_candidate_feature_diagnostics import report_review, fixture_pcm


def collapse(path, blank=0):
    return [x for i,x in enumerate(path) if x!=blank and (i==0 or x!=path[i-1])]


@pytest.mark.parametrize('target', [[1], [1,1], [1,2], []])
@pytest.mark.parametrize('mask', [[True,True,True,True], [False,True,True,False], [False]*4])
def test_restricted_matches_brute_force(target,mask):
    probs=torch.tensor([[.3,.5,.2],[.2,.3,.5],[.4,.4,.2],[.7,.2,.1]],dtype=torch.float64)
    expected=sum(math.prod(float(probs[i,x]) for i,x in enumerate(p))
                 for p in itertools.product(range(3),repeat=4)
                 if collapse(p)==target and all(m or x==0 for m,x in zip(mask,p)))
    got=restricted_logp(probs.log(),target,0,torch.tensor(mask))
    assert math.exp(got)==pytest.approx(expected,abs=1e-12)


def test_geometry_and_half_open():
    assert geometry([10,3,3,3,3,2,2],[5,2,2,2,2,2,2])==(400,320)
    assert frame_mask(4,4,2,2,6,'center').tolist()==[False,True,True,False]
    assert frame_mask(4,4,2,2,6,'full_conv_support').tolist()==[False,True,False,False]


@pytest.mark.parametrize('kernels,strides', [([],[]),([3],[0]),([True],[2]),([3,2],[2])])
def test_invalid_geometry(kernels,strides):
    with pytest.raises(PreflightError): geometry(kernels,strides)


@pytest.mark.parametrize('tokens,dictionary', [(['不存在'],{'二':1}), (['二'],{'二':0}), (['二'],{'二':True}), ([],{})])
def test_no_silent_target_substitution(tokens,dictionary):
    with pytest.raises(PreflightError): strict_ids(tokens,dictionary,0)


def infer(pcm):
    n=(len(pcm)-4)//2+1
    return torch.tensor([.65,.25,.10],dtype=torch.float64).log().repeat(n,1)


def candidate(cid,lo,hi):
    return dict(candidate_id=cid,start_sample=lo,end_sample_exclusive=hi,wav_sha256=cid)


def test_score_nested_monotonic_and_no_labels():
    pcm=np.zeros(12,dtype='<f4'); cs=[candidate('a',102,108),candidate('b',100,112)]
    result=score_sample(pcm,100,cs,['二'],{'二':1},0,3,4,2,infer)
    a,b=result['candidates']; assert result['full_frames']==5
    for mode in ('center','full_conv_support'):
        assert 0<a['restricted'][mode]['mass_fraction']<b['restricted'][mode]['mass_fraction']==1
    cs[0]['span_completeness']='truncated_end'
    assert score_sample(pcm,100,cs,['二'],{'二':1},0,3,4,2,infer)==result


def test_short_crop_and_impossible_repeat():
    result=score_sample(np.zeros(12,dtype='<f4'),0,[candidate('a',0,2),candidate('b',0,4)],['二'],{'二':1},0,3,4,2,infer)
    a,b=result['candidates']; assert a['crop']['status']=='BLOCKED'
    assert a['restricted']['full_conv_support']['mass_fraction']==0
    assert b['crop']['logp_double_target'] is None and b['crop']['target_minus_double'] is None
    json.dumps(result,allow_nan=False)


def test_incompatible_emission():
    with pytest.raises(PreflightError): emission(np.zeros(12,dtype='<f4'),lambda x:torch.ones(6,3),4,2,3)
    with pytest.raises(PreflightError): emission(np.zeros(12,dtype='<f4'),lambda x:torch.ones(5,3),4,2,3)


def test_delta_missing():
    assert delta(-math.inf,-math.inf) is None and delta(0,-math.inf) is None


class FakeBackend:
    dictionary={'二':1}; blank=0; vocab=3; width=400; hop=320; metadata={'test_backend':True}
    def infer(self,pcm):
        n=(len(pcm)-self.width)//self.hop+1
        return torch.tensor([.65,.25,.10],dtype=torch.float64).log().repeat(n,1)


def test_integration(tmp_path,monkeypatch):
    report,review,_=report_review(tmp_path); pcm=fixture_pcm(); source=tmp_path/'source.mp3'; source.write_bytes(b'fixture')
    evidence=tmp_path/'evidence.txt'; evidence.write_text('fixture')
    manifest=tmp_path/MANIFEST; manifest.parent.mkdir(parents=True); manifest.write_text('{}'); m=file_digest(manifest)
    p={k:None for k in PCM_FIELDS}; p.update(sample_id='arbitrary',target_text='2',status='OK',adapter_status='OK',loader_status='OK',historical_evidence_unchanged=True,finite_pcm=True,source_audio=str(source),source_sha256=file_digest(source),full_pcm_sha256=pcm_digest(pcm),window_pcm_sha256=pcm_digest(pcm),total_pcm_samples=len(pcm),window_start_sample=0,window_end_sample=len(pcm),actual_window_samples=len(pcm),historical_evidence_sha256={str(evidence):file_digest(evidence)})
    a={k:None for k in ANCHOR_FIELDS}; a.update(global_sample=1000,target_index=0,token='二'); p['anchors']=[a]
    pre=tmp_path/'pre.json'; pre.write_text(json.dumps(dict(status='OK',manifest_sha256=m,samples=[p])))
    report.update(scope='exploratory_recovery_candidate_generation',status='OK',manifest_and_preflight_unchanged=True,manifest_sha256=m,preflight_path=str(pre),preflight_sha256=file_digest(pre)); report['samples'][0].update(status='OK',pcm_preflight=p,anchor_samples=[1000])
    rp=tmp_path/'candidate_details.json'; rp.write_text(json.dumps(report)); review.update(manifest_sha256=m,candidate_report_sha256=file_digest(rp)); rv=tmp_path/'review.json'; rv.write_text(json.dumps(review))
    monkeypatch.setattr(mod,'PCMCache',lambda:PCMCache(decoder=lambda path:pcm.copy()))
    result=run(tmp_path,rp,rv,tmp_path/'out.json',FakeBackend)
    assert result['status']=='OK' and result['samples'][0]['target_tokens']==['二']
    assert result['samples'][0]['labels']['a']['span_completeness']=='complete'
    assert result['samples'][0]['candidates'][0]['crop']['frames']==4
    with pytest.raises(PreflightError): run(tmp_path,rp,rv,tmp_path/'out.json',FakeBackend)
    (tmp_path/'a.wav').write_bytes(b'corrupt')
    with pytest.raises(PreflightError): run(tmp_path,rp,rv,tmp_path/'out2.json',FakeBackend)
    assert not (tmp_path/'out2.json').exists()
