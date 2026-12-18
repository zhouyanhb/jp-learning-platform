import json
import hashlib
from pathlib import Path
import numpy as np
import pytest
import round28g_shadow_ranker as m
import round28g_prepare_clean_controls as c
import round28e_candidate_selector_v1 as v1


def row(rid,h,t,relation='TARGET_MATCH',status='OK'):
    return dict(review_id=rid,start_sample=0,end_sample_exclusive=1000,wav_sha256='a'*64,ctc_status=status,relation=relation,head_rms_80=h,tail_rms_80=t,alias_minus_blank=1,alias_logp_per_frame=-.001)


def test_unknown_is_review_only():
    r=m.rank([row('a',.01,.01,'UNKNOWN'),row('b',.2,.1)])
    assert r==dict(review_candidate='a',ranking_status='REVIEW_ONLY',action='ABSTAIN')


def test_head_matters():
    assert m.rank([row('a',.5,0),row('b',.01,.02)])['review_candidate']=='b'


def test_contamination_hint_veto():
    assert m.rank([row('a',0,0,'EXTRA_TEXT_HINT'),row('b',.1,.1)])['review_candidate']=='b'


def test_tie_order_invariance():
    rows=[row('a',.1,.2),row('b',.2,.1)]
    assert m.rank(rows)==m.rank(rows[::-1])==dict(review_candidate=None,ranking_status='TIE',action='ABSTAIN')


@pytest.mark.parametrize('bad',[None,float('nan'),float('inf'),-1,True])
def test_missing_boundary(bad):
    assert m.rank([row('a',bad,.1)])['ranking_status']=='MISSING_BOUNDARY_EVIDENCE'


def test_single_candidate_never_authorizes():
    r=row('a',0,0);assert v1.choose([r])['decision']=='PROPOSE';assert m.rank([r])['action']=='ABSTAIN'


def test_blocked():
    assert m.rank([row('a',0,0,status='BLOCKED')])['review_candidate'] is None


def test_duplicate():
    with pytest.raises(ValueError):m.rank([row('a',0,0),row('a',0,0)])


def test_trim_geometry():
    assert c.trim_spans(1000,17000)==[('head_trim_from_clean',4200,17000),('tail_trim_from_clean',1000,13800)]
    assert c.trim_spans(0,400)==[('head_trim_from_clean',100,400),('tail_trim_from_clean',0,300)]


def test_control_preparation(tmp_path,monkeypatch):
    source=tmp_path/'source.mp3';source.write_bytes(b'test source');pcm=np.linspace(-.5,.5,20000,dtype='<f4');b=c.base
    old=tmp_path/'old';ctx=b.make_clip(pcm,0,20000,old,'context.wav');ref=b.make_clip(pcm,1000,17000,old,'ref.wav');ref.update(review_id='probe_01',variant_sources=['pad_120ms'])
    rec=dict(path=str(source),current_source_sha256=b.sha(source.read_bytes()),full_pcm_sha256=b.sha(pcm.tobytes()),total_samples=len(pcm))
    sample=dict(sample_id=1,stable_id='s',recording='r',source_audio=str(source),current_source_sha256=rec['current_source_sha256'],role='target_audio_pilot',target_text='あ',left_text='あ',right_text='い',context=ctx,candidates=[ref])
    p=dict(recordings=[rec],samples=[sample]);r=dict(records=[dict(sample_id=1,review_id='probe_01',span_completeness='complete',extra_speech='no',target_occurrence='1')]);monkeypatch.setattr(c.frozen,'preflight',lambda *a:(p,r,{'pool':'test'}));monkeypatch.setattr(b,'decode',lambda p:pcm)
    out=tmp_path/'out';report=c.prepare(None,None,None,None,None,out);assert report['candidate_count']==2
    s=report['samples'][0];assert s['clean_reference']['wav_sha256']==ref['wav_sha256'];assert all(x['label_status']=='UNASSESSED' and x['frames']==12800 for x in s['candidates']);assert 'round28g_clean_controls_review.json' in (out/'pilot_review.html').read_text();assert 'audio(section,s.clean_reference)' in (out/'pilot_review.html').read_text()
    for x in [s['context'],s['clean_reference'],*s['candidates']]:assert b.sha((out/x['audio_path']).read_bytes())==x['wav_sha256']
