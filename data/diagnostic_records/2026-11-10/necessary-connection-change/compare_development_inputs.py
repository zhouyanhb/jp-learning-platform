import json,importlib.util,sys,hashlib
from pathlib import Path
from jp_learning_platform.infrastructure import word_subtitle_builder as current
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
O=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('builder_before_nominal_guard',O/'builder-before.py');before=importlib.util.module_from_spec(spec);sys.modules[spec.name]=before;spec.loader.exec_module(before)
class CachedMorph:
 def __init__(self):self.impl=SudachiMorphologicalAnalyzer();self.cache={}
 def analyze(self,text):
  if text not in self.cache:self.cache[text]=self.impl.analyze(text)
  return self.cache[text]
class CachedSyntax:
 def __init__(self):self.impl=GinzaDisplaySyntaxAnalyzer();self.cache={}
 def analyze_dependencies(self,text):
  if text not in self.cache:self.cache[text]=self.impl.analyze_dependencies(text)
  return self.cache[text]
m=CachedMorph();g=CachedSyntax();old=before.WordSubtitleBuilder(analyzer=m,syntax_analyzer=g);new=current.WordSubtitleBuilder(analyzer=m,syntax_analyzer=g)
manifest=json.loads(Path('output/display-short-piece-ablation-2026-11-08/manifest.json').read_text());report={'scope':'Only eight registered development inputs; current code with/without nominal-predicate guard; source_path None disables response audio correction. Text grouping diagnosis, not historical reconstruction or effectiveness; no new holdout/listening.','before_sha256':hashlib.sha256((O/'builder-before.py').read_bytes()).hexdigest(),'after_sha256':hashlib.sha256(Path(current.__file__).read_bytes()).hexdigest(),'recordings':[]}
for item in manifest['inputs']:
 d=json.loads(Path(item['path']).read_text());total=guarded=0;changes=[]
 for seg in d['context']['document']['segments']:
  for index,payload in enumerate(seg['sentences']):
   total+=1;s=_sentence_from_payload(payload);spans=current._necessary_nominal_connection_spans(s.text,m.analyze(s.text),g.analyze_dependencies(s.text))
   if not spans:continue
   guarded+=1
   a=old._display_cues(s);b=new._display_cues(s)
   if a!=b:
    def serialize(cues):return [{'text':t,'start_char':lo,'end_char':hi,'start':tr.start_seconds,'end':tr.end_seconds} for t,tr,lo,hi in cues]
    changes.append({'segment':seg['position'],'sentence_index':index,'text':s.text,'protected_spans':spans,'before':serialize(a),'after':serialize(b)})
 report['recordings'].append({'recording':item['recording'],'input':item['path'],'input_sha256':hashlib.sha256(Path(item['path']).read_bytes()).hexdigest(),'sentences':total,'recognized_structure':guarded,'changed':len(changes),'changes':changes})
 print(item['recording'],'sentences',total,'recognized',guarded,'changed',len(changes),flush=True)
 (O/'development-comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
