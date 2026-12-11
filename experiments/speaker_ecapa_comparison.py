"""Offline ECAPA voice-similarity diagnostic for reviewed and reference-only clips."""
import argparse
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


def decode(path,start,end):
    if not 0 <= start < end or end-start > 20:raise ValueError('invalid audio range')
    import numpy as np
    p=subprocess.run(['ffmpeg','-v','error','-ss',str(start),'-i',str(path),'-t',str(end-start),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'],check=True,capture_output=True,timeout=60)
    audio=np.frombuffer(p.stdout,dtype='<f4').copy()
    if len(audio)<1600:raise ValueError('audio too short')
    return audio


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('manifest',type=Path);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists():p.error('output already exists')
    args.output.mkdir(parents=True)
    os.environ['HF_HUB_OFFLINE']='1';os.environ.setdefault('MPLCONFIGDIR',str(Path(tempfile.gettempdir())/'speaker-alt-mpl'))
    import numpy as np
    import torch
    import speechbrain
    from speechbrain.inference.speaker import EncoderClassifier
    random.seed(0);np.random.seed(0);torch.manual_seed(0);torch.set_num_threads(min(4,max(1,os.cpu_count() or 1)))
    model_path=Path.home()/'.cache/huggingface/hub/models--speechbrain--spkrec-ecapa-voxceleb/snapshots/0f99f2d0ebe89ac095bcc5903c4dd8f72b367286'
    if not model_path.is_dir():raise RuntimeError('ECAPA snapshot is not available offline')
    model=EncoderClassifier.from_hparams(source=str(model_path),savedir=str(args.output/'local-model'),overrides={'pretrained_path':str(model_path)},run_opts={'device':'cpu'})
    model_hashes={name:digest(model_path/name) for name in ('hyperparams.yaml','embedding_model.ckpt','mean_var_norm_emb.ckpt','classifier.ckpt','label_encoder.txt')}
    manifest=json.loads(args.manifest.read_text());rows=[];source_hashes={};started=time.monotonic()
    for c in manifest['cases']:
        print('processing',c['id'],flush=True);row=dict(c)
        try:
            source=Path(c['audio'])
            if source not in source_hashes:source_hashes[source]=digest(source)
            if source_hashes[source]!=c['audio_sha256']:raise ValueError('audio_sha256_mismatch')
            embeddings=[]
            for a,b in (c['left_range'],c['right_range']):
                signal=decode(source,a,b)
                with torch.no_grad(): vector=model.encode_batch(torch.from_numpy(signal).unsqueeze(0)).reshape(-1)
                if not torch.isfinite(vector).all():raise ValueError('non-finite embedding')
                embeddings.append(vector)
            similarity=float(torch.nn.functional.cosine_similarity(embeddings[0],embeddings[1],dim=0))
            row.update(status='ok',cosine_similarity=round(similarity,6),decision='not_calibrated')
        except Exception as error:row.update(status='failed',error_type=type(error).__name__,error=str(error)[:300])
        rows.append(row)
    result={'scope':'Offline ECAPA embedding comparison only; cosine similarity is not calibrated and is not a speaker identity decision.',
            'manifest':str(args.manifest),'manifest_sha256':digest(args.manifest),'script_sha256':digest(Path(__file__)),
            'model':'speechbrain/spkrec-ecapa-voxceleb','model_snapshot':model_path.name,'model_file_sha256':model_hashes,
            'versions':{'torch':str(torch.__version__),'speechbrain':speechbrain.__version__},'seed':0,
            'elapsed_seconds':round(time.monotonic()-started,2),'cases':rows,
            'limitations':['Short clips, non-speech, recording effects and music can change embeddings.','Reference-only clips are not verified by listening.','No threshold or model performance claim can be estimated from this selected set.','Previously seen examples are not a holdout; separate verified material is required.','No production audio, subtitle or rule is modified.']}
    (args.output/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print('complete',sum(r['status']=='ok' for r in rows),'/',len(rows),flush=True)
if __name__=='__main__':main()
