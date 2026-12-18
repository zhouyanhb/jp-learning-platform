"""Candidate generation integration: actual frozen core, no model inference."""
import copy
import json
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

import candidate_generation as cg
from pcm_preflight import PCMCache, PreflightError, RATE, MANIFEST, check_sample, file_digest, pcm_digest
from test_pcm_preflight import fixture


def signal():
    pcm = np.zeros(10000, dtype='<f4')
    pcm[400:1000] = .1
    pcm[2200:4200] = .6
    pcm[4700:5900] = .4
    pcm[7800:8500] = .2
    return pcm


def test_real_core_all_thresholds_and_hull(tmp_path):
    pcm=signal(); offset=123456; anchors=[offset+2500,offset+3500,offset+5000]
    r=cg.generate(pcm,offset,anchors,tmp_path/'audio')
    assert r['anchor_samples']==anchors
    assert set(r['regions_by_threshold'])=={'0.01','0.03','0.05'}
    assert r['candidates']
    assert len({(c['start_sample'],c['end_sample_exclusive']) for c in r['candidates']})==len(r['candidates'])
    assert any(set(c['source_mapping']['source_thresholds'])==set(cg.THRESHOLDS) for c in r['candidates'])
    assert any(c['adjacent_region_risk'] for c in r['candidates'])
    for c in r['candidates']:
        a,b=c['start_sample'],c['end_sample_exclusive']
        assert offset<=a<=min(anchors)<=max(anchors)<b<=offset+len(pcm)
        assert c['local_start_sample']==a-offset and c['local_end_sample_exclusive']==b-offset
        assert c['anchor_count']==3 and c['pronunciation_completeness']=='UNASSESSED'
        seg=pcm[a-offset:b-offset]
        path=tmp_path/'audio'/c['audio_path']
        assert file_digest(path)==c['wav_sha256'] and pcm_digest(seg)==c['float32_pcm_sha256']
        with wave.open(str(path),'rb') as f:
            assert (f.getframerate(),f.getnchannels(),f.getsampwidth(),f.getnframes())==(16000,1,2,b-a)
            assert f.readframes(b-a)==(seg*32767).astype('<i2').tobytes()
        for source in c['source_mapping']['sources']:
            assert source['threshold'] in cg.THRESHOLDS
            group=r['regions_by_threshold'][str(source['threshold'])]
            assert source['region_ranges_local']==[[group[i]['start_sample'],group[i]['end_sample_exclusive']] for i in source['included_regions']]


def test_no_candidate_silence(tmp_path):
    r=cg.generate(np.zeros(1000,dtype='<f4'),100,[100],tmp_path/'audio')
    assert r['candidates']==[] and not list((tmp_path/'audio').iterdir())
    assert all(not rs for rs in r['regions_by_threshold'].values())


@pytest.mark.parametrize('offset,anchors',[(False,[0]),(-1,[0]),(100,[]),(100,[99]),(100,[10100]),(100,[True]),(100,[101.0]),(100,[200,150])])
def test_reject_bad_coordinates(tmp_path,offset,anchors):
    with pytest.raises(PreflightError):
        cg.generate(signal(),offset,anchors,tmp_path/'audio')
    assert not (tmp_path/'audio').exists()


def test_quantization_clipping_no_wrap(tmp_path):
    seg=np.array([-2.,-1.,-.5,0,.5,1,2],dtype='<f4')
    info=cg.export_wav(tmp_path/'x.wav',seg)
    assert info['clipped_samples']==2 and info['frames']==7
    with wave.open(str(tmp_path/'x.wav'),'rb') as f:
        assert np.frombuffer(f.readframes(7),dtype='<i2').tolist()==[-32767,-32767,-16383,0,16383,32767,32767]
    with pytest.raises(FileExistsError):
        cg.export_wav(tmp_path/'x.wav',seg)


def test_existing_output_refused(tmp_path):
    p=tmp_path/'audio';p.mkdir();(p/'keep').write_text('unchanged')
    with pytest.raises(FileExistsError):
        cg.generate(signal(),100,[2500],p)
    assert (p/'keep').read_text()=='unchanged'


@pytest.mark.parametrize('field,value',[('source_sha256','wrong'),('full_pcm_sha256','wrong'),('window_pcm_sha256','wrong'),('window_start_sample',1),('actual_window_samples',5),('historical_evidence_unchanged',False),('loader_status','INVALID'),('seek_comparison',{'exact':False})])
def test_reverification_refuses_changed_input(fixture,field,value):
    root,sample,adapted,cache,_=fixture
    current=check_sample(root,sample,adapted,cache)
    previous=copy.deepcopy(current);previous[field]=value
    with pytest.raises(PreflightError):
        cg.compare_preflight(previous,current)


def test_reverification_all_anchors_and_temp_path(fixture):
    root,sample,adapted,cache,_=fixture
    current=check_sample(root,sample,adapted,cache)
    previous=copy.deepcopy(current)
    previous['standardized_evidence_path']='old.json'
    previous['anchors'][0]['evidence_path']='old.json'
    cg.compare_preflight(previous,current)
    previous['anchors'].pop()
    with pytest.raises(PreflightError,match='anchor sequence'):
        cg.compare_preflight(previous,current)


@pytest.mark.skipif(shutil.which('ffmpeg') is None,reason='ffmpeg unavailable')
def test_runner_end_to_end_actual_decode_and_loader(tmp_path,fixture,monkeypatch):
    root,sample,adapted,_,_=fixture
    # Use the genuine Loader result of the fixture and a real synthetic WAV.
    # Only scope discovery/adaptation are replaced, not PCM checks or core generation.
    source=Path(sample['source_audio'])
    pcm=(np.sin(np.arange(17000)*.1)*12000).astype('<i2')
    with wave.open(str(source),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(RATE);f.writeframes(pcm.tobytes())
    m=root/MANIFEST;m.parent.mkdir(parents=True)
    m.write_text(json.dumps({'samples':[dict(sample,candidates=[{'forbidden':'reference data'}])]}))
    prior=check_sample(root,sample,adapted,PCMCache())
    assert prior['status']=='OK',prior
    report=root/'prior.json'
    report.write_text(json.dumps(dict(status='OK',manifest_unchanged=True,scope='current_pcm_preflight_not_historical_byte_identity',
        manifest_sha256=file_digest(m),ffmpeg_version=subprocess.run(['ffmpeg','-version'],capture_output=True,text=True).stdout.splitlines()[0],samples=[prior])))
    monkeypatch.setattr(cg,'RECOVERY_SCOPE',('synthetic',))
    def adapt(root,entry,out):
        assert 'candidates' not in entry
        return adapted
    monkeypatch.setattr(cg,'adapt_sample',adapt)
    result=cg.run(root,report,root/'out')
    assert result['status']=='OK',result
    row=result['samples'][0]
    assert row['anchor_samples']==[16032,16064,16096] and row['candidates']
    assert result['unique_full_decodes']==1
    assert result['manifest_and_preflight_unchanged']
    assert json.loads((root/'out/candidate_details.json').read_text())==result
    for c in row['candidates']:
        assert (root/'out'/c['audio_path']).is_file()
    # Change the prior report's expected waveform digest. Fresh PCM alone is
    # insufficient to authorize reuse. No candidate WAV may be published.
    changed=json.loads(report.read_text());changed['samples'][0]['window_pcm_sha256']='wrong'
    report.write_text(json.dumps(changed))
    refused=cg.run(root,report,root/'refused')
    assert refused['status']=='INVALID' and refused['candidate_count']==0
    assert not list((root/'refused').rglob('*.wav'))
