"""Read saved 2025-12 stages; no audio, model calls or boundary edits."""
import csv
from collections import Counter,defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import unicodedata

ROOT=Path(__file__).resolve().parents[4]
OUT=Path(__file__).resolve().parent
ART=ROOT/'output/jlpt-n2-202512/.work/20261108_110125_019792/2025年12月N2听力'
ARCH=ROOT/'data/diagnostic_records/2026-11-09/onset-alignment-inventory'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
paths={name:ART/name for name in ['01_whisper.json','02_align.json','09a_reviewed_subtitle_timing.json','10_validate.json','11_write.json']}
artifacts={name:json.loads(p.read_text()) for name,p in paths.items()}
identity={(d['run_name'],d['source_path']) for d in artifacts.values()}
assert len(identity)==1 and all(d['status']=='succeeded' for d in artifacts.values())
registration=next(r for r in json.loads((ARCH/'summary.json').read_text())['recordings'] if r['recording']=='2025-12')
assert all(sha(Path(entry['path']))==entry['sha256'] for entry in registration['inputs'])
assert sha(paths['02_align.json'])==registration['inputs'][1]['sha256']
raw=artifacts['02_align.json']['context']['document']['segments']
doc=artifacts['11_write.json']['context']['document']
cues=doc['subtitles']
assert cues==artifacts['10_validate.json']['context']['document']['subtitles']
assert [c['index'] for c in cues]==list(range(1,len(cues)+1))
sentences=[s for seg in doc['segments'] for s in seg['sentences']]
def word_key(w):
    tr=w['time_range']
    return w['text'],tr['start_seconds'],tr['end_seconds'],w.get('confidence')
word_locations=defaultdict(list)
for si,s in enumerate(sentences):
    for wi,w in enumerate(s.get('words',[])):
        word_locations[word_key(w)].append((si,wi))

def source_offset(sentence,word_index):
    text=sentence['text'];cursor=0
    for wi,w in enumerate(sentence.get('words',[])):
        token=w['text'];start=text.find(token,cursor)
        if start<0 or any(unicodedata.category(ch)[0] in 'LN' for ch in text[cursor:start]):return None
        if wi==word_index:return start
        cursor=start+len(token)
    return None

def quantiles(xs):
    xs=sorted(xs)
    if not xs:return None
    def at(p):
        x=(len(xs)-1)*p;i=int(x)
        return round(xs[i]+(xs[min(i+1,len(xs)-1)]-xs[i])*(x-i),3)
    return {str(p):at(p) for p in [0,.25,.5,.75,.95,1]}

timing_data=artifacts['09a_reviewed_subtitle_timing.json']['data']
applied_reviews=[d for d in timing_data.get('decisions',[]) if d.get('status')=='applied']
# Fail closed rather than guess the schema of manual timing records.
assert not applied_reviews,'This bounded baseline expects no applied manual timing; handle them separately first'
candidates=[r for r in json.loads((ARCH/'2025-12-rows.json').read_text())
            if r.get('status')=='assessable' and r['confidence_below_point1']]
assert len(candidates)==49
rows=[]
for candidate in candidates:
    row={'input_position':candidate['input_position'],'input_text':candidate['input_text'],
         'model_first_unit':candidate['first_unit'],'status':'not_evaluated'}
    hits=word_locations[word_key(candidate['first_unit'])]
    if len(hits)!=1:
        row.update(status='word_location_not_unique_or_missing',matches=len(hits));rows.append(row);continue
    si,wi=hits[0];sentence=sentences[si];offset=source_offset(sentence,wi)
    row.update(final_sentence_index=si,final_sentence_text=sentence['text'],source_word_offset=offset)
    if offset is None:
        row['status']='source_character_mapping_unavailable';rows.append(row);continue
    covering=[(i,c) for i,c in enumerate(cues) if c.get('source_sentence_index')==si
              and c.get('start_char') is not None and c['start_char']<=offset<c['end_char']]
    if len(covering)!=1:
        row.update(status='cue_coverage_not_unique_or_missing',matches=len(covering));rows.append(row);continue
    index,cue=covering[0];row.update(cue_index=cue['index'],cue_text=cue['text'],cue_time=cue['time_range'])
    prefix=sentence['text'][cue['start_char']:offset]
    if any(unicodedata.category(ch)[0] in 'LN' for ch in prefix):
        row['status']='candidate_inside_cue_not_playback_onset';rows.append(row);continue
    if index==0:
        row['status']='first_cue_no_previous_cue';rows.append(row);continue
    prev=cues[index-1];start=cue['time_range']['start_seconds'];end=prev['time_range']['end_seconds']
    # Same millisecond quantization as SRT formatting; retain raw JSON delta too.
    gap_ms=round(start*1000)-round(end*1000)
    row.update(status='playback_onset_gap_measured',previous_cue_index=prev['index'],
               previous_cue_text=prev['text'],previous_cue_time=prev['time_range'],
               raw_gap_seconds=float(Decimal(str(start))-Decimal(str(end))),srt_gap_ms=gap_ms,
               gap_kind='positive' if gap_ms>0 else 'zero' if gap_ms==0 else 'overlap',
               manually_reviewed_in_this_saved_run=False)
    rows.append(row)
measured=[r for r in rows if r['status']=='playback_onset_gap_measured']
summary={'scope':'Only 49 low-confidence first-unit candidates of saved Dec-2025 run. '
                 'Saved validated/written 417-cue baseline, NOT latest manually repaired delivery. '
                 'No audio, model, new listening, suggested starts or timing changes.',
         'registration':'Existing first-unit duration/confidence inventory; count reproduction is not onset truth',
         'inputs':{n:{'path':str(p),'sha256':sha(p),'stage':artifacts[n]['stage']} for n,p in paths.items()},
         'candidate_rows_sha256':sha(ARCH/'2025-12-rows.json'),
         'driver_sha256':sha(Path(__file__)),
         'mapping':'Exact raw word text/start/end/confidence unique across final sentence words; '
                   'sequential source-word mapping allows intervening whitespace/punctuation only; '
                   'candidate must be first lexical character of exactly one cue. Other cases excluded explicitly.',
         'status_counts':dict(Counter(r['status'] for r in rows)),
         'gap_counts':dict(Counter(r['gap_kind'] for r in measured)),
         'gap_ms_quantiles_all_measured':quantiles([r['srt_gap_ms'] for r in measured]),
         'positive_gap_ms_quantiles':quantiles([r['srt_gap_ms'] for r in measured if r['srt_gap_ms']>0]),
         'manual_timing_applied_in_saved_run':len(applied_reviews),
         'saved_reviewed_stage_audio_sha256':timing_data.get('audio_sha256'),
         'limitations':'Gap is between recorded subtitle times, not verified silence or safe advance. '
                       'Previous cue end may itself be early/late. JSON raw gaps and SRT-rounded gaps may differ. '
                       'This cannot prove non-intrusion, H1/H2, missing phonemes or repair effectiveness.'}
(OUT/'B-gap-rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
(OUT/'B-gap-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
with (OUT/'B-gaps.csv').open('w',encoding='utf-8-sig',newline='') as f:
    fields=['input_position','status','cue_index','cue_text','previous_cue_index','previous_cue_text','raw_gap_seconds','srt_gap_ms','gap_kind']
    w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows({k:r.get(k,'') for k in fields} for r in rows)
print(json.dumps({k:summary[k] for k in ['status_counts','gap_counts','gap_ms_quantiles_all_measured','positive_gap_ms_quantiles']},ensure_ascii=False,indent=2))
