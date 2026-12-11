"""Local files and package metadata only. Does not import inference libraries or load models."""
from pathlib import Path
import hashlib,json,shutil,platform,importlib.metadata,struct
out=Path('data/diagnostic_records/2026-11-10/cut-review-local-model-inventory')
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
d=dict(status='static_resource_inventory_only_not_inference_verified',date='2026-11-10',machine=platform.machine(),memory_status='sysctl access denied; not established, no escalation',models=[],tools={n:shutil.which(n) for n in ['ollama','llama-cli','llama-server','mlx_lm.generate','lms']},packages={},ollama_manifests=[],operations='Filesystem metadata, model-file hashing, GGUF header reading, package metadata and source inspection only; no inference imports, network, audio or text submission.')
for n in ['mlx','mlx-lm','transformers','torch','llama-cpp-python','ollama','huggingface-hub','safetensors']:
 try:d['packages'][n]=importlib.metadata.version(n)
 except importlib.metadata.PackageNotFoundError:d['packages'][n]=None
for p in sorted(Path('models').glob('*.gguf')):
 with p.open('rb') as f:magic=f.read(4);version=struct.unpack('<I',f.read(4))[0]
 assert magic==b'GGUF'
 item=dict(path=str(p.resolve()),bytes=p.stat().st_size,sha256=sha(p),gguf_version=version,identity_basis='Local filename, GGUF header and local SHA-256; upstream model/revision and metadata not independently verified; no load test')
 d['models'].append(item);print(p.name,item['sha256'],flush=True)
root=Path.home()/'.ollama/models'
for p in sorted((root/'manifests').rglob('*')):
 if p.is_file():
  m=json.loads(p.read_text());layers=[]
  for x in m.get('layers',[]):
   blob=root/'blobs'/x['digest'].replace(':','-');layers.append(dict(media_type=x.get('mediaType'),declared_sha256=x.get('digest'),declared_size=x.get('size'),blob_exists=blob.exists(),actual_size=blob.stat().st_size if blob.exists() else None,content_hash_checked=False))
  d['ollama_manifests'].append(dict(path=str(p),sha256=sha(p),layers=layers))
d['limitations']=['No model was loaded; performance, memory fit, Japanese-review quality and output format not tested.','No Ollama service contacted or started; remote fallback and network isolation not runtime verified.','llama_cpp local model_path constructor in existing qwen_repairer has no explicit remote fallback; source-path inspection is not proof of offline runtime.','Existing transcript repair prompt changes words; must not be reused as cut-review runner.','Future run requires pinned model metadata/chat template/settings, network containment, prompt/context and thresholds; no model trial authorization inferred.']
(out/'inventory.json').write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
