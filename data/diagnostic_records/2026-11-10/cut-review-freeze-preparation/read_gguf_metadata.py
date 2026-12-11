"""Read GGUF metadata only, without importing inference libraries or reading tensors."""
import struct,json,hashlib
from pathlib import Path
p=Path('models/Qwen2.5-14B-Instruct-Q4_K_M.gguf');out=Path('data/diagnostic_records/2026-11-10/cut-review-freeze-preparation')
fixed={0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}
with p.open('rb') as f:
 def num(fmt):return struct.unpack('<'+fmt,f.read(struct.calcsize('<'+fmt)))[0]
 def string(keep=True):
  n=num('Q')
  if keep:return f.read(n).decode('utf-8')
  f.seek(n,1)
 def val(t,keep=True):
  if t in fixed:
   if keep:return num(fixed[t])
   f.seek(struct.calcsize('<'+fixed[t]),1);return None
  if t==8:return string(keep)
  if t==9:
   subtype=num('I');count=num('Q')
   if subtype in fixed:f.seek(count*struct.calcsize('<'+fixed[subtype]),1)
   else:
    for _ in range(count):val(subtype,False)
   return {'array_element_type':subtype,'count':count,'values_not_collected':True}
  raise ValueError(t)
 assert f.read(4)==b'GGUF';version=num('I');nt=num('Q');nk=num('Q');meta={};keys=[]
 for _ in range(nk):
  k=string();t=num('I');keys.append(k)
  keep=(k.startswith('general.') or k.startswith('qwen2.') or k in ['tokenizer.chat_template','tokenizer.ggml.model','tokenizer.ggml.pre','tokenizer.ggml.bos_token_id','tokenizer.ggml.eos_token_id','tokenizer.ggml.padding_token_id','tokenizer.ggml.add_bos_token','tokenizer.ggml.add_eos_token'])
  value=val(t,keep)
  if keep:meta[k]=value
 offset=f.tell()
result=dict(status='metadata_only_no_tensor_load',path=str(p.resolve()),gguf_version=version,tensor_count=nt,metadata_count=nk,metadata_end_offset=offset,metadata_keys=keys,selected_metadata=meta)
(out/'model-metadata.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
template=meta.get('tokenizer.chat_template');assert isinstance(template,str)
(out/'chat-template.jinja').write_text(template)
print(json.dumps({k:v for k,v in meta.items() if k!='tokenizer.chat_template'},ensure_ascii=False));print('template_sha256',hashlib.sha256(template.encode()).hexdigest(),'metadata_end',offset)
