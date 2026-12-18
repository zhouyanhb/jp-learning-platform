"""PCM preflight contract tests; only synthetic audio, no model inference."""
import json
from pathlib import Path
from types import SimpleNamespace
import shutil
import wave

import numpy as np
import pytest

from ctc_evidence_loader import CTCEvidenceLoader, CoordinateContext
from pcm_preflight import (PCMCache, PreflightError, RATE, MANIFEST, adapt_sample,
                           check_sample, compare_pcm, decode, file_digest, slice_pcm,
                           validate_pcm, window_indices)

ROOT = Path(__file__).resolve().parents[2]


def context(start=1.0, end=1.01, rate=16000):
    return CoordinateContext(start, end, rate, None, 'test')


@pytest.mark.parametrize('ctx', [context(rate=True), context(rate=8000), context(rate=16000.0),
                                 context(start=-1), context(end=float('nan')), context(end=1),
                                 context(start=True), context(end=1.000001)])
def test_invalid_context(ctx):
    with pytest.raises(PreflightError) as exc:
        window_indices(ctx)
    assert exc.value.status == 'INVALID'


def test_nonzero_window():
    assert window_indices(context()) == (16000, 16160)
    pcm = np.arange(17000, dtype='<f4')
    assert np.array_equal(slice_pcm(pcm, 16000, 16160), pcm[16000:16160])


@pytest.mark.parametrize('lo,hi', [(True,3), (0,3.0), (-1,3), (2,2), (0,11)])
def test_invalid_slice(lo,hi):
    with pytest.raises(PreflightError):
        slice_pcm(np.zeros(10, dtype='<f4'),lo,hi)


@pytest.mark.parametrize('pcm', [np.array([float('nan')],dtype='<f4'), np.array([float('inf')],dtype='<f4'),
                                  np.zeros((4,2),dtype='<f4'), np.zeros(4,dtype='float64'), np.zeros(0,dtype='<f4')])
def test_invalid_pcm(pcm):
    with pytest.raises(PreflightError):
        validate_pcm(pcm)


def test_comparison():
    a = np.array([1,0,-1],dtype='<f4')
    assert compare_pcm(a,a.copy())['exact']
    b = a.copy(); b[1] = 0.01
    result = compare_pcm(a,b)
    assert not result['exact'] and result['different_samples'] == 1
    assert result['max_abs_difference'] == pytest.approx(0.01)
    assert not compare_pcm(a,b[:2])['exact']
    b = a.copy(); b[1] = -0.0
    assert not compare_pcm(a,b)['exact']


@pytest.fixture
def fixture(tmp_path):
    source = tmp_path/'source.wav'; source.write_bytes(b'synthetic source identity')
    evidence = tmp_path/'evidence.json'
    target = 'あいう'
    rows = [dict(char=c,frame=i+1,time=1+(i+1)*0.002,probability=0.9) for i,c in enumerate(target)]
    evidence.write_text(json.dumps(dict(source=str(source),sample_rate=RATE,
        diagnostic_window=dict(start=1,end=1.01),char_alignments=rows)),encoding='utf-8')
    sample = dict(sample_id='synthetic',target_text=target,source_audio=str(source),evidence_paths=[str(evidence)])
    loaded = CTCEvidenceLoader(tmp_path).load_evidence_for_sample(sample)
    assert loaded.status.status == 'OK', loaded.status.reason
    adapted = SimpleNamespace(status=loaded.status,loader_result=loaded,anchors=loaded.anchors,
        coordinate_context=context(), standardized_evidence_path=evidence,
        provenance=dict(diagnostic_samples=160,decode_basis='full decode then sample slice; actual PCM not available',
                        evidence_sha256={str(evidence):file_digest(evidence)}))
    pcm = np.linspace(-0.2,0.2,17000,dtype='<f4')
    calls = []
    def decoder(path, *, seek=None):
        calls.append((path,seek))
        return pcm.copy() if seek is None else pcm[16000:16160].copy()
    return tmp_path,sample,adapted,PCMCache(decoder),calls


def test_public_full_pcm_all_anchors_and_cache(fixture):
    root,sample,adapted,cache,calls = fixture
    r = check_sample(root,sample,adapted,cache)
    assert r['status'] == 'OK',r
    assert r['historical_pcm_identity'] == 'BLOCKED'
    assert r['historical_evidence_unchanged']
    assert r['actual_window_samples'] == 160
    assert [a['global_sample'] for a in r['anchors']] == [16032,16064,16096]
    assert [a['local_sample'] for a in r['anchors']] == [32,64,96]
    assert check_sample(root,sample,adapted,cache)['status']=='OK'
    assert len(calls)==1


def test_seek_exact(fixture):
    root,sample,a,cache,calls = fixture
    a.provenance['decode_basis']='seek-window decode; full-PCM equivalence not yet verified'
    r=check_sample(root,sample,a,cache)
    assert r['status']=='OK' and r['seek_comparison']['exact']
    assert len(calls)==2


def test_seek_mismatch(fixture):
    root,sample,a,cache,_=fixture
    a.provenance['decode_basis']='seek-window decode; full-PCM equivalence not yet verified'
    cache.decoder=lambda path,seek=None: np.zeros(17000 if seek is None else 160,dtype='<f4')+(0 if seek is None else 0.001)
    r=check_sample(root,sample,a,cache)
    assert r['status']=='INVALID' and not r['seek_comparison']['exact']


def test_missing_source(fixture):
    root,sample,a,cache,calls=fixture
    Path(sample['source_audio']).unlink()
    r=check_sample(root,sample,a,cache)
    assert r['status']=='BLOCKED' and not calls


def test_changed_evidence(fixture):
    root,sample,a,cache,calls=fixture
    a.standardized_evidence_path.write_text('{}')
    assert check_sample(root,sample,a,cache)['status']=='INVALID'
    assert not calls


@pytest.mark.parametrize('field,value', [('diagnostic_samples',161),('total_pcm_samples',17001),('decode_basis','unknown')])
def test_metadata_conflict(fixture,field,value):
    root,sample,a,cache,_=fixture
    a.provenance[field]=value
    r=check_sample(root,sample,a,cache)
    assert r['status']==('BLOCKED' if field=='decode_basis' else 'INVALID')


def test_anchor_at_end(fixture):
    root,sample,a,cache,calls=fixture
    a.anchors[-1].global_sample=16160
    assert check_sample(root,sample,a,cache)['status']=='INVALID' and not calls


def test_partial_anchors(fixture):
    root,sample,a,cache,calls=fixture
    a.anchors=a.anchors[:1]
    assert check_sample(root,sample,a,cache)['status']=='INVALID' and not calls


def test_adapter_failure_propagated(fixture):
    root,sample,a,cache,calls=fixture
    a.status=SimpleNamespace(status='BLOCKED',reason='missing historical evidence')
    assert check_sample(root,sample,a,cache)['status']=='BLOCKED' and not calls


def test_source_changes_after_cache(fixture):
    root,sample,a,cache,_=fixture
    assert check_sample(root,sample,a,cache)['status']=='OK'
    Path(sample['source_audio']).write_bytes(b'new source')
    assert check_sample(root,sample,a,cache)['status']=='INVALID'


@pytest.mark.parametrize('sid,count', [('028',1),('026',1),('030',1),('103',10)])
def test_real_adapter_entry_without_audio_decode(tmp_path,sid,count):
    sample=next(s for s in json.loads((ROOT/MANIFEST).read_text())['samples'] if s['sample_id']==sid)
    a=adapt_sample(ROOT,sample,tmp_path)
    assert a.status.status=='OK',a.status.reason
    assert a.loader_result.status.status=='OK'
    assert len(a.anchors)==count
    lo,hi=window_indices(a.coordinate_context)
    assert hi-lo==a.provenance['diagnostic_samples']
    assert all(lo<=x.global_sample<hi for x in a.anchors)


@pytest.mark.skipif(shutil.which('ffmpeg') is None,reason='ffmpeg not installed')
def test_actual_ffmpeg_synthetic_wav(tmp_path):
    path=tmp_path/'mono.wav'
    raw=(np.sin(np.arange(32000)*0.1)*16000).astype('<i2')
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(RATE);f.writeframes(raw.tobytes())
    full=decode(path)
    assert len(full)==32000 and full.dtype==np.dtype('<f4')
    local=decode(path,seek=(0.5,1.0))
    assert compare_pcm(slice_pcm(full,8000,16000),local)['exact']
