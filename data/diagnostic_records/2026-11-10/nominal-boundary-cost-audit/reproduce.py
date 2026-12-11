import json, inspect, hashlib
from pathlib import Path
from jp_learning_platform.infrastructure import word_subtitle_builder as w
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
from experiments.probe_display_boundaries import _recording, _plan_arguments
p=Path('data/diagnostic_records/2026-11-09/nominal-predicate-candidate-assessment/recorded-sentence.json')
s=_sentence_from_payload(json.loads(p.read_text())['sentence'])
r={}
with _recording(w,r):
    cues=w.WordSubtitleBuilder()._display_cues(s)
b,pr,safe,mc,ms,complete=_plan_arguments(r['_select_display_plan'][0])
actual=tuple(r['_select_display_plan'][0]['result'])
def detail(path):
    parts=[]; feasible=True
    for start,end in zip(path,path[1:]):
        chars=b[end][0]-b[start][0]; dur=b[end][1]-b[start][1]
        co=max(0,chars-mc); do=max(0,dur-ms)
        bounded=((end in complete or (start in complete and end==len(b)-1)) and not do and chars<=mc+max(1,mc//4))
        ok=chars>0 and dur>0 and (not(co or do) or bounded)
        feasible &= ok
        terms=dict(base=10,boundary=10-min(24.,pr.get(end,0.)) if end!=len(b)-1 else 0.,short=max(0.,.65-dur)*24+max(0,10-chars)*2,balance=12*(chars/mc)**2,overflow=co*.25 if bounded else (co+do*4)*100)
        parts.append(dict(text=s.text[b[start][0]:b[end][0]],chars=chars,duration=dur,first_pass_feasible=ok,terms=terms,total=sum(terms.values())))
    return dict(path=path,offsets=[b[i][0] for i in path],first_pass_feasible=feasible,total=sum(x['total'] for x in parts),parts=parts)
plans=[detail(actual),detail((0,len(b)-1))]
for offset in [12,23,37,42,43]:
    ix=next((i for i,x in enumerate(b) if x[0]==offset),None)
    if ix is not None and ix in safe:plans.append(detail((0,ix,len(b)-1)))
# Exhaustively compare all legal two-piece paths and selected path's direct arithmetic.
two=[detail((0,i,len(b)-1)) for i in safe if 0<i<len(b)-1]
valid=sorted((x for x in two if x['first_pass_feasible']),key=lambda x:(x['total'],x['path']))
assert valid[0]['path']==actual
out=dict(scope='One existing development sentence; live production planner inputs. Arithmetic explanation only; no rules or weights changed. Component formula copied for audit, not a production cost API.',planner_sha256=hashlib.sha256(inspect.getsource(w._select_display_plan).encode()).hexdigest(),input_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),actual=detail(actual),comparisons=plans[1:],best_two_piece=valid[:5])
dest=Path('data/diagnostic_records/2026-11-10/nominal-boundary-cost-audit');dest.mkdir(exist_ok=True)
(dest/'costs.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
for plan in [out['actual'],*out['comparisons']]:
 print(plan['offsets'],plan['first_pass_feasible'],round(plan['total'],6),[(x['chars'],round(x['duration'],3),x['terms']) for x in plan['parts']])
print('best two-piece offsets', [x['offsets'] for x in valid[:5]])
