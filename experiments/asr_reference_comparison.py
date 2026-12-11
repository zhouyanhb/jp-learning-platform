"""Compare cached faster-whisper models on preselected audio crops, not production output."""
import argparse,hashlib,json,os,subprocess,time,unicodedata
from pathlib import Path


def digest(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()


def folded(text):
 return ''.join(c for c in unicodedata.normalize('NFKC',text) if not c.isspace() and not unicodedata.category(c).startswith('P'))


def match(text,acceptable):
 value=folded(text)
 return next((form for form in acceptable if folded(form) in value),None)


def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('manifest',type=Path);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
 if args.output.exists():parser.error('output directory already exists')
 args.output.mkdir(parents=True)
 os.environ['HF_HUB_OFFLINE']='1';os.environ['TOKENIZERS_PARALLELISM']='false'
 import numpy as np
 import ctranslate2,faster_whisper
 from faster_whisper import WhisperModel
 manifest=json.loads(args.manifest.read_text());audio=Path(manifest['audio'])
 if digest(audio)!=manifest['audio_sha256']:raise ValueError('audio hash mismatch')
 cache=Path.home()/'.cache/huggingface/hub'; models={
  'turbo_local':next((cache/'models--mobiuslabsgmbh--faster-whisper-large-v3-turbo'/'snapshots').iterdir()),
  'large_v3':next((cache/'models--Systran--faster-whisper-large-v3'/'snapshots').iterdir())}
 options=dict(language='ja',initial_prompt='これは日本語学習教材の書き起こしです。自然な日本語の句読点を使用します。',beam_size=5,best_of=5,temperature=0.0,word_timestamps=False,vad_filter=False,condition_on_previous_text=False)
 results=[];profiles={};startall=time.monotonic()
 for model_id,path in models.items():
  print('loading',model_id,flush=True);started=time.monotonic();model=WhisperModel(str(path),device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
  profiles[model_id]={'snapshot':path.name,'model_sha256':digest(path/'model.bin'),'config_sha256':digest(path/'config.json'),'load_seconds':round(time.monotonic()-started,2)}
  for case in manifest['cases']:
   print(model_id,case['id'],flush=True);started=time.monotonic();s,e=case['start_seconds'],case['end_seconds']
   item={'model':model_id,'id':case['id'],'group':case['group'],'start_seconds':s,'end_seconds':e,'baseline_cue':case['baseline_cue'],'reference_target':case['reference_target'],'reference_matched_form':None}
   try:
    proc=subprocess.run(['ffmpeg','-v','error','-ss',str(s),'-i',str(audio),'-t',str(e-s),'-ac','1','-ar','16000','-f','f32le','pipe:1'],check=True,capture_output=True,timeout=30)
    samples=np.frombuffer(proc.stdout,dtype='<f4').copy();item['crop_pcm_sha256']=hashlib.sha256(proc.stdout).hexdigest()
    segments,info=model.transcribe(samples,**options);segments=list(segments);item['transcript']=''.join(s.text for s in segments).strip();item['segments']=[{'start_seconds':round(s.start+case['start_seconds'],3),'end_seconds':round(s.end+case['start_seconds'],3),'text':s.text} for s in segments];item['reference_matched_form']=match(item['transcript'],case['acceptable_forms']);item['status']='generated'
   except Exception as error:item.update(status='failed',error_type=type(error).__name__,error=str(error)[:300])
   item['elapsed_seconds']=round(time.monotonic()-started,2);results.append(item);(args.output/'partial.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
  del model
 report={'scope':'Selected local audio crops only; literal reference-form coverage is not WER, correctness, or held-out accuracy.', 'manifest':str(args.manifest),'manifest_sha256':digest(args.manifest),'audio_sha256':manifest['audio_sha256'],'script_sha256':digest(Path(__file__)),'versions':{'faster_whisper':faster_whisper.__version__,'ctranslate2':ctranslate2.__version__},'model_profiles':profiles,'decode_options':options,'context':'Each clip is the final cue timing plus 0.35 seconds on both sides. VAD is disabled for both models because clips are short. Cropped context and disabled VAD differ from the original full run; no ground-truth prompt.','elapsed_seconds':round(time.monotonic()-startall,2),'results':results,'limitations':['Reference transcription and crop boundaries not independently listened to.','Literal matches are incomplete; alternatives may be correct and matching text can occur outside target.','Selected known errors and controls are not random or independent.','Original whole-run transcription uses different context, VAD and potential retry logic.','No production model, transcript or subtitles are changed.']}
 (args.output/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print('done',round(time.monotonic()-startall,1),flush=True)
if __name__=='__main__':main()
