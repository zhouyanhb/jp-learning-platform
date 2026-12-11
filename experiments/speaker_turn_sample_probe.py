"""Offline speaker shadow probe for curated boundary samples; never changes subtitles."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import time


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def overlaps(start,end,turns):
    counts={}
    for turn in turns:
        duration=max(0.,min(end,turn['end_seconds'])-max(start,turn['start_seconds']))
        if duration:counts[turn['speaker']]=counts.get(turn['speaker'],0.)+duration
    return {key:round(value,3) for key,value in counts.items()}


def dominant(evidence):
    # A descriptive, deliberately conservative filter, not a calibrated probability.
    ranked=sorted(evidence.items(),key=lambda v:v[1],reverse=True)
    if not ranked or sum(v for _,v in ranked)<.35 or ranked[0][1]/sum(v for _,v in ranked)<.8:
        return None
    return ranked[0][0]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('samples',type=Path);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists():p.error('output already exists')
    args.output.mkdir(parents=True)
    os.environ['HF_HUB_OFFLINE']='1';os.environ.setdefault('MPLCONFIGDIR',str(Path(tempfile.gettempdir())/'speaker-probe-matplotlib'))
    import numpy as np
    import soundfile as sf
    import torch
    import pyannote.audio
    from pyannote.audio import Pipeline
    from pyannote.audio.core.task import Problem,Resolution,Specifications
    from torch.torch_version import TorchVersion
    from huggingface_hub import hf_hub_download
    random.seed(0);np.random.seed(0);torch.manual_seed(0);torch.set_num_threads(min(4,max(1,os.cpu_count() or 1)))
    with torch.serialization.safe_globals([TorchVersion,Specifications,Problem,Resolution]):
        pipeline=Pipeline.from_pretrained('pyannote/speaker-diarization-3.1')
    if pipeline is None:raise RuntimeError('Offline diarization model unavailable')
    model_files={}
    for repo,name in [('pyannote/speaker-diarization-3.1','config.yaml'),('pyannote/segmentation-3.0','pytorch_model.bin'),('pyannote/wespeaker-voxceleb-resnet34-LM','pytorch_model.bin')]:
        try:model_files[repo+'/'+name]=digest(hf_hub_download(repo,name,local_files_only=True))
        except Exception:model_files[repo+'/'+name]=None
    data=json.loads(args.samples.read_text());rows=[];checked_hashes={};started=time.monotonic()
    for case in data['cases']:
        print('analyzing',case['id'],flush=True)
        row={key:case.get(key) for key in ('id','recording','relation','relation_evidence','audio_relation_confirmed','left','right','boundary_approx_seconds','audio','audio_sha256')}
        try:
            path=Path(case['audio'])
            if path not in checked_hashes:checked_hashes[path]=digest(path)
            if checked_hashes[path]!=case['audio_sha256']:raise ValueError('audio_sha256_mismatch')
            boundary=float(case['boundary_approx_seconds']);begin=max(0.,boundary-8.);end=boundary+8.
            with tempfile.TemporaryDirectory(prefix='speaker-sample-') as folder:
                wav=Path(folder)/'clip.wav'
                subprocess.run(['ffmpeg','-v','error','-ss',str(begin),'-i',str(path),'-t',str(end-begin),'-vn','-ac','1','-ar','16000',str(wav)],check=True,capture_output=True,timeout=60)
                audio,rate=sf.read(wav,dtype='float32')
                if audio.ndim!=1 or not len(audio):raise ValueError('empty_audio')
                annotation=pipeline({'waveform':torch.from_numpy(audio).unsqueeze(0),'sample_rate':rate})
            annotation=getattr(annotation,'speaker_diarization',annotation)
            turns=[{'start_seconds':round(t.start+begin,3),'end_seconds':round(t.end+begin,3),'speaker':str(label)} for t,_,label in annotation.itertracks(yield_label=True)]
            left=overlaps(boundary-1.5,boundary-.15,turns);right=overlaps(boundary+.15,boundary+1.5,turns)
            la,ra=dominant(left),dominant(right)
            observation=('same_speaker' if la==ra else 'different_speakers') if la and ra else 'uncertain'
            row.update(status='ok',context_start=begin,context_end=end,left_window=[round(boundary-1.5,3),round(boundary-.15,3)],right_window=[round(boundary+.15,3),round(boundary+1.5,3)],left_overlap=left,right_overlap=right,observation=observation,agrees_with_reference=(None if observation=='uncertain' else observation==case['relation']),turns=turns)
        except Exception as error:
            row.update(status='failed',observation='uncertain',error_type=type(error).__name__,error=str(error)[:300],agrees_with_reference=None)
        rows.append(row)
        (args.output/'partial.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
    counts=Counter();
    for r in rows:
        counts['total']+=1;counts['expected_'+r['relation']]+=1;counts['observed_'+r['observation']]+=1
        counts['failed']+=int(r['status']!='ok')
        if r['agrees_with_reference'] is True:counts['agreed']+=1
        if r['agrees_with_reference'] is False:counts['disagreed']+=1
    result={'scope':'Read-only offline shadow observations on selected, previously seen cases; not an accuracy or recall estimate.','samples':str(args.samples),'samples_sha256':digest(args.samples),'script_sha256':digest(Path(__file__)),'model':'pyannote/speaker-diarization-3.1','model_files_sha256':model_files,'versions':{'torch':str(torch.__version__),'pyannote':pyannote.audio.__version__},'context_seconds_each_side':8,'comparison_windows_relative_to_model_boundary':[[-1.5,-.15],[.15,1.5]],'diagnostic_min_model_speech_seconds':.35,'diagnostic_min_dominant_fraction':.8,'elapsed_seconds':round(time.monotonic()-started,2),'counts':dict(counts),'cases':rows,'limitations':['Speaker labels are local to each crop; no speaker identity across crops.','Reference relation and model-derived timestamp are separate evidence; exact onset is not verified.','Windows can include silence or other turns; unknown is not correct or incorrect.','Previously seen, selected and imbalanced cases; no held-out accuracy claim.','No automatic production decisions or subtitle changes.']}
    (args.output/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print('complete',dict(counts),flush=True)
if __name__=='__main__':main()
