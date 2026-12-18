#!/usr/bin/env python3
"""Round32A fixed holdout, read-only. Run once from project root.
No ASR/full alignment or production writer. With --summarize audit the local blind review.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import importlib.util
import inspect
import json
import math
from pathlib import Path
import sys
import tempfile
import wave

RATE=16000
RECORDINGS=("2017年12月N2听力","2018年12月N2听力","2020年12月N2听力")
N_PER=20
SEED="round32a-holdout-independent-extension-v1-20261218"
R31C_SHA="20b2e44f38b0d9bf23c46ec98b290d8ffd17492bb2223ebcfd0640704b8e3407"
R31B_SHA="67ee5c656e6239638abc1d49379ff10791b050d15360855177604e6d012d0f24"
DICTIONARY_SHA="0350bd644be059159e5df4c3f13f15a2c1e877e6ceb189f883a3513c0d8d41b3"
MODEL_NAME="jonatasgrosman/wav2vec2-large-xlsr-53-japanese"
DEV_SOURCE_SHAS={"4dcf9bee9a78b400e02c74b45d22bbacd5cd2401057d989bcc88eeaa220f80de","dbc033e5fdceddec80ef0ccd89161fd9e18ade4e3e92b40a2f09740662c3eb74","b170f04689e38099a17d055f8f58065f5268a920b968f68331daf9e84a3ec4fc"}
FIELDS=("index","text","source_sentence_index","start_char","end_char")
MIN_REVIEW=20
MIN_IMPROVE=5
MIN_RECORDINGS_WITH_IMPROVEMENT=2
CLEAN="完整、无串音"
DEFECTS={"首部截断","尾部截断","首部串音","尾部串音","多个边界缺陷"}
LABELS={CLEAN,*DEFECTS,"其他问题（非边界）","无法判断"}
OWNERS={"当前句发音","上一句发音","下一句发音","静音或非语言声","混合发音","无法判断"}
PROTOCOL={"schema":"round32a-extension-holdout-v1","recordings":list(RECORDINGS),"per_recording":N_PER,"seed":SEED,
  "selection":"SHA256(seed|recording|subtitle_index); first 20 from exact old hull-blocked population, before CTC. Failed/capped cases not replaced.",
  "policy":"Run complete R31B generation and R31C four-direction comparison unchanged; post-filter only selected non-shared HEAD_EXTEND or TAIL_EXTEND; no fallback. Veto both if simultaneous proposals overlap.",
  "acceptance":{"min_review_pairs":MIN_REVIEW,"min_confirmed_improvements":MIN_IMPROVE,"min_recordings_with_improvements":MIN_RECORDINGS_WITH_IMPROVEMENT,"max_observed_regressions":0,"max_unresolved_safety":0},
  "stop":"One fixed holdout; no replacement, extra recording, threshold fitting or repeat. A pass permits discussion of feature-flagged limited rollout only, not default automatic repair.",
  "automatic_action":"ABSTAIN"}

def req(ok,msg):
    if not ok:raise ValueError(msg)
def sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def load(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def dump(p,d):Path(p).write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
def frozen_module(path,digest,name):
    req(path.is_file() and sha(path)==digest,f"Frozen helper missing/hash mismatch: {path}")
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def sample_order(recording,index):
    return hashlib.sha256(f"{SEED}|{recording}|{index}".encode()).hexdigest()
def choose_sample(recording,pop):
    req(len({x["identity"]["index"] for x in pop})==len(pop),"Duplicate blocked population")
    req(len(pop)>=N_PER,f"Insufficient frozen BLOCKED population for {recording}; no replacement")
    return sorted(pop,key=lambda x:(sample_order(recording,x["identity"]["index"]),x["identity"]["index"]))[:N_PER]
def extension_allowed(o):
    if not isinstance(o,dict) or o.get("joint") is not None or o.get("effect")!="ADD":return False
    old,new=o["old"],o["new"]
    return ((o.get("direction")=="HEAD_EXTEND" and new[0]<old[0] and new[1]==old[1]) or
            (o.get("direction")=="TAIL_EXTEND" and new[0]==old[0] and new[1]>old[1])) and new[0]<new[1]
def overlap(a,b):return max(a[0],b[0])<min(a[1],b[1])
def conflicts(proposals):
    """No proposal order preference; reject both if their *resulting ranges* collide."""
    bad={}
    for i,a in enumerate(proposals):
        for b in proposals[i+1:]:
            if a["recording"]==b["recording"] and overlap(a["proposal"]["new"],b["proposal"]["new"]):
                bad.setdefault(a["item_id"],[]).append(b["item_id"])
                bad.setdefault(b["item_id"],[]).append(a["item_id"])
    return bad
def classify(original,proposal,ownership,direction):
    req(original in LABELS and proposal in LABELS and ownership in OWNERS,"Unknown review label")
    if original==CLEAN and proposal in DEFECTS:return "REGRESSION"
    if original in DEFECTS and proposal in DEFECTS and original!=proposal and original!="多个边界缺陷":return "REGRESSION_OR_NEW_DEFECT"
    if proposal!=CLEAN or original in {"无法判断","其他问题（非边界）"}:return "UNRESOLVED_SAFETY"
    if ownership in {"上一句发音","下一句发音","混合发音"}:return "UNRESOLVED_SAFETY"
    if original==CLEAN:return "PRESERVED_CLEAN" # unknown ownership is not a perceived boundary defect; disclose separately
    expected="首部截断" if direction=="HEAD_EXTEND" else "尾部截断"
    if original==expected and ownership=="当前句发音":return "CONFIRMED_IMPROVEMENT"
    return "UNRESOLVED_SAFETY"

def population(data,total,b,builder,recording):
    req(data.get("char_offset_unit")=="unicode_code_point","Missing unicode source offsets")
    subs=data["subtitles"];sentences=[s for g in data["segments"] for s in g["sentences"]]
    req(subs and sentences and len({s["index"] for s in subs})==len(subs),"Empty/duplicate official cues")
    req(all(type(s["index"]) is int and s["index"]>=0 for s in subs),"Invalid subtitle index")
    # Validate every official span, including non-selected neighbors.
    for s in subs:b.span(s,total)
    rows=[];counts=Counter()
    for sub in subs:
        ident={k:sub.get(k) for k in FIELDS}
        idx,a,z=(sub.get(k) for k in ("source_sentence_index","start_char","end_char"))
        if type(idx)is not int or not 0<=idx<len(sentences) or type(a)is not int or type(z)is not int:
            counts["NO_VALID_SOURCE_RANGE"]+=1;continue
        sentence=sentences[idx]
        if not isinstance(sentence.get("text"),str) or not 0<=a<z<=len(sentence["text"]):
            counts["NO_VALID_SOURCE_RANGE"]+=1;continue
        try:b.span(sentence,total)
        except (KeyError,TypeError,ValueError):
            counts["INVALID_SENTENCE_TIME"]+=1;continue
        start=min(sub["start_seconds"],sentence["start_seconds"]);end=max(sub["end_seconds"],sentence["end_seconds"])
        try:
            builder.build_window(target_start_time=start,target_end_time=end,repeat_start_time=start,repeat_end_time=end,total_audio_duration=total/RATE)
        except (ValueError,OverflowError) as err:
            msg="Frozen window builder refused the range: "+str(err)
            if msg!=b.WINDOW_BLOCK:counts["OTHER_WINDOW_BLOCK"]+=1;continue
        else:
            counts["NOT_HULL_BLOCKED"]+=1;continue
        counts["HULL_BLOCKED"]+=1
        try:p=b.plan_window(sub,sentence,total)
        except (KeyError,TypeError,ValueError) as err:
            p={"status":"MAPPING_BLOCKED","error":str(err),"automatic_action":"ABSTAIN"}
        rows.append({"recording":recording,"year":recording[:4],"identity":ident,"plan":p,
                     "old_blocker":msg,"item_id":f"R32A-{recording[:4]}-{sub['index']:04d}","automatic_action":"ABSTAIN"})
    return rows,dict(counts)

def summarize(run,review_path):
    ep=run/"round32a_evidence.json";kp=run/"review_key.json"
    e,k,r=map(load,(ep,kp,review_path))
    req(e["protocol"]==PROTOCOL and e["automatic_action"]=="ABSTAIN","Protocol mismatch")
    req(e["script_sha256"]==sha(__file__),"Script version mismatch")
    pp=run/"round32a_frozen_plan.json"
    req(sha(pp)==e["plan_sha256"],"Frozen plan digest mismatch")
    plan=load(pp)
    req(plan["protocol"]==PROTOCOL and plan["protected_inputs_sha256"]==e["protected_inputs_sha256"],"Frozen plan input mismatch")
    req(k["evidence_sha256"]==sha(ep) and r["review_key_sha256"]==sha(kp),"Evidence/key digest mismatch")
    req(r["schema"]=="round32a-blind-review-v1" and k["schema"]=="round32a-review-key-v1","Wrong review schema")
    req(e["protected_inputs_unchanged"] is True and e["model_load_count"]==1 and e["pcm_decode_count"]==3,"Engineering incomplete")
    req(all(Path(p).is_file() and sha(p)==h for p,h in e["protected_inputs_sha256"].items()),"Protected original changed")
    E={x["item_id"]:x for x in e["records"]};K={x["item_id"]:x for x in k["pairs"]};R={x["item_id"]:x for x in r["items"]}
    req(len(E)==len(e["records"])==N_PER*len(RECORDINGS) and len(K)==len(k["pairs"])==len(R)==len(r["items"]),"Missing/duplicate records")
    req(set(K)==set(R)=={x["item_id"] for x in E.values() if x["decision"]=="REVIEW_ONLY"},"Review selection mismatch")
    req(e["review_pair_count"]==len(K) and e["status_counts"]==dict(Counter(x["decision"] for x in E.values())),"Receipt count mismatch")
    req(len(plan["selected"])==len(E) and {x["item_id"] for x in plan["selected"]}==set(E),"Frozen sample differs")
    for name in RECORDINGS:
        pop=plan["population"][name]["blocked_population"]
        req([x["item_id"] for x in choose_sample(name,pop)]==plan["population"][name]["sample_ids"],"Sampling drift")
    for x in plan["selected"]:
        req(all(E[x["item_id"]].get(f)==v for f,v in x.items()),"Sample identity differs")
    req(not conflicts([{"recording":E[i]["recording"],"item_id":i,"proposal":E[i]["comparison"]["proposal"]} for i in K]),"Selected batch overlap")
    def check_clip(clip,expected=None,source_pcm=None):
        path=run/clip["file"]
        req(path.is_file() and path.resolve().parent==run.resolve() and sha(path)==clip["sha256"],"Clip missing/changed: "+str(path))
        with wave.open(str(path),"rb") as w:
            req((w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())==(1,2,RATE,"NONE"),"Review PCM format differs")
            req(w.getnframes()==clip["samples"][1]-clip["samples"][0],"Clip frame count differs")
            data=w.readframes(w.getnframes())
            req(hashlib.sha256(data).hexdigest()==clip["pcm16_sha256"],"Clip PCM hash mismatch")
        if source_pcm is not None:
            with wave.open(str(source_pcm),"rb") as w:
                w.setpos(clip["samples"][0])
                req(w.readframes(clip["samples"][1]-clip["samples"][0])==data,"Review clip differs from bound source PCM")
        if expected is not None:req(clip["samples"]==expected,"Unexpected clip range")
    audits=[]
    for item,v in R.items():
        a=K[item];x=E[item];sc=x["comparison"];o=sc["proposal"]
        req(extension_allowed(o) and a["direction"]==o["direction"] and a["joint"] is None,"Ineligible review")
        req(a["index"]==x["identity"]["index"] and a["year"]==x["year"],"Review cue identity differs")
        req(v["change"]==a["change"] and v["adjacent"]==a["adjacent"],"Change/context identity differs")
        source_pcm=Path(plan["population"][x["recording"]]["pcm_path"])
        req(e["protected_inputs_sha256"].get(str(source_pcm.resolve()))==plan["population"][x["recording"]]["pcm_sha256"],"Source PCM hash binding differs")
        ranking=sc["ranking"]
        req(ranking["action"]=="ABSTAIN" and ranking["ranking_status"]=="REVIEW_ONLY","Selection rank mismatch")
        q={z["candidate_id"]:z for z in ranking["candidates"]}
        for cid,expected in (("candidate_000",o["old"]),(ranking["review_candidate"],o["new"])):
            cand=q[cid];scores=cand["ctc_candidate_scores"]
            req([cand["start_sample"],cand["end_sample_exclusive"]]==expected and cand["ctc_status"]=="OK","Candidate identity differs")
            req(all(type(scores.get(t)) in (float,int) and math.isfinite(scores[t]) for t in ("logp_blank","logp_target","logp_double_target")),"Nonfinite CTC evidence")
        check_clip(v["change"],o["change_range"],source_pcm)
        adj={(q["side"],q["text"]):q["range"] for q in o["adjacent"]}
        req(len(adj)==len(v["adjacent"]),"Context count mismatch")
        for q in v["adjacent"]:check_clip(q["clip"],adj[(q["side"],q["text"])],source_pcm)
        roles={q["role"]:l for l,q in a["mapping"].items()}
        req(set(roles)=={"original","proposal"} and set(a["mapping"])=={"A","B"},"Invalid A/B mapping")
        for role,l in roles.items():
            req({"current":a["mapping"][l]["current"]}==v["sides"][l],"Review WAV identity mismatch")
            check_clip(v["sides"][l]["current"],o["old" if role=="original" else "new"],source_pcm)
        labels=v["labels"];old,new=labels[roles["original"]],labels[roles["proposal"]]
        outcome=classify(old,new,labels["ownership"],o["direction"])
        audits.append({"item_id":item,"recording":x["recording"],"direction":o["direction"],"original":old,"proposal":new,"ownership":labels["ownership"],"outcome":outcome,"note":labels.get("note")})
    n=len(audits);counts=Counter(x["outcome"] for x in audits)
    bad=counts["REGRESSION"]+counts["REGRESSION_OR_NEW_DEFECT"];uncertain=counts["UNRESOLVED_SAFETY"];good=counts["CONFIRMED_IMPROVEMENT"]
    independent={x["recording"] for x in audits if x["outcome"]=="CONFIRMED_IMPROVEMENT"}
    passed=n>=MIN_REVIEW and good>=MIN_IMPROVE and len(independent)>=MIN_RECORDINGS_WITH_IMPROVEMENT and bad==uncertain==0
    result={"schema":"round32a-acceptance-v1","protocol":PROTOCOL,"evidence_sha256":sha(ep),"key_sha256":sha(kp),"review_sha256":sha(review_path),
        "review_count":n,"outcome_counts":dict(counts),"recordings_with_improvement":sorted(independent),
        "ownership_unknown_count":sum(x["ownership"]=="无法判断" for x in audits),
        "observed_regression":bad,"unresolved_safety":uncertain,
        "zero_regression_one_sided_95_upper_iid_only":1-0.05**(1/n) if n and bad==0 else None,
        "status":"PASS_FOR_LIMITED_ROLLOUT_REVIEW" if passed else "STOP_NO_AUTO_ADMISSION",
        "automatic_action":"ABSTAIN","rows":audits}
    out=run/"round32a_acceptance.json";req(not out.exists(),"Acceptance receipt already exists; do not overwrite")
    dump(out,result);print(json.dumps({k:v for k,v in result.items() if k not in ("rows","protocol")},ensure_ascii=False),flush=True);print(out)
    return 0

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--helper-dir",type=Path,default=Path.home()/"Downloads",help="Original round31a + round31b scripts")
    ap.add_argument("--round31c-dir",type=Path,default=Path("experiments/round31c"))
    ap.add_argument("--measure",action="store_true")
    ap.add_argument("--summarize",type=Path,help="Prior run directory; no model or ffmpeg")
    ap.add_argument("--review",type=Path,help="Downloaded Round32A blind-review JSON")
    args=ap.parse_args()
    if args.summarize:
        req(args.review is not None and not args.measure,"Use --summarize RUN --review FILE")
        return summarize(args.summarize.resolve(),args.review)
    req(args.review is None,"--review needs --summarize")
    # Same routines already used by the accepted Round31B/C evidence.
    b=frozen_module(args.helper_dir/"round31b_window_coverage.py",R31B_SHA,"r31b")
    audit=b.audit_module(args.helper_dir/"round31a_defect_audit.py")
    c=frozen_module(args.round31c_dir/"round31c_one_sided_comparison.py",R31C_SHA,"r31c")
    from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver,LOCAL_WINDOW_EXPAND_MS,MAX_WINDOW_DURATION_MS
    from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader
    from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
    from jp_learning_platform.infrastructure import acoustic_shadow_features
    from jp_learning_platform.infrastructure.pipeline_cache import FFmpegAudioNormalizer
    code={key:sha(inspect.getfile(v)) for key,v in (("observer",AcousticShadowObserver),("pcm_reader",PcmEvidenceReader),("aligner",WhisperXAlignerAdapter),("feature_module",acoustic_shadow_features))}
    req(code==b.BASELINE_HASHES,"Production source drift; stop without edits")
    req((LOCAL_WINDOW_EXPAND_MS,MAX_WINDOW_DURATION_MS)==(500.0,3000.0),"Original window contract drift")
    root=Path.cwd();protected={};inputs={};used=set()
    def protect(p):
        req(p.is_file(),"Missing input: "+str(p));p=p.resolve();protected[str(p)]=sha(p);return protected[str(p)]
    for h in (args.helper_dir/"round31a_defect_audit.py",args.helper_dir/"round31b_window_coverage.py",args.round31c_dir/"round31c_one_sided_comparison.py",Path(__file__)):
        protect(h)
    for name in RECORDINGS:
        official=root/"output/jlpt-n2"/(name+".json");protect(official);data=load(official)
        req(isinstance(data.get("run_id"),str) and data["run_id"],"Missing official run ID")
        source=Path(data["source_path"])
        if not source.is_absolute():source=root/source
        req(source.resolve()==(root/"input/source"/(name+".mp3")).resolve(),"Official source binding differs: "+name)
        sd=protect(source);req(sd not in DEV_SOURCE_SHAS|used,"Repeated/development audio SHA");used.add(sd)
        srt=official.with_suffix(".srt")
        if srt.is_file():protect(srt)
        inputs[name]={"official":official,"source":source,"data":data,"sha":sd}
    if not args.measure:
        print("INPUT_AND_CODE_PREFLIGHT_PASS; no model, normalization or sampling performed. Use --measure once.");return 0
    parent=root/"reports/round32a_extension_holdout";parent.mkdir(parents=True,exist_ok=True);out=Path(tempfile.mkdtemp(prefix="run-",dir=parent))
    print("Report directory:",out,flush=True)
    observer=AcousticShadowObserver(report_directory=out,aligner=WhisperXAlignerAdapter(device="cpu",language_code="ja"),write_audio_previews=False)
    observer._provenance();observer.source_module_loader.ctc_candidate_competition()
    prov=observer.source_module_loader.provenance();req({k:v["sha256"] for k,v in prov.items()}==b.FROZEN_HASHES,"Frozen algorithms drift")
    builder=observer._frozen().acoustic_core().LocalWindowBuilder(sample_rate=RATE,expand_ms=LOCAL_WINDOW_EXPAND_MS,max_window_duration_ms=MAX_WINDOW_DURATION_MS)
    normalizer=FFmpegAudioNormalizer();population_info={};selected=[]
    for name,d in inputs.items():
        print("Normalize existing source once:",name,flush=True)
        folder=out/"normalized"/name;folder.mkdir(parents=True)
        pcm=Path(normalizer.normalize(d["source"],folder,d["sha"]))
        req(pcm.resolve().parent==folder.resolve() and pcm.is_file(),"Unbound normalized artifact")
        with wave.open(str(pcm),"rb") as w:
            req((w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())==(1,2,RATE,"NONE") and w.getnframes()>0,"Invalid normalized PCM")
            total=w.getnframes()
        pcm_sha=protect(pcm);d.update(pcm=pcm,total=total,pcm_sha=pcm_sha)
        pop,counts=population(d["data"],total,b,builder,name);sample=choose_sample(name,pop);selected.extend(sample)
        population_info[name]={"official_path":str(d["official"]),"official_sha256":sha(d["official"]),"source_path":str(d["source"]),"source_sha256":d["sha"],
             "pcm_path":str(pcm),"pcm_sha256":pcm_sha,"total_samples":total,"population_counts":counts,"blocked_population":pop,"sample_ids":[x["item_id"] for x in sample]}
        print(name,counts,"selected",len(sample),flush=True)
    req(len(selected)==N_PER*len(RECORDINGS) and len({x["item_id"] for x in selected})==len(selected),"Sampling count mismatch")
    common={"protocol":PROTOCOL,"script_sha256":sha(__file__),"code_sha256":code,"frozen_provenance":prov,"protected_inputs_sha256":protected,
            "normalizer_source_sha256":sha(inspect.getfile(FFmpegAudioNormalizer)),"normalization_count":3,"automatic_action":"ABSTAIN"}
    dump(out/"round32a_frozen_plan.json",dict(common,population=population_info,selected=selected))
    plan_sha=sha(out/"round32a_frozen_plan.json")
    # No inference or listening was used to choose any of the 60 rows.
    observer.ensure_model_loaded("Round32A frozen independent extension holdout");observer._ensure_ctc_state()
    req(observer._model_load.count==1 and observer._ctc_state,"CTC unavailable")
    cfg=observer._ctc_state["model"].config
    req(b.model_geometry(cfg)==(400,320) and str(getattr(cfg,"_name_or_path",""))==MODEL_NAME,"Model config drift")
    req(hashlib.sha256(json.dumps(observer._ctc_state["dictionary"],sort_keys=True,ensure_ascii=False).encode()).hexdigest()==DICTIONARY_SHA,"Dictionary drift")
    records=[];decode=0;generation=0;rank_calls=0;accepted=[]
    for name,d in inputs.items():
        reader=PcmEvidenceReader();req(reader.read(d["pcm"]) is not None,"PCM reader failure")
        ev=reader.evidence_for(d["pcm"])
        req(ev.sha256==d["pcm_sha"] and ev.sample_rate==RATE and ev.total_samples==d["total"],"PCM binding differs")
        for row in selected:
            if row["recording"]!=name:continue
            p=row["plan"];record=dict(row)
            if p["status"]!="WINDOW_READY":
                record.update(decision="NO_WINDOW",generation={"status":p["status"],"automatic_action":"ABSTAIN"})
            else:
                generation+=1
                ge=b.evidence(observer,reader,d["pcm"],p,None,False,(400,320));record["generation"]=ge
                if ge["status"]!="CANDIDATES_GENERATED_NOT_RANKED":record["decision"]="NO_CANDIDATES"
                else:
                    original_row=dict(row,evidence=ge)
                    plan=c.plan_row(original_row,d["data"]["subtitles"],d["total"]);record["comparison_plan"]=plan
                    rank_calls+=bool(plan["options"])
                    comp=c.score_once(observer,reader,d["pcm"],plan,original_row);record["comparison"]=comp
                    if comp["status"]!="PROPOSAL_REVIEW_ONLY":record["decision"]=comp["status"]
                    elif not extension_allowed(comp["proposal"]):record["decision"]="VETO_NOT_INDEPENDENT_EXTENSION"
                    else:
                        record["decision"]="ELIGIBLE_PENDING_BATCH";accepted.append({"recording":name,"item_id":row["item_id"],"proposal":comp["proposal"]})
            records.append(record)
            c.dump(out/"progress.json",{"status":"PARTIAL_NOT_FOR_ACCEPTANCE","records":records,"automatic_action":"ABSTAIN"})
            print(record["item_id"],record["decision"],flush=True)
        req(reader.decode_count==1,"Repeated PCM decode");decode+=reader.decode_count;del reader
    bad=conflicts(accepted);rows=[];keys=[]
    for x in records:
        if x["decision"]!="ELIGIBLE_PENDING_BATCH":continue
        if x["item_id"] in bad:
            x["decision"]="VETO_BATCH_OVERLAP";x["conflicts"]=bad[x["item_id"]];continue
        x["decision"]="REVIEW_ONLY";d=inputs[x["recording"]]
        row,key=c.export_pair(out,audit,d["pcm"],d["total"],x["comparison_plan"],x["comparison"]);rows.append(row);keys.append(key)
    req(len(records)==60 and generation<=60 and rank_calls<=60 and decode==3 and observer._model_load.count==1,"Resource contract violated")
    req(sha(out/"round32a_frozen_plan.json")==plan_sha and all(Path(p).is_file() and sha(p)==h for p,h in protected.items()),"Protected inputs changed")
    evidence=dict(common,plan_sha256=plan_sha,records=records,status_counts=dict(Counter(x["decision"] for x in records)),
                  model_load_count=1,pcm_decode_count=decode,generation_calls=generation,rank_calls=rank_calls,review_pair_count=len(rows),protected_inputs_unchanged=True)
    c.dump(out/"round32a_evidence.json",evidence)
    dump(out/"review_key.json",{"schema":"round32a-review-key-v1","evidence_sha256":sha(out/"round32a_evidence.json"),"pairs":keys})
    if rows:
        html=c.HTML.replace("Round 31C","Round 32A").replace("round31c-blind-review-v1","round32a-blind-review-v1").replace("round31c_blind_review_results.json","round32a_blind_review_results.json").replace("r31c-","r32a-")
        html=html.replace("__ROWS__",c.safe_json(rows)).replace("__PROOF__",c.safe_json(sha(out/"review_key.json")))
        (out/"review.html").write_text(html,encoding="utf-8");print("Open:",out/"review.html",flush=True)
    print("Final:",evidence["status_counts"],"pairs",len(rows),"evidence",out/"round32a_evidence.json",flush=True)
    if len(rows)<MIN_REVIEW:print("REVIEW_COUNT_BELOW_PREREGISTERED_MINIMUM; no additional sampling. Return evidence before deciding whether to listen.",flush=True)
    return 0
if __name__=="__main__":raise SystemExit(main())
