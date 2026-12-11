import hashlib,json,os,subprocess,sys,zipfile
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path.cwd(); OUT=ROOT/'output/near-sound-gap-inventory-2026-11-09'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
refs={'2018-07':'2018 年7 月日语能力考试 N2 听力文本.md','2021-12':'2021年12月N2听力.md','2023-12':'2023年12月N2听力原文.md','2024-12':'2024年12月日语N2听力.md','2025-07':'2025年07月N2听力.md','2025-12':'2025年12月日语N2听力.md'}
previous=json.loads((ROOT/'output/display-short-piece-ablation-2026-11-08/manifest.json').read_text())
manifest={'status':'registered','started_at':datetime.now(timezone.utc).isoformat(),'scope':'six development recordings; mechanical descriptive inventory only; no listening, no candidate lookup, no production change, no final JSON, no human confirmation layer','selection':'Reuse explicitly registered development run directories from display-short-piece ablation manifest; 02 input and 04 from same directory, not newest-output selection','threshold':0.6,'trace_targets':True,'include_near_reading_rows':True,'lookup_candidates':False,'excluded':{'2010-07':'local fixtures only','2013-07':'full reference not found','2010-12':'frozen/exposed; outside this task'},'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'git_status':subprocess.check_output(['git','status','--short'],text=True),'inputs':[],'runs':[]}
for item in previous['inputs']:
 rec=item['recording']
 if rec not in refs:continue
 folder=Path(item['path']).parent
 paths={'input':folder/'02_align.json','homophone':folder/'04_homophone_resolution.json','reference':ROOT/'input/source-text1'/refs[rec]}
 metadata={}
 for k,p in paths.items():
  metadata[k]={'path':str(p),'sha256':sha(p)}
  if k!='reference':
   d=json.loads(p.read_text());metadata[k].update(stage=d['stage'],status=d['status'],run_name=d.get('run_name'),source_path=d.get('source_path'))
 manifest['inputs'].append({'recording':rec,**metadata})
with zipfile.ZipFile(OUT/'code-snapshot.zip','w',zipfile.ZIP_DEFLATED) as z:
 for base in ['src','experiments']:
  for p in sorted((ROOT/base).rglob('*.py')):z.write(p,p.relative_to(ROOT))
 z.write(Path(__file__),'run_inventory.py')
manifest['code_snapshot']={'path':'code-snapshot.zip','sha256':sha(OUT/'code-snapshot.zip'),'scope':'all current src and experiments Python sources, including untracked/ignored .py files, plus this driver; not complete environment or model snapshot'}
manifest['source_hashes']={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'src').rglob('*.py'))}
def save(): (OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
save()
for item in manifest['inputs']:
 rec=item['recording']; dest=OUT/rec;dest.mkdir(exist_ok=True)
 args=[sys.executable,'-m','jp_learning_platform.homophone_reference_diff',item['input']['path'],item['homophone']['path'],item['reference']['path'],'--output-csv',str(dest/'differences.csv'),'--output-summary',str(dest/'summary.json'),'--trace-targets','--include-near-reading-rows']
 print('Running',rec,flush=True)
 with (dest/'run.log').open('w') as log: result=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'})
 manifest['runs'].append({'recording':rec,'args':args,'exit_code':result.returncode});save()
 print('Finished',rec,result.returncode,flush=True)
manifest['status']='completed' if all(r['exit_code']==0 for r in manifest['runs']) else 'completed_with_failures'
manifest['finished_at']=datetime.now(timezone.utc).isoformat();save()
