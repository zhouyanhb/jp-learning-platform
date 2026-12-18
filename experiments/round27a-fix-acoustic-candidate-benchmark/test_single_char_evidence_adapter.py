"""Real historical fixtures and public-entry negative controls.

The unfinished Qwen4 fixtures referenced nonexistent JSON files. Replace them
with actual manifest-selected TXT/CSV/script artifacts; do not change any frozen
test. Every mutation is confined to a temporary copy of the historical tree.
"""
import csv
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from single_char_evidence_adapter import SingleCharEvidenceAdapter
from ctc_evidence_loader import CTCEvidenceLoader

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path('experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json')


def arguments(root, sample_id):
    sample = next(s for s in json.loads((root/MANIFEST).read_text())['samples'] if s['sample_id']==sample_id)
    txt = next(Path(p) for p in sample['evidence_paths'] if p.endswith('/results.txt'))
    gen = next(p for p in (root/txt.parent).glob('*.py') if not p.name.startswith('._'))
    kw = dict(sample_id=sample_id,target_text=sample['target_text'],source_audio=sample['source_audio'],ctc_target_text=sample.get('ctc_target_text'),txt_path=txt,generator_path=gen)
    for p in sample['evidence_paths']:
        if 'round22-multi-region-diagnosis' in Path(p).parts and p.endswith('/results.json'):
            kw.update(secondary_json_path=p,secondary_generator_path=Path(p).parent/'run_round22.py')
    return kw


@pytest.mark.parametrize('sid,token,frame,pcm,nframes,sample',[
    ('028','二',8,15040,46,27850616),
    ('026','二',40,23360,72,28297938),
    ('030','一',34,23680,73,30547669),
])
def test_real_evidence(sid,token,frame,pcm,nframes,sample,tmp_path):
    kw = arguments(ROOT,sid)
    result = SingleCharEvidenceAdapter(ROOT,tmp_path).adapt_evidence(**kw)
    assert result.status.status == 'OK',result.status.reason
    assert result.loader_result.status.status == 'OK'
    assert result.anchors is result.loader_result.anchors
    assert len(result.anchors)==1
    a = result.anchors[0]
    assert (a.token,a.frame_index,a.global_sample,a.sample_rate)==(token,frame,sample,16000)
    assert result.provenance['diagnostic_samples']==pcm
    assert result.provenance['ctc_frames']==nframes
    assert a.local_time_seconds == pytest.approx(frame*pcm/nframes/16000,abs=1e-9)
    assert result.frame_duration == pytest.approx(pcm/nframes/16000)
    assert result.provenance['historical_audio_digest_verified'] is False
    assert result.provenance['token_id'] is None
    assert result.provenance['historical_txt_time_precision_seconds']==.001
    for path,digest in result.provenance['evidence_sha256'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest
        assert path in a.evidence_sources
    assert result.standardized_evidence_path.is_file()
    checked = CTCEvidenceLoader(str(ROOT)).load_evidence_for_sample(dict(sample_id='independent',target_text=kw['target_text'],ctc_target_text=token,source_audio=kw['source_audio'],evidence_paths=[str(result.standardized_evidence_path)]))
    assert checked.status.status=='OK'
    assert checked.anchors[0].global_sample==sample


@pytest.fixture
def case(tmp_path):
    for name in ('round19-single-span-probe','round19b-acoustic-region-v2','round20-acoustic-span-generalization','round21-acoustic-span-generalization','round22-multi-region-diagnosis','round25-local-realignment-benchmark'):
        src=ROOT/'experiments'/name
        shutil.copytree(src,tmp_path/'experiments'/name,ignore=shutil.ignore_patterns('._*','*.wav','*.mp3','__pycache__'))
    return tmp_path,SingleCharEvidenceAdapter(tmp_path,tmp_path/'normalized')


def run(case,sid='026',**overrides):
    root,adapter=case
    return adapter.adapt_evidence(**(arguments(root,sid)|overrides))


def files(case,sid='026'):
    root,_=case
    kw=arguments(root,sid)
    txt=root/kw['txt_path']; gen=kw['generator_path']
    return txt,gen,txt.parent/'ctc_probs.csv'


def mutate(path,old,new):
    s=path.read_text(); assert old in s
    path.write_text(s.replace(old,new,1),encoding='utf-8')


def rejected(result,status,reason):
    assert result.status.status==status,result.status.reason
    assert reason in result.status.reason
    assert result.anchors==[]


@pytest.mark.parametrize('overrides,status,reason',[
    ({'source_audio':None},'BLOCKED','Missing source_audio'),
    ({'target_text':''},'BLOCKED','Missing target_text'),
    ({'txt_path':None},'BLOCKED','Missing results.txt'),
    ({'generator_path':None},'BLOCKED','Missing results.txt'),
    ({'source_audio':'other/2016年07月N2听力.mp3'},'INVALID','recording conflicts'),
    ({'target_text':'3'},'INVALID','original target mismatch'),
    ({'ctc_target_text':'三'},'INVALID','mapping conflict'),
    ({'expected_sample_rate':8000},'INVALID','16000Hz'),
    ({'expected_sample_rate':16000.0},'INVALID','expected_sample_rate'),
])
def test_input_contract(case,overrides,status,reason):
    rejected(run(case,**overrides),status,reason)


def test_missing_probe_mapping(case):
    rejected(run(case,'028',ctc_target_text=None),'BLOCKED','explicit manifest CTC mapping')


def test_no_generator_selection_evidence(case):
    _,g,_=files(case)
    mutate(g,'er_anchor = char_data.get("二")','er_anchor = char_data.get("に")')
    rejected(run(case),'BLOCKED','selection evidence')


def test_missing_generator(case):
    _,g,_=files(case);g.unlink()
    # Direct path because manifest helper normally discovers the script.
    root,adapter=case
    rejected(adapter.adapt_evidence('changed','2','input/source/2016年07月N2听力.mp3',txt_path=g.parent/'results.txt',generator_path=g),'BLOCKED','Cannot read')


def test_invalid_generator_syntax(case):
    _,g,_=files(case);g.write_text('invalid {{{')
    rejected(run(case),'INVALID','')


def test_sampling_rate_conflict(case):
    _,g,_=files(case);mutate(g,'"-ar", "16000"','"-ar", "8000"')
    rejected(run(case),'INVALID','decoder -ar conflicts')


def test_wrong_source_label(case):
    t,_,_=files(case);mutate(t,'Source: 2016年07月N2听力.mp3','Source: other.mp3')
    rejected(run(case),'INVALID','source label conflict')


def test_missing_window(case):
    t,_,_=files(case);mutate(t,'Diagnostic Window (±500ms):','No diagnostic window here:')
    rejected(run(case),'BLOCKED','diagnostic window')


def test_no_frame_formula(case):
    _,g,_=files(case);mutate(g,'frame_duration = len(diagnostic_audio) / num_frames / 16000','frame_duration = 0.02')
    rejected(run(case),'BLOCKED','frame formula')


def test_missing_csv(case):
    _,_,c=files(case);c.unlink()
    rejected(run(case),'BLOCKED','Cannot read')


def change_csv(path,fn):
    with path.open() as f: rows=list(csv.DictReader(f))
    fn(rows)
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['char','frame','time','probability']);w.writeheader();w.writerows(rows)


@pytest.mark.parametrize('value',['nan','inf','1769.270','1768.622'])
def test_csv_time_conflict(case,value):
    _,_,c=files(case)
    change_csv(c,lambda rows: next(r for r in rows if r['char']=='二' and r['frame']=='40').update(time=value))
    rejected(run(case),'INVALID','time')


def test_noncontiguous_frames(case):
    _,_,c=files(case);change_csv(c,lambda rows:rows.pop(2))
    rejected(run(case),'INVALID','noncontiguous')


def test_truncated_all_series(case):
    _,_,c=files(case);change_csv(c,lambda rows:rows.__setitem__(slice(None),[r for r in rows if r['frame']!='71']))
    rejected(run(case),'INVALID','formula')


def test_invalid_probability(case):
    _,_,c=files(case);change_csv(c,lambda rows:rows[0].update(probability='1.5'))
    rejected(run(case),'INVALID','probability')


def test_selected_frame_conflict(case):
    t,_,_=files(case);mutate(t,'  Frame: 40\n  Time:','  Frame: 41\n  Time:')
    rejected(run(case),'INVALID','Selected frame')


def test_selected_rounded_time_conflict(case):
    t,_,_=files(case);mutate(t,'  Time: 1768.621s','  Time: 1768.630s')
    rejected(run(case),'INVALID','selected time')


def test_selected_probability_conflict(case):
    t,_,_=files(case);mutate(t,'  Probability: 0.999775','  Probability: 0.123456')
    rejected(run(case),'INVALID','selected probability')


def test_secondary_conflict(case):
    root,_=case;p=root/arguments(root,'030')['secondary_json_path'];d=json.loads(p.read_text());d['ctc_anchor']['frame']=35;p.write_text(json.dumps(d))
    rejected(run(case,'030'),'INVALID','Secondary anchor conflict')


def test_secondary_window_conflict(case):
    root,_=case;p=root/arguments(root,'030')['secondary_json_path'];d=json.loads(p.read_text());d['diagnostic_window']['end']+=1;p.write_text(json.dumps(d))
    rejected(run(case,'030'),'INVALID','Secondary JSON window conflict')


def test_secondary_missing_generator(case):
    rejected(run(case,'030',secondary_generator_path=None),'BLOCKED','Incomplete secondary evidence')


def test_sample_id_independence(case):
    a=run(case);b=run(case,sample_id='true_rep_arbitrary')
    assert a.status.status==b.status.status=='OK'
    assert a.anchors[0].global_sample==b.anchors[0].global_sample


def test_generic_recording_path(case):
    t,g,_=files(case);mutate(t,'2016年07月N2听力.mp3','another.mp3');mutate(g,'2016年07月N2听力.mp3','another.mp3')
    r=run(case,source_audio='input/source/another.mp3')
    assert r.status.status=='OK',r.status.reason


@pytest.mark.parametrize('fault,status',[('missing','BLOCKED'),('wrong_source','INVALID')])
def test_real_loader_rejection_is_propagated(case,monkeypatch,fault,status):
    # Intercept only the boundary input. Actual frozen Loader still executes.
    _,adapter=case;original=adapter.loader.load_evidence_for_sample
    def load(sample):
        payload=dict(sample)
        if fault=='missing':payload['evidence_paths']=[]
        else:payload['source_audio']='wrong.mp3'
        return original(payload)
    monkeypatch.setattr(adapter.loader,'load_evidence_for_sample',load)
    r=run(case)
    assert r.loader_result.status.status==r.status.status==status
    assert r.anchors==[]
