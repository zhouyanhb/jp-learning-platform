import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from candidate_feature_diagnostics import extract_features, bind_reviews, verify_wav, stats, run
from candidate_generation import export_wav, PCM_FIELDS, ANCHOR_FIELDS
from pcm_preflight import MANIFEST, PCMCache, PreflightError, file_digest, pcm_digest
import candidate_feature_diagnostics as mod


def candidate(cid, lo, hi):
    return dict(candidate_id=cid,start_sample=lo,end_sample_exclusive=hi,generation_method='base',source_mapping={'source_thresholds':[.01]},anchor_coverage_risk=False,adjacent_region_risk=False)


def fixture_pcm():
    x=np.zeros(3200,dtype='<f4'); x[640:1600]=.3; x[1600:1920]=.03*np.sin(np.arange(320)*2*np.pi*4000/16000)
    return x


def test_margin_and_pair():
    x=fixture_pcm(); o=10000
    r=extract_features(x,o,[o+1000],[candidate('a',o+640,o+1600),candidate('b',o+640,o+1920)])
    assert r['features'][0]['trailing_anchor_margin_ms']==37.5
    p=r['nested_pairs'][0]; assert p['added_tail_ms']==20 and p['added_head'] is None
    assert p['added_tail']['high_band_energy_fraction']>.99


def test_nonzero_outside_signal():
    r=extract_features(fixture_pcm(),100,[1100],[candidate('a',740,1700)])['features'][0]
    assert r['boundary_probes']['20']['tail_outside']['rms']>0
    assert r['boundary_probes']['40']['tail_outside']['samples']==640


def test_missing_context_not_zero():
    r=extract_features(fixture_pcm(),0,[100],[candidate('a',0,320)])['features'][0]
    assert r['boundary_probes']['10']['head_outside'] is None
    assert r['boundary_probes']['40']['tail_inside'] is None
    assert r['boundary_probes']['10']['tail_outside']['rms']==0


def test_silence_undefined_normalization():
    r=stats(np.zeros(320,dtype='<f4'),0)
    assert r['rms']==0 and r['high_band_energy_fraction'] is None and r['rms_over_window_peak_rms'] is None


def test_multi_anchor():
    r=extract_features(fixture_pcm(),0,[640,1000,1500],[candidate('a',640,1600)])['features'][0]
    assert r['leading_anchor_margin_ms']==0 and r['trailing_anchor_margin_ms']==6.25


@pytest.mark.parametrize('anchors,lo,hi', [([100],101,400),([100,400],0,400),([100],0,3201),([100.0],0,400),([400,100],0,500),([],0,500)])
def test_invalid_hull(anchors,lo,hi):
    with pytest.raises(PreflightError): extract_features(fixture_pcm(),0,anchors,[candidate('a',lo,hi)])


def test_no_labels_enter_features():
    c=candidate('a',0,1600); a=extract_features(fixture_pcm(),0,[100],[c]); c['span_completeness']='truncated_end'; c['extra_speech']='yes'
    assert extract_features(fixture_pcm(),0,[100],[c])==a


def report_review(tmp_path):
    c=candidate('a',0,1600); x=fixture_pcm()[:1600]; c.update(audio_path='a.wav',duration_samples=1600,duration_ms=100.,**export_wav(tmp_path/'a.wav',x))
    report={'manifest_sha256':'m','candidate_count':1,'samples':[{'sample_id':'arbitrary','candidates':[c]}]}
    r={k:c[k] for k in ('candidate_id','audio_path','start_sample','end_sample_exclusive','frames','duration_ms')}
    r.update(sample_id='arbitrary',integrity='OK',review_status='REVIEWED',actual_wav_sha256=c['wav_sha256'],expected_wav_sha256=c['wav_sha256'],span_completeness='complete',extra_speech='no',notes='')
    review=dict(schema='round27a_manual_candidate_review_v1',candidate_report_sha256='r',manifest_sha256='m',expected_candidate_count=1,verified_count=1,reviewed_count=1,candidates=[r])
    return report,review,x


def test_review_bind(tmp_path):
    report,review,_=report_review(tmp_path); assert bind_reviews(report,review,'r')['arbitrary','a']['span_completeness']=='complete'


@pytest.mark.parametrize('key,value',[('actual_wav_sha256','bad'),('start_sample',1),('review_status','UNREVIEWED'),('extra_speech','garbage'),('candidate_id','b')])
def test_review_conflicts(tmp_path,key,value):
    r,v,_=report_review(tmp_path); v['candidates'][0][key]=value
    with pytest.raises(PreflightError): bind_reviews(r,v,'r')


def test_review_duplicate(tmp_path):
    r,v,_=report_review(tmp_path); v['candidates']*=2
    with pytest.raises(PreflightError): bind_reviews(r,v,'r')


def test_wav_verification(tmp_path):
    r,v,x=report_review(tmp_path); c=r['samples'][0]['candidates'][0]; verify_wav(tmp_path/'a.wav',c,x)
    with pytest.raises(PreflightError): verify_wav(tmp_path/'a.wav',c,x*.5)
    with (tmp_path/'a.wav').open('ab') as f: f.write(b'changed')
    with pytest.raises(PreflightError): verify_wav(tmp_path/'a.wav',c,x)


def test_synthetic_integration(tmp_path,monkeypatch):
    # Use real WAV/PCM verification and report binding, inject only the source decoder.
    report,review,_=report_review(tmp_path); pcm=fixture_pcm(); source=tmp_path/'source.mp3'; source.write_bytes(b'synthetic decoder input')
    evidence=tmp_path/'evidence.txt'; evidence.write_text('fixture')
    manifest=tmp_path/MANIFEST; manifest.parent.mkdir(parents=True); manifest.write_text('{}'); m=file_digest(manifest)
    p={k:None for k in PCM_FIELDS}; p.update(sample_id='arbitrary',target_text='X',status='OK',adapter_status='OK',loader_status='OK',historical_evidence_unchanged=True,finite_pcm=True,source_audio=str(source),source_sha256=file_digest(source),full_pcm_sha256=pcm_digest(pcm),window_pcm_sha256=pcm_digest(pcm),total_pcm_samples=len(pcm),window_start_sample=0,window_end_sample=len(pcm),actual_window_samples=len(pcm),historical_evidence_sha256={str(evidence):file_digest(evidence)})
    anchor={k:None for k in ANCHOR_FIELDS}; anchor['global_sample']=1000; p['anchors']=[anchor]
    pre=tmp_path/'pre.json'; pre.write_text(json.dumps(dict(status='OK',manifest_sha256=m,samples=[p])))
    report.update(scope='exploratory_recovery_candidate_generation',status='OK',manifest_and_preflight_unchanged=True,manifest_sha256=m,preflight_path=str(pre),preflight_sha256=file_digest(pre)); report['samples'][0].update(status='OK',pcm_preflight=p,anchor_samples=[1000])
    rp=tmp_path/'candidate_details.json'; rp.write_text(json.dumps(report)); review.update(manifest_sha256=m,candidate_report_sha256=file_digest(rp)); rv=tmp_path/'review.json'; rv.write_text(json.dumps(review))
    monkeypatch.setattr(mod,'PCMCache',lambda:PCMCache(decoder=lambda path:pcm.copy()))
    result=run(tmp_path,rp,rv,tmp_path/'out.json')
    assert result['status']=='OK' and result['samples'][0]['labels']['a']['span_completeness']=='complete'
    assert result['samples'][0]['features'][0]['trailing_anchor_margin_ms']==37.5
    with pytest.raises(FileExistsError): run(tmp_path,rp,rv,tmp_path/'out.json')
