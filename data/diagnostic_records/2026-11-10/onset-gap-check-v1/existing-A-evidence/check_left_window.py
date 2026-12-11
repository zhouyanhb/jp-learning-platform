"""One onset window hypothesis. Diagnostic only; never changes production."""
from pathlib import Path
from hashlib import sha256
import json,os
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
import torch
import whisperx
import whisperx.alignment as wx
OUT=Path('output/2025-12-ano-start-investigation')
report=json.loads((OUT/'report.json').read_text());audio_path=Path(report['audio']['path'])
assert sha256(audio_path.read_bytes()).hexdigest()==report['audio']['sha256']
raw=report['trace'][0];text=raw['text'];right=raw['segment_time']['end_seconds']
# Both expanded starts are in the quiet interval visible before the separate
# 135.15..135.45 activity. This is not a claim about phoneme identity.
windows=[('original',135.74),('include_activity',135.0),('left_context_control',134.8)]
manifest={'scope':'one cue only: original, one activity-including left window and one left-context control; not automatic repair',
          'audio':report['audio'],'text':text,'right':right,'windows':windows,
          'basis':'descriptive waveform: previous activity subsides by134.7, separate island around135.15..135.45; no identity inferred from energy',
          'script_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),'status':'running'}
(OUT/'left-window-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
try:
 torch.set_num_threads(2);model,metadata=wx.load_align_model(language_code='ja',device='cpu');audio=whisperx.load_audio(str(audio_path));results=[]
 for name,left in windows:
  result=wx.align([{'start':left,'end':right,'text':text}],model,metadata,audio,'cpu',return_char_alignments=True,print_progress=False)
  rows=result['segments'];chars=[c for s in rows for c in s.get('chars',[])];words=[w for s in rows for w in s.get('words',[])]
  results.append({'variant':name,'input_start_seconds':left,'result':result,'leading_characters':chars[:4],'leading_words':words[:3]})
  print(name,chars[:4],flush=True)
 old=report['trace'][2]['leading_words'][:2];baseline=results[0]['leading_characters'][:2]
 reproduced=all(c['char']==w['text'] and abs(c['start']-w['time_range']['start_seconds'])<.0011 and abs(c['end']-w['time_range']['end_seconds'])<.0011 for c,w in zip(baseline,old))
 assert reproduced,'baseline failed reproduction'
 manifest.update(status='succeeded',baseline_matches_saved=True,alignment_module_path=str(Path(wx.__file__).resolve()),alignment_module_sha256=sha256(Path(wx.__file__).read_bytes()).hexdigest())
 (OUT/'left-window-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
except BaseException as e:
 manifest.update(status='failed',error=repr(e));raise
finally:
 (OUT/'left-window-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
