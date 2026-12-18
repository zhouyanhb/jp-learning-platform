#!/usr/bin/env python3
"""Bounded Round31C diagnostic: one-sided candidate vs original, never auto-repair.
Run from project root. Default preflight only; --measure uses frozen CTC and V2-A.
"""
import argparse
from collections import Counter
import hashlib
import importlib.util
import inspect
import json
import math
from pathlib import Path
import secrets
import tempfile
import wave

RATE=16000
EVIDENCE_SHA="fe91af25e5a7df75b3103f046295529960ced9e11f7629d7c4da890fc0a5b0df"
HELPER_SHA="67ee5c656e6239638abc1d49379ff10791b050d15360855177604e6d012d0f24"
DIRECTIONS=("HEAD_EXTEND","HEAD_TRIM","TAIL_EXTEND","TAIL_TRIM")
PROTOCOL={"schema":"round31c-one-sided-v1","automatic_action":"ABSTAIN",
          "selection":"All 24 non-control successful Round31B rows; no human labels read. One closest feasible endpoint per direction; original included in same frozen ranking group.",
          "joint":"Move exactly shared boundary only, keep both outer endpoints; otherwise preserve all other ranges. Reject existing/new overlaps involving changed cues.",
          "scope":"At most 24 rank calls, 5 ranges per group, 1 model load, 3 PCM reads. At most 24 blind pairs. No threshold search."}

def req(ok,msg):
    if not ok: raise ValueError(msg)
def sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def load(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def json_safe(x):
    # Preserve nonfinite values explicitly, never turn them into valid CTC scores.
    if type(x) is float and not math.isfinite(x):
        return "NONFINITE_NAN" if math.isnan(x) else ("NONFINITE_POS_INF" if x>0 else "NONFINITE_NEG_INF")
    if isinstance(x,dict):return {k:json_safe(v) for k,v in x.items()}
    if isinstance(x,(tuple,list)):return [json_safe(v) for v in x]
    return x
def dump(p,d):Path(p).write_text(json.dumps(json_safe(d),ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
def span(t):return [round(t[k]*RATE) for k in ("start_seconds","end_seconds")]
def overlap(a,b):return max(a[0],b[0])<min(a[1],b[1])
def contains(a,b):return a[0]<=b[0]<=b[1]<=a[1]
def finite(v):return type(v) in (float,int) and math.isfinite(v)
def valid_range(r,total):return len(r)==2 and all(type(x)is int for x in r) and 0<=r[0]<r[1]<=total
def rows_from_report(report):
    return [dict(x["identity"],**{k:x["subtitle_time_range"][k] for k in ("start_seconds","end_seconds")}) for x in report["subtitles"]]

def topology(subs,index,new,total):
    """No automatic permission implied by structural feasibility."""
    pos=next(i for i,s in enumerate(subs) if s["index"]==index)
    old=span(subs[pos]);others=[span(s) for s in subs]
    if not valid_range(new,total) or sum(a!=b for a,b in zip(old,new))!=1:return None,"NOT_ONE_VALID_EDGE"
    if any(overlap(old,r) for i,r in enumerate(others) if i!=pos):return None,"ORIGINAL_OVERLAP"
    side=0 if old[0]!=new[0] else 1
    edge=old[side];nedge=new[side];inverse=1-side
    near=pos-1 if side==0 else pos+1
    matches=[i for i,r in enumerate(others) if i!=pos and r[inverse]==edge]
    joint=None
    if matches:
        if matches!=[near]:return None,"AMBIGUOUS_SHARED_EDGE"
        nr=others[near];after=nr.copy();after[inverse]=nedge
        if not valid_range(after,total):return None,"NEIGHBOR_EMPTY_OR_INVALID"
        if any(overlap(nr,r) or overlap(after,r) for i,r in enumerate(others) if i not in (pos,near)):return None,"NEIGHBOR_THIRD_CUE_OVERLAP"
        if overlap(new,after):return None,"NEW_PAIR_OVERLAP"
        before_pair=[nr,old] if side==0 else [old,nr]
        after_pair=[after,new] if side==0 else [new,after]
        req(before_pair[0][1]==before_pair[1][0] and after_pair[0][1]==after_pair[1][0]
            and before_pair[0][0]==after_pair[0][0] and before_pair[1][1]==after_pair[1][1],"Joint union mismatch")
        joint={"index":subs[near]["index"],"text":subs[near]["text"],"old":nr,"new":after,"union":[before_pair[0][0],before_pair[1][1]],"neighbor_first":side==0}
    if any(overlap(new,r) for i,r in enumerate(others) if i!=pos and not(joint and i==near)):return None,"NEW_OTHER_OVERLAP"
    context=[]
    for i in (pos-1,pos+1):
        if 0<=i<len(subs):
            context.append({"side":"previous" if i<pos else "next","index":subs[i]["index"],"text":subs[i]["text"],"range":others[i]})
    return {"old":old,"new":new,"side":"HEAD" if side==0 else "TAIL",
            "change_range":sorted([edge,nedge]),"joint":joint,"adjacent":context,
            "effect":"ADD" if (nedge<edge if side==0 else nedge>edge) else "REMOVE"},None

def plan_row(r,subs,total):
    p,e=r["plan"],r["evidence"];index=r["identity"]["index"]
    original=p["original_range_samples"];win=p["window_range_samples"]
    sub=next(s for s in subs if s["index"]==index)
    req(span(sub)==original and all(sub[k]==v for k,v in r["identity"].items()),"Original identity mismatch")
    req(valid_range(original,total) and valid_range(win,total) and contains(win,original) and win[1]-win[0]<=12*RATE,"Window identity mismatch")
    supports=[[x["global_sample"],x["global_sample"]+400] for x in e["anchors"]]
    req(supports and all(contains(win,x) for x in supports),"Missing support")
    endpoints={d:{} for d in DIRECTIONS}
    for c in e["candidates"]:
        cr=c["range_samples"];req(valid_range(cr,total) and contains(win,cr),"Bad frozen range")
        for side in (0,1):
            if cr[side]==original[side]:continue
            new=original.copy();new[side]=cr[side]
            d=("HEAD_" if side==0 else "TAIL_")+("EXTEND" if (cr[side]<original[side] if side==0 else cr[side]>original[side]) else "TRIM")
            endpoints[d].setdefault(tuple(new),[]).append(cr)
    options=[];rejected=Counter();all_count=0
    for d in DIRECTIONS:
        feasible=[]
        for new,sources in endpoints[d].items():
            all_count+=1;new=list(new)
            if not all(contains(new,x) for x in supports):rejected["ANCHOR_SUPPORT_NOT_CONTAINED"]+=1;continue
            t,reason=topology(subs,index,new,total)
            if reason:rejected[reason]+=1;continue
            t.update(direction=d,source_candidate_ranges=sources)
            feasible.append(t)
        if feasible:
            options.append(min(feasible,key=lambda x: x["change_range"][1]-x["change_range"][0]))
    return {"item_id":r["item_id"],"year":r["year"],"identity":r["identity"],"target_text":p["target_text"],
            "window":win,"original":original,"options":options,"rejected":dict(rejected),"distinct_endpoint_options":all_count,
            "original_contains_all_supports":all(contains(original,x) for x in supports),"automatic_action":"ABSTAIN"}

def make_plans(e,recordings):
    rows=[r for r in e["records"] if not r["control"] and r["evidence"]["status"]=="CANDIDATES_GENERATED_NOT_RANKED"]
    req(len(rows)==24 and len({r["item_id"] for r in rows})==24,"Frozen cohort mismatch")
    plans=[plan_row(r,*recordings[r["year"]]) for r in rows]
    return plans,{r["item_id"]:r for r in rows}
def summary(plans):
    return {"cohort":len(plans),"with_options":sum(bool(p["options"]) for p in plans),
            "options":sum(len(p["options"]) for p in plans),"joint_options":sum(bool(x["joint"]) for p in plans for x in p["options"]),
            "direction_counts":dict(Counter(x["direction"] for p in plans for x in p["options"])),"rejected_endpoint_counts":dict(sum((Counter(p["rejected"]) for p in plans),Counter()))}

def helper(path):
    req(sha(path)==HELPER_SHA,"Round31B helper hash differs")
    spec=importlib.util.spec_from_file_location("r31b_frozen",path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod
def pick_path(arg,names,expected):
    choices=[Path(arg)] if arg else list(names)
    for p in choices:
        if p.is_file() and sha(p)==expected:return p.resolve()
    raise ValueError("Cannot locate frozen file with expected SHA: "+expected+"; use explicit path option")
def pcm_hash(window,r):
    a,b=[x-window.global_start_sample for x in r]
    return hashlib.sha256(window.samples[a:b].astype("<f4",copy=False).tobytes()).hexdigest()
def score_once(observer,reader,pcm,p,r):
    w=reader.window(pcm,start_sample=p["window"][0],end_sample_exclusive=p["window"][1])
    req(w is not None and [w.global_start_sample,w.global_end_sample_exclusive]==p["window"],"Window mismatch")
    ev=r["evidence"]
    req(reader.window_sha256(w)==ev["window_sha256"],"Window bytes changed")
    req(all(pcm_hash(w,c["range_samples"])==c["pcm_float32_sha256"] for c in ev["candidates"]),"Prior candidate PCM differs")
    ranges=[p["original"]]+[x["new"] for x in p["options"]]
    if len(ranges)==1:return {"status":"NO_GEOMETRIC_OPTION","automatic_action":"ABSTAIN"}
    ranking=observer._rank(window=w,sample_rate=RATE,candidate_result={"candidates":[{"start_sample":a,"end_sample_exclusive":b} for a,b in ranges]},text=p["target_text"])
    req(ranking.get("action")=="ABSTAIN","Non-abstaining ranker")
    ret={"status":"NO_RANKED_PROPOSAL","ranking":ranking,"automatic_action":"ABSTAIN"}
    if ranking.get("ranking_status")!="REVIEW_ONLY":return ret
    req(ranking["target_tokens"]==ev["target_tokens"] and ranking["geometry"]=={"width":400,"hop":320},"Ranking target or geometry mismatch")
    req(ranking["ranker_provenance"]==observer.source_module_loader.provenance(),"Ranking provenance drift")
    ids={f"candidate_{i:03d}":s for i,s in enumerate(ranges)}
    req(ranking["review_candidate"] in ids,"Unknown ranker selection")
    scored=ranking["candidates"]
    req(len(scored)==len({x["candidate_id"] for x in scored}),"Duplicate score identity")
    for x in scored:
        cid=x["candidate_id"];req(cid in ids and [x["start_sample"],x["end_sample_exclusive"]]==ids[cid] and x["pcm_sha256"]==pcm_hash(w,ids[cid]),"Ranked PCM identity mismatch")
    chosen=ranking["review_candidate"]
    if chosen=="candidate_000":ret["status"]="ORIGINAL_SELECTED";return ret
    byid={x["candidate_id"]:x for x in scored}
    feats={x["candidate_id"]:x for x in ranking["features"]}
    def measured(cid):
        c=byid.get(cid,{})
        scores=c.get("ctc_candidate_scores") or {}
        return c.get("ctc_status")=="OK" and all(finite(scores.get(k)) for k in ("logp_blank","logp_target","logp_double_target")) and all(finite(c.get(k)) for k in ("head_rms_80","tail_rms_80")) and feats.get(cid,{}).get("boundary_measurement_complete") is True
    if not all(measured(c) for c in ("candidate_000",chosen)):
        ret["status"]="INCOMPLETE_ORIGINAL_OR_PROPOSAL_MEASUREMENT";return ret
    ret.update(status="PROPOSAL_REVIEW_ONLY",proposal=p["options"][int(chosen.split("_")[1])-1])
    return ret

def pcm_bytes(p,span_):
    with wave.open(str(p),"rb") as w:w.setpos(span_[0]);return w.readframes(span_[1]-span_[0])
def export_pair(out,audit,pcm,total,p,result):
    t=result["proposal"];item=p["item_id"]
    order=["original","proposal"];secrets.SystemRandom().shuffle(order)
    sides={};key={}
    for letter,which in zip("AB",order):
        new=which=="proposal";r=t["new"] if new else t["old"]
        c=audit.clip(pcm,out/f"{item}-{letter}.wav",*r,total)
        side={"current":c}
        if t["joint"]:
            j=t["joint"];nr=j["new"] if new else j["old"]
            side["neighbor"]=audit.clip(pcm,out/f"{item}-{letter}-neighbor.wav",*nr,total)
        sides[letter]=side;key[letter]={"role":which,**side}
    if t["joint"]:
        j=t["joint"]
        for letter in "AB":
            c=sides[letter]["current"]["samples"];n=sides[letter]["neighbor"]["samples"]
            ranges=[n,c] if j["neighbor_first"] else [c,n]
            req(pcm_bytes(pcm,ranges[0])+pcm_bytes(pcm,ranges[1])==pcm_bytes(pcm,j["union"]),"Joint PCM conservation failed")
    change=audit.clip(pcm,out/f"{item}-change.wav",*t["change_range"],total)
    adjacent=[]
    for a in t["adjacent"]:
        if t["joint"] and a["index"]==t["joint"]["index"]:continue
        adjacent.append({"side":a["side"],"text":a["text"],"clip":audit.clip(pcm,out/f"{item}-{a['side']}.wav",*a["range"],total)})
    row={"item_id":item,"text":p["identity"]["text"],"target_text":p["target_text"],"sides":sides,
         "neighbor_text":t["joint"]["text"] if t["joint"] else None,"change":change,"adjacent":adjacent}
    # Mapping stays in key JSON, not the review UI. Neither source order nor ranking is displayed.
    return row,{"item_id":item,"year":p["year"],"index":p["identity"]["index"],"mapping":key,"direction":t["direction"],"change":change,"joint":t["joint"],"adjacent":adjacent}

HTML='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>Round 31C 单侧边界盲听</title>
<style>body{font:16px system-ui;background:#f3f5f7;color:#17202c;max-width:1000px;margin:32px auto;padding:0 16px}article{background:white;padding:20px;border:1px solid #ddd;border-radius:10px;margin:16px 0}audio{display:block;width:100%;margin:8px 0}select,textarea,button{font:inherit;padding:8px;margin:8px 0}label{display:block}textarea{width:95%;min-height:42px}button{background:#173f70;color:white;border:0;border-radius:7px;cursor:pointer}small{color:#536174}</style>
<h1>Round 31C：单侧边界盲听</h1><p>独立播放 A、B；分别判断整句，包括首部、尾部。若有相邻句 A/B，也必须分别听。无法确定不要猜。变化片段可能是加入或移除，判断其发音归属，不根据时长猜好坏。</p>
<p id="progress"></p><main id="items"></main><button id="save">导出全部已填结果</button><p id="msg"></p>
<script>
const rows=__ROWS__, proof=__PROOF__;
const labels=["请选择","完整、无串音","首部截断","尾部截断","首部串音","尾部串音","多个边界缺陷","其他问题（非边界）","无法判断"];
const ownership=["请选择","当前句发音","上一句发音","下一句发音","静音或非语言声","混合发音","无法判断"];
const storeKey="r31c-"+proof;let answers={};try{answers=JSON.parse(localStorage.getItem(storeKey)||"{}")}catch(e){}
function el(tag,parent,txt){const n=document.createElement(tag);if(txt)n.textContent=txt;parent.append(n);return n}
function audio(parent,c){const n=el("audio",parent);n.controls=true;n.preload="none";n.src=c.file}
function check(){let done=rows.filter(r=>fields(r).every(k=>answers[r.item_id]?.[k]&&answers[r.item_id][k]!=="请选择")).length;document.getElementById("progress").textContent="已填写 "+done+" / "+rows.length;return done}
function fields(r){return ["A","B","ownership",...(r.neighbor_text?["neighbor_A","neighbor_B"]:[])]}
function changed(){try{localStorage.setItem(storeKey,JSON.stringify(answers))}catch(e){}check()}
function select(parent,r,k,caption,opts){let l=el("label",parent,caption+" ");let s=el("select",l);for(const v of opts){let o=el("option",s,v);o.value=v}answers[r.item_id]??={};s.value=answers[r.item_id][k]||"请选择";s.onchange=()=>{answers[r.item_id][k]=s.value;changed()}}
for(const r of rows){let a=el("article",document.getElementById("items"));el("h2",a,r.item_id);el("p",a,"当前："+r.text);if(r.target_text!==r.text)el("small",a,"声学目标："+r.target_text);if(r.neighbor_text)el("p",a,"相邻："+r.neighbor_text);
for(const l of ["A","B"]){el("h3",a,l);audio(a,r.sides[l].current);select(a,r,l,l+" 当前句听感",labels);if(r.neighbor_text){el("p",a,l+" 相邻句");audio(a,r.sides[l].neighbor);select(a,r,"neighbor_"+l,l+" 相邻句听感",labels)}}
el("h3",a,"变化片段");audio(a,r.change);select(a,r,"ownership","片段属于",ownership);
if(r.adjacent.length){let d=el("details",a);el("summary",d,"其他相邻原字幕（按需听）");for(const x of r.adjacent){el("p",d,(x.side==="previous"?"上一句：":"下一句：")+x.text);audio(d,x.clip)}}
let note=el("textarea",a);note.placeholder="备注：具体缺失音、串入音、多人合并等";note.value=answers[r.item_id].note||"";note.oninput=()=>{answers[r.item_id].note=note.value;changed()}}
check();
document.getElementById("save").onclick=()=>{if(check()!==rows.length){document.getElementById("msg").textContent="请完成所有必填项（可以选无法判断）。";return}
const result={schema:"round31c-blind-review-v1",review_key_sha256:proof,items:rows.map(r=>({item_id:r.item_id,labels:answers[r.item_id],sides:r.sides,change:r.change,adjacent:r.adjacent}))};
const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));a.download="round31c_blind_review_results.json";a.click();};
</script>'''
def safe_json(v):return json.dumps(v,ensure_ascii=False).replace("<","\\u003c").replace("\u2028","\\u2028").replace("\u2029","\\u2029")

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--measure",action="store_true")
    ap.add_argument("--evidence",type=Path);ap.add_argument("--helper-dir",type=Path)
    for y in ("2025","2024","2023"):ap.add_argument("--pcm-"+y,type=Path)
    args=ap.parse_args();root=Path.cwd();folder=Path(__file__).resolve().parent
    ep=pick_path(args.evidence,root.glob("reports/round31b_window_coverage/run-*/round31b_window_evidence.json"),EVIDENCE_SHA)
    e=load(ep);pp=ep.with_name("window_preflight.json")
    req(sha(pp)==e["preflight_sha256"] and load(pp)["inputs_sha256"]==e["inputs_sha256"],"Round31B preflight binding differs")
    req(e["engineering_status"]=="COVERAGE_TARGET_MET_DIAGNOSTIC_ONLY" and e["automatic_action"]=="ABSTAIN","Round31B not passed")
    hp=pick_path(None if args.helper_dir is None else args.helper_dir/"round31b_window_coverage.py",[folder/"round31b_window_coverage.py",root/"experiments/round31b/round31b_window_coverage.py"],HELPER_SHA)
    b=helper(hp);audit=b.audit_module(hp.with_name("round31a_defect_audit.py"))
    inputs={};protected={ep:sha(ep),pp:sha(pp),hp:sha(hp),hp.with_name("round31a_defect_audit.py"):b.AUDIT_SHA}
    for y in ("2025","2024","2023"):
        d=audit.validate_recording(root,y,getattr(args,"pcm_"+y));inputs[y]=d
        for k in ("report","official","source","pcm"):
            protected[d[k]]=sha(d[k])
        srt=d["official"].with_suffix(".srt")
        if srt.exists():protected[srt]=sha(srt)
    req(Counter(e["inputs_sha256"].values())==Counter(v for k,v in protected.items() if k not in (ep,pp,hp,hp.with_name("round31a_defect_audit.py"))),"Protected inputs differ from Round31B")
    def unchanged():req(all(p.is_file() and sha(p)==h for p,h in protected.items()),"Protected input changed")
    plans,byid=make_plans(e,{y:(d["subs"],d["info"]["total_samples"]) for y,d in inputs.items()})
    parent=root/"reports/round31c_one_sided";parent.mkdir(parents=True,exist_ok=True);out=Path(tempfile.mkdtemp(prefix="run-",dir=parent))
    stat=summary(plans);common={"protocol":PROTOCOL,"script_sha256":sha(__file__),"source_evidence_sha256":sha(ep),"source_preflight_sha256":sha(pp),"protected_inputs_sha256":{str(k):v for k,v in protected.items()},"static_summary":stat,"automatic_action":"ABSTAIN"}
    unchanged();dump(out/"round31c_preflight.json",dict(common,plans=plans,protected_inputs_unchanged=True))
    print("Preflight:",json.dumps(stat,ensure_ascii=False),flush=True);print(out,flush=True)
    if not args.measure:return 0
    from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver
    from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader
    from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
    from jp_learning_platform.infrastructure import acoustic_shadow_features
    code={k:sha(inspect.getfile(v)) for k,v in (("observer",AcousticShadowObserver),("pcm_reader",PcmEvidenceReader),("aligner",WhisperXAlignerAdapter),("feature_module",acoustic_shadow_features))}
    req(code==b.BASELINE_HASHES==e["code_sha256"],"Production source drift")
    observer=AcousticShadowObserver(report_directory=out,aligner=WhisperXAlignerAdapter(device="cpu",language_code="ja"),write_audio_previews=False)
    observer._provenance();observer.source_module_loader.ctc_candidate_competition()
    prov=observer.source_module_loader.provenance();req({k:v["sha256"] for k,v in prov.items()}==b.FROZEN_HASHES,"Frozen source drift")
    observer.ensure_model_loaded("Round31C paired comparison only");observer._ensure_ctc_state()
    req(observer._model_load.count==1 and observer._ctc_state,"Model unavailable")
    cfg=observer._ctc_state["model"].config;req(b.model_geometry(cfg)==(400,320),"Model geometry drift")
    req(str(getattr(cfg,"_name_or_path",""))==e["model_config_name_or_path"],"Model identity drift")
    req(hashlib.sha256(json.dumps(observer._ctc_state["dictionary"],sort_keys=True,ensure_ascii=False).encode()).hexdigest()==e["dictionary_sha256"],"Dictionary drift")
    records=[];rows=[];keys=[];decode=0;calls=0
    for y,d in inputs.items():
        reader=PcmEvidenceReader();pcm=d["pcm"];total=d["info"]["total_samples"]
        req(reader.read(pcm) is not None,"PCM unavailable");evidence=reader.evidence_for(pcm)
        req(evidence.sha256==d["info"]["pcm_sha256"] and evidence.total_samples==total and evidence.sample_rate==RATE,"PCM drift")
        for p in plans:
            if p["year"]!=y:continue
            calls+=bool(p["options"])
            result=score_once(observer,reader,pcm,p,byid[p["item_id"]]);records.append({"plan":p,"result":result})
            if result["status"]=="PROPOSAL_REVIEW_ONLY":
                row,key=export_pair(out,audit,pcm,total,p,result);rows.append(row);keys.append(key)
            print(p["item_id"],result["status"],flush=True)
        req(reader.decode_count==1,"Unexpected repeated PCM decode");decode+=reader.decode_count;del reader
    req(len(records)==24 and calls<=24 and decode==3 and observer._model_load.count==1,"Resource contract failed")
    unchanged();receipt=dict(common,records=records,rank_calls=calls,pcm_decode_count=decode,model_load_count=1,code_sha256=code,frozen_provenance=prov,status_counts=dict(Counter(x["result"]["status"] for x in records)),review_pair_count=len(rows),protected_inputs_unchanged=True)
    dump(out/"round31c_evidence.json",receipt)
    dump(out/"review_key.json",{"schema":"round31c-review-key-v1","evidence_sha256":sha(out/"round31c_evidence.json"),"pairs":keys})
    if rows:
        (out/"review.html").write_text(HTML.replace("__ROWS__",safe_json(rows)).replace("__PROOF__",safe_json(sha(out/"review_key.json"))),encoding="utf-8")
        print("Open:",out/"review.html",flush=True)
    print("Status:",receipt["status_counts"],"Review pairs:",len(rows),"Evidence:",out/"round31c_evidence.json",flush=True)
    return 0
if __name__=="__main__":raise SystemExit(main())
