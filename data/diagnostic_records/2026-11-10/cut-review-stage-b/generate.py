"""Authorized stage B text-only generation; no model, audio, network or production edits."""
import dataclasses, hashlib, importlib.metadata, json, os, random, subprocess, sys, zipfile
from pathlib import Path
ROOT=Path.cwd(); OUT=ROOT/'data/diagnostic_records/2026-11-10/cut-review-stage-b'
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def write(n,d): (OUT/n).write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
regpath=ROOT/'docs/cut-review-current-cuts-preparation-2026-11-10/registration.json'
reg=json.loads(regpath.read_text());allow=['2010-07','2013-07','2018-07','2021-12','2023-12','2024-12','2025-07','2025-12'];assert reg['allowed_recordings']==allow
manifest={'status':'validating','date':'2026-11-10','registration_sha256':sha(regpath),'stage_a_sha256':sha(ROOT/'docs/cut-review-current-cuts-stage-a-draft-2026-11-10.md'),'authorization':'user explicitly authorized stage B text output and verification; no model/audio/network/production changes','inputs':[]}
write('manifest.json',manifest)
for x in reg['inputs']:
 p=ROOT/x['prebuilder_input'];assert p.is_file() and sha(p)==x['sha256'],p
 manifest['inputs'].append({'recording':x['recording'],'path':x['prebuilder_input'],'sha256':sha(p)})
# Complete source-code trees include ignored/untracked files. Not a whole worktree/media/environment backup.
paths=sorted([p for base in ['src','experiments','tests'] for p in (ROOT/base).rglob('*') if p.is_file()]+[ROOT/'pyproject.toml',Path(__file__).resolve()],key=str)
assert len(paths)==len(set(paths))
snapshot=OUT/'runtime-code-snapshot.zip'
with zipfile.ZipFile(snapshot,'x',compression=zipfile.ZIP_DEFLATED) as z:
 for p in paths:z.write(p,str(p.relative_to(ROOT)))
manifest['code']={'snapshot':str(snapshot.relative_to(ROOT)),'sha256':sha(snapshot),'scope':'All files recursively in src, experiments, tests, including ignored/untracked files; pyproject.toml and this generator. Not whole working tree; no input/output media, .git, .venv or archived data code imported. Dependencies recorded separately, not bundled.','files':{str(p.relative_to(ROOT)):sha(p) for p in paths},'commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'worktree_status':subprocess.check_output(['git','status','--short','--untracked-files=all'],text=True)}
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
import jp_learning_platform
builder=WordSubtitleBuilder()
assert not hasattr(sys.modules[builder.__class__.__module__],'_necessary_nominal_connection_spans')
manifest.update(status='generating',python=sys.version,pythonpath=os.environ.get('PYTHONPATH'),package_path=jp_learning_platform.__file__,config=dataclasses.asdict(builder.config),display_revision=builder.display_revision,dependencies={d.metadata['Name']:d.version for d in importlib.metadata.distributions() if d.metadata.get('Name')})
write('manifest.json',manifest)
allrows=[];stats=[];cueid=0
try:
 for inp in manifest['inputs']:
  d=json.loads((ROOT/inp['path']).read_text());assert d['status']=='succeeded' and d['stage']=='word-normalization'
  counts=dict(recording=inp['recording'],sentences=0,single_cue_sentences=0,multi_cue_sentences=0,cues=0,internal_cuts=0)
  for seg in d['context']['document']['segments']:
   for si,payload in enumerate(seg.get('sentences',[])):
    s=_sentence_from_payload(payload);c=builder._display_cues(s,source_path=None)
    assert c and c[0][2]==0 and c[-1][3]==len(s.text)
    rows=[];prev=0
    for text,time,a,b in c:
     assert a==prev and b>a and s.text[a:b]==text,(inp['recording'],seg['position'],si,a,b)
     prev=b;cueid+=1;rows.append(dict(export_cue_index=cueid,text=text,start_char=a,end_char=b,start_seconds=time.start_seconds,end_seconds=time.end_seconds))
    cuts=[dict(offset=l['end_char'],left_export_cue_index=l['export_cue_index'],right_export_cue_index=r['export_cue_index'],left_end_seconds=l['end_seconds'],right_start_seconds=r['start_seconds']) for l,r in zip(rows,rows[1:])]
    allrows.append(dict(recording=inp['recording'],segment=seg['position'],sentence_index=si,text=s.text,text_sha256=hashlib.sha256(s.text.encode()).hexdigest(),cues=rows,cuts=cuts))
    counts['sentences']+=1;counts['cues']+=len(rows);counts['internal_cuts']+=len(cuts);counts['single_cue_sentences']+=len(rows)==1;counts['multi_cue_sentences']+=len(rows)>1
  stats.append(counts);print('completed',counts,flush=True)
 write('builder-text-output.json',allrows)
 def key(x):return (x['recording'],x['segment'],x['sentence_index'])
 bykey={key(x):x for x in allrows};assert len(bykey)==len(allrows)
 checks=[];excluded=set()
 for cand in reg['candidates']:
  k=key(cand);excluded.add(k);cur=bykey[k]
  equal=cur['text']==cand['text'] and [(x['text'],x['start_char'],x['end_char']) for x in cur['cues']]==[(x['text'],x['start_char'],x['end_char']) for x in cand['cues']]
  expected=cand.get('target_offset',cand['cuts'][0]['offset']);present=any(x['offset']==expected for x in cur['cuts'])
  # Configuration preparation default was 42/10; current code file digest must match too.
  configok=manifest['config']['max_chars']==42 and manifest['config']['max_duration_seconds']==10.0 and all(sha(ROOT/p)==h for p,h in reg['code']['file_sha256'].items())
  included=equal and present and configok
  checks.append(dict(id=cand['id'],recording=cand['recording'],segment=cand['segment'],sentence_index=cand['sentence_index'],offset=expected,set='M' if cand['role']=='M_candidate' else 'C',included=included,grouping_and_ranges_match=equal,configuration_and_source_match=configok,reason='Matches registered target and grouping' if included else 'Not included: source/config/grouping/range/target mismatch',evidence='Existing text-only bad-cut assessment' if cand['role']=='M_candidate' else 'Existing rejected-candidate counterexample; exact registered cut, not all sentence boundaries',text=cur['text']))
 assert any(x['included'] and x['set']=='M' for x in checks) and any(x['included'] and x['set']=='C' for x in checks)
 eligible=sorted([x for x in allrows if key(x) not in excluded and x['cuts']],key=key)
 rng=random.Random(20261110);chosen=sorted(rng.sample(eligible,min(60,len(eligible))),key=key);pool=[]
 for row in chosen:
  cut=rng.choice(sorted(row['cuts'],key=lambda x:x['offset']));pool.append(dict(recording=row['recording'],segment=row['segment'],sentence_index=row['sentence_index'],text_sha256=row['text_sha256'],**cut))
 write('fixed-case-checks.json',checks);write('random-pool.json',dict(seed=20261110,eligible_sentences=len(eligible),excluded_sentences=[list(k) for k in sorted(excluded)],selection='single rng; sample sorted sentences; re-sort selected; choice sorted cuts',selected=pool))
 manifest.update(status='stage_b_text_generation_complete_not_model_frozen',counts=stats,fixed_M=sum(x['included'] and x['set']=='M' for x in checks),fixed_C=sum(x['included'] and x['set']=='C' for x in checks),random_cuts=len(pool),planned_model_calls=3*(len(pool)+sum(x['included'] for x in checks)),loaded_modules=[])
 for name,module in sorted(sys.modules.items()):
  if name=='jp_learning_platform' or name.startswith('jp_learning_platform.'):
   p=getattr(module,'__file__',None)
   if p and Path(p).is_file():
    p=Path(p).resolve();rel=str(p.relative_to(ROOT));h=sha(p);assert manifest['code']['files'].get(rel)==h,(name,rel)
    manifest['loaded_modules'].append(dict(module=name,path=str(p),sha256=h,snapshot_matches=True))
 assert all(sha(ROOT/x['path'])==x['sha256'] for x in manifest['inputs'])
 manifest['outputs']={n:sha(OUT/n) for n in ['builder-text-output.json','fixed-case-checks.json','random-pool.json']}
 write('manifest.json',manifest);print('DONE',manifest['fixed_M'],manifest['fixed_C'],len(pool),flush=True)
except BaseException as e:
 manifest.update(status='failed',error=repr(e),partial_counts=stats);write('manifest.json',manifest);raise
