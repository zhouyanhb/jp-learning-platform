import json,hashlib,unicodedata,math,subprocess
from pathlib import Path
from collections import Counter,defaultdict
from decimal import Decimal
O=Path(__file__).resolve().parent;R=Path.cwd()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def quant(v):
 v=sorted(v)
 if not v:return None
 def at(p):
  j=(len(v)-1)*p;i=int(j);return round(v[i]+(v[min(i+1,len(v)-1)]-v[i])*(j-i),6)
 return {str(p):at(p) for p in [0,.05,.25,.5,.75,.95,1]}
def finite(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
registered=json.loads((R/'output/display-short-piece-ablation-2026-11-08/manifest.json').read_text())
report={'scope':'01/02 descriptive onset counts only; no audio, no H1/H2 decision; thresholds are descriptive','matching':'If equal counts and identical ordered text, pair by order. If equal counts with exactly one text mismatch, same-position mismatch is text_changed. Otherwise only exact text unique on both sides, retaining monotonic anchors; no fuzzy matching. Unresolved pairs are excluded.','valid_unit':'first nonempty unit containing a Unicode letter or number; leading whitespace/punctuation/symbol-only units skipped; all such skips are counted','strict_thresholds':'Decimal(str(end))-Decimal(str(start)) <0.050 and confidence <0.1; missing data excluded from all three flags','script_sha256':sha(Path(__file__)),'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'recordings':[]}
for item in registered['inputs']:
 folder=Path(item['path']).parent; paths=[folder/'01_whisper.json',folder/'02_align.json'];arts=[json.loads(p.read_text()) for p in paths]
 assert all(d['status']=='succeeded' for d in arts)
 assert arts[0]['run_name']==arts[1]['run_name'] and arts[0]['source_path']==arts[1]['source_path']
 a,b=[d['context']['document']['segments'] for d in arts];diff=sum(x['text']!=y['text'] for x,y in zip(a,b));sameorder=len(a)==len(b) and diff<=1
 ca=Counter(s['text'] for s in a);cb=Counter(s['text'] for s in b);ib={s['text']:j for j,s in enumerate(b) if cb[s['text']]==1}
 matches={i:i for i in range(len(a))} if sameorder else {i:ib[s['text']] for i,s in enumerate(a) if ca[s['text']]==1 and s['text'] in ib}
 # Crossing exact-text anchors are not treated as a proven correspondence.
 bad={i for i,j in matches.items() if any((i-k)*(j-l)<0 for k,l in matches.items())};matches={i:j for i,j in matches.items() if i not in bad}
 rows=[];counts=Counter();delta=[]
 for i,s in enumerate(a):
  row={'input_position':s['position'],'input_text':s['text'],'input_time_range':s.get('time_range')}
  if i not in matches:row['status']='unmatched';counts['unmatched']+=1;rows.append(row);continue
  t=b[matches[i]];row['aligned_position']=t['position'];row['aligned_text']=t['text'];counts['matched_pairs']+=1
  if s['text']!=t['text']:row['status']='text_changed';counts['text_changed']+=1;rows.append(row);continue
  words=[w for sent in t['sentences'] for w in sent.get('words',[])];skipempty=skippunct=0;w=None
  for z in words:
   txt=z.get('text','').strip()
   if not txt:skipempty+=1;continue
   if not any(unicodedata.category(ch)[0] in 'LN' for ch in txt):skippunct+=1;continue
   w=z;break
  counts['skipped_empty_units']+=skipempty;counts['skipped_punctuation_or_symbol_units']+=skippunct
  row.update(skipped_empty_units=skipempty,skipped_punctuation_or_symbol_units=skippunct)
  if w is None:row['status']='empty_alignment';counts['empty_alignment']+=1;rows.append(row);continue
  row['first_unit']=w;length=len(w['text'].strip());row['unit_kind']='single_character' if length==1 else 'multi_character_unit'
  counts[row['unit_kind']]+=1
  tr=w.get('time_range') or {};start=tr.get('start_seconds');end=tr.get('end_seconds');conf=w.get('confidence');s1=(s.get('time_range') or {}).get('start_seconds')
  missingtime=not(finite(start) and finite(end) and end>=start);missingconf=not finite(conf)
  if missingtime:counts['missing_or_invalid_time']+=1
  if missingconf:counts['missing_confidence']+=1
  if missingtime or missingconf:row['status']='missing_data';row.update(missing_time=missingtime,missing_confidence=missingconf);rows.append(row);continue
  duration=Decimal(str(end))-Decimal(str(start));row.update(status='assessable',duration_seconds=float(duration),shorter_than_50ms=duration<Decimal('.050'),confidence_below_point1=conf<.1);counts['assessable']+=1
  counts['duration_lt_50ms']+=row['shorter_than_50ms'];counts['confidence_lt_point1']+=row['confidence_below_point1'];counts['both']+=row['shorter_than_50ms'] and row['confidence_below_point1']
  if finite(s1):row['onset_delta_seconds']=float(Decimal(str(start))-Decimal(str(s1)));delta.append(row['onset_delta_seconds'])
  else:counts['missing_input_start']+=1
  rows.append(row)
 rec={'recording':item['recording'],'coverage':'first15m derived audio' if item['recording']=='2010-07' else 'whole saved artifact, not proof of complete ASR coverage','inputs':[{'path':str(p),'sha256':sha(p),'stage':d['stage'],'run_name':d['run_name']} for p,d in zip(paths,arts)],'input_segments':len(a),'aligned_segments':len(b),'matching_mode':'ordered_equal_text_with_at_most_one_reported_change' if sameorder else 'globally_unique_exact_text_monotonic','aligned_segments_without_match':len(b)-len(set(matches.values())),'counts':dict(counts),'delta_n':len(delta),'onset_delta_seconds_quantiles':quant(delta),'rows_file':item['recording']+'-rows.json'}
 (O/rec['rows_file']).write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n');report['recordings'].append(rec)
 print(item['recording'],len(a),dict(counts),'delta',quant(delta))
(O/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
