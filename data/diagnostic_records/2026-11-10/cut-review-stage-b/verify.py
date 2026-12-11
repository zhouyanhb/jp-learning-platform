import json,random,hashlib,zipfile
from pathlib import Path
p=Path('data/diagnostic_records/2026-11-10/cut-review-stage-b');m=json.loads((p/'manifest.json').read_text());rows=json.loads((p/'builder-text-output.json').read_text());pool=json.loads((p/'random-pool.json').read_text());fixed=json.loads((p/'fixed-case-checks.json').read_text())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
for name,h in m['outputs'].items():assert digest(p/name)==h
assert digest(m['code']['snapshot'])==m['code']['sha256']
with zipfile.ZipFile(m['code']['snapshot']) as z:
 for x in m['loaded_modules']:
  rel=str(Path(x['path']).relative_to(Path.cwd()));assert hashlib.sha256(z.read(rel)).hexdigest()==x['sha256']==digest(x['path'])
key=lambda x:(x['recording'],x['segment'],x['sentence_index'])
excluded={tuple(k) for k in pool['excluded_sentences']}
eligible=sorted([r for r in rows if key(r) not in excluded and r['cuts']],key=key)
rng=random.Random(20261110);selected=sorted(rng.sample(eligible,min(60,len(eligible))),key=key)
for r,s in zip(selected,pool['selected']):assert key(r)==key(s) and rng.choice(sorted(r['cuts'],key=lambda c:c['offset']))['offset']==s['offset']
assert len(pool['selected'])==len(selected)==60 and len({key(s) for s in pool['selected']})==60
assert all(key(s) not in excluded for s in pool['selected'])
for r in rows:
 assert ''.join(c['text'] for c in r['cues'])==r['text']
 assert r['cues'][0]['start_char']==0 and r['cues'][-1]['end_char']==len(r['text'])
 assert all(a['end_char']==b['start_char'] for a,b in zip(r['cues'],r['cues'][1:]))
result=dict(status='passed',sentences=len(rows),cues=sum(len(r['cues']) for r in rows),internal_cuts=sum(len(r['cuts']) for r in rows),single_cue_sentences=sum(len(r['cues'])==1 for r in rows),multi_cue_sentences=sum(len(r['cues'])>1 for r in rows),eligible_random_sentences=len(eligible),fixed_M=m['fixed_M'],fixed_C=m['fixed_C'],random_cuts=60,planned_calls_only=m['planned_model_calls'],actual_model_calls=0,loaded_source_files_checked=len(m['loaded_modules']),scope='Output hashes, loaded-source ZIP bytes, text tiling and independent seeded sample recomputation; no model or audio.')
(p/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
