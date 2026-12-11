import errno
import hashlib
import importlib.metadata
import json
import socket
from pathlib import Path

base = Path(__file__).resolve().parent
prior = Path('data/diagnostic_records/2026-11-10/cut-review-freeze-preparation')
def read(path):
    return json.loads(path.read_text())
def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
def denied(operation):
    with socket.socket() as sock:
        sock.settimeout(2)
        try:
            operation(sock)
        except OSError as error:
            if error.errno in (errno.EPERM, errno.EACCES):
                return error.errno
            raise
        raise RuntimeError('Network operation was permitted')
probes = {
    'bind': denied(lambda sock: sock.bind(('127.0.0.1', 0))),
    'connect': denied(lambda sock: sock.connect(('192.0.2.1', 443))),
}
print('Network probes denied', flush=True)
from llama_cpp import Llama, LlamaGrammar
from jinja2 import Environment
settings = read(prior/'proposed-settings.json')
path = Path(settings['model_path'])
assert digest(path) == settings['model_sha256']
assert digest(base/'cases.json') == 'ad69554a8b1d769e0c3ed6c9f0b0096e7d44cf2e94549cc941de7e6e1784f85a'
version = importlib.metadata.version('llama-cpp-python')
assert version == '0.3.34'
model = Llama(model_path=str(path), **settings['load'])
template = Environment().from_string((prior/'chat-template.jinja').read_text())
system = (base/'system-prompt-v2.txt').read_text()
labels = ['suspected_broken', 'no_issue_found', 'unknown']
schema = {'type':'object','properties':{'cut_id':{'type':'string'},'offset':{'type':'integer'},'label':{'enum':labels},'connection_type':{'type':'string'},'reason':{'type':'string'}},'required':['cut_id','offset','label','connection_type','reason'],'additionalProperties':False}
def tokens(request):
    request = dict(request)
    offset = request['offset']
    request['cut_left'] = request['current_text'][:offset]
    request['cut_right'] = request['current_text'][offset:]
    messages = [{'role':'system','content':system},{'role':'user','content':json.dumps(request,ensure_ascii=False)}]
    prompt = template.render(messages=messages,add_generation_prompt=True,tools=None)
    return model.tokenize(prompt.encode(),add_bos=False,special=True)
budgets = [{'cut_id':r['cut_id'],'tokens':len(tokens(r))} for r in read(prior/'request-data-draft.json')]
assert len(budgets)==66
print('Longest formal prompt', max(budgets,key=lambda r:r['tokens']),flush=True)
results=[]
for case in read(base/'cases.json'):
    left,right=case['left'],case['right']
    request=dict(cut_id=case['cut_id'],offset=len(left),current_text=left+right,current_cue_ranges=[[0,len(left)],[len(left),len(left+right)]],previous_text='',next_text='')
    model.reset()
    raw=model.create_completion(tokens(request),grammar=LlamaGrammar.from_json_schema(json.dumps(schema),verbose=False),stop=['<|im_end|>'],**settings['generation'])['choices'][0]['text']
    try:
        parsed=json.loads(raw)
        valid=set(parsed)==set(schema['required']) and parsed['cut_id']==case['cut_id'] and type(parsed['offset']) is int and parsed['offset']==len(left) and parsed['label'] in labels and all(isinstance(parsed[k],str) for k in ('reason','connection_type'))
    except (ValueError,TypeError,KeyError):
        parsed,valid=None,False
    results.append(dict(case=case,raw=raw,valid=valid,label_matches=valid and parsed['label']==case['expected']))
    print(results[-1],flush=True)
report=dict(probes=probes,runtime=version,model_sha256=settings['model_sha256'],prompt_sha256=digest(base/'system-prompt-v2.txt'),cases_sha256=digest(base/'cases.json'),schema=schema,budgets=budgets,results=results,formal_inference_calls=0)
with (base/'results.json').open('x') as f:
    json.dump(report,f,ensure_ascii=False,indent=2)
