#!/usr/bin/env python3
"""Round 28D pilot audio preparation (not the acoustic candidate generator).
Run from project root. All variants are UNASSESSED; no historical label is
converted into an audio label. Outputs a self-contained offline review page.
"""
import argparse
import base64
import hashlib
import io
import json
import random
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 16000

def sha(b):
    return hashlib.sha256(b).hexdigest()

def sample(t):
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not np.isfinite(t):
        raise ValueError(f"Invalid time: {t!r}")
    return round(t * SR)

def decode(path):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                   "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"])
    pcm = np.frombuffer(raw, dtype="<f4")
    if not len(pcm) or not np.isfinite(pcm).all():
        raise ValueError(f"Empty/nonfinite PCM: {path}")
    return pcm

def wav_bytes(pcm):
    raw = (np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes()
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(raw)
    return b.getvalue()

def make_clip(pcm, lo, hi, output, rel):
    if not 0 <= lo < hi <= len(pcm):
        raise ValueError(f"Out of bounds: {rel}, {lo}:{hi}")
    b = wav_bytes(pcm[lo:hi])
    dest = output / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b)
    return dict(audio_path=rel, start_sample=lo, end_sample_exclusive=hi,
                frames=hi-lo, wav_sha256=sha(b),
                float32_pcm_sha256=sha(pcm[lo:hi].astype("<f4", copy=False).tobytes()))

def ranges(s, total):
    a,b,c,d,r = [sample(s[k]) for k in ("audio_start_seconds", "audio_end_seconds",
                   "left_sentence_start","left_sentence_end","right_sentence_start")]
    if not 0 <= a <= c < d <= b <= total or not a <= r < b:
        raise ValueError(f"Invalid context coordinates: {s['stable_id']}")
    # Predeclared stress variants, not inferred phonetic boundaries.
    variants = [("original",c,d),
                ("pad_120ms",max(a,c-1920),min(b,d+1920)),
                ("pad_350ms",max(a,c-5600),min(b,d+5600)),
                ("right_context_stress",max(a,c-5600),min(b,max(d+5600,r+4000)))]
    result = {}
    for name,lo,hi in variants:
        result.setdefault((lo,hi),[]).append(name)
    return a,b,result

HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>Round 28D 独立样本听音试验</title>
<style>
body{font:16px system-ui,sans-serif;max-width:900px;margin:28px auto;padding:0 14px;line-height:1.55;background:#fafafa;color:#222}
section,article{background:white;border:1px solid #ddd;border-radius:9px;padding:14px;margin:12px 0}
audio{width:100%;max-width:600px}label{display:block;margin:7px 0}select,button,textarea{font:inherit;padding:5px}textarea{width:95%}small{color:#555}button{cursor:pointer}#bar{position:sticky;top:0;background:#fafafa;padding:9px 0;z-index:1}
</style>
<h1>Round 28D：独立样本听音试验</h1>
<p>先听上下文，再判断每个匿名候选。完整性与额外语音分开；题号按实际发音判断。无法确定请选择“不确定”，不要猜测。候选不是算法修复结果。</p>
<div id="bar"><button id="export">导出验收 JSON</button> <span id="progress"></span> <span id="msg"></span></div>
<main id="main"></main><details><summary>备用导出（复制 JSON）</summary><textarea id="backup" rows="8" readonly></textarea></details>
<script>
const data=__DATA__;
const main=document.getElementById("main"), fields=[];
const storageKey="round28d-pilot-"+data.report_sha256;
let saved={};try{saved=JSON.parse(localStorage.getItem(storageKey)||"{}")}catch(e){}
function el(tag,parent,txt){const x=document.createElement(tag);if(txt!==undefined)x.textContent=txt;parent.appendChild(x);return x}
function audio(parent,clip){const a=el("audio",parent);a.controls=true;a.preload="none";a.src="data:audio/wav;base64,"+clip.audio_b64;return a}
function select(parent,key,title,opts){const l=el("label",parent,title+" ");const x=el("select",l);for(const [v,t] of opts){const o=el("option",x,t);o.value=v}x.value=saved[key]||"";fields.push({key,x,required:true});return x}
function note(parent,key){const x=el("textarea",parent);x.rows=2;x.placeholder="备注（可选）";x.value=saved[key]||"";fields.push({key,x,required:false});return x}
const completeness=[["","请选择"],["complete","完整"],["truncated_start","首部截断"],["truncated_end","尾部截断"],["truncated_both","首尾截断"],["no_target","没有目标发音"],["uncertain","不确定"]];
const extra=[["","请选择"],["no","无"],["yes","有"],["uncertain","不确定"]];
const occurrence=[["","请选择"],["0","0 次"],["1","1 次"],["2_plus","2 次或更多"],["uncertain","不确定"]];
const records=[];
for(const s of data.samples){
 const section=el("section",main);el("h2",section,"样本 "+s.sample_id+" · "+s.target_text);
 el("p",section,"上下文：先听完整片段，再听下方候选。");audio(section,s.context);
 el("small",section,"原始左侧文本："+s.left_text+" ｜ 原始右侧文本："+s.right_text);
 if(s.role==="context_control"){
   el("p",section,"此样本只验证分句控制，不作为独立恢复的正例。");
   const key=s.stable_id+"|control";
   records.push({s,control:select(section,key,"分句判断",[["","请选择"],["keep","保留边界"],["merge","合并"],["resegment","重新分句"],["uncertain","不确定"]]),notes:note(section,key+"|notes")});
 }else{
   for(const c of s.candidates){
     const art=el("article",section);el("h3",art,c.review_id);audio(art,c);
     const key=s.stable_id+"|"+c.review_id;
     records.push({s,c,completeness:select(art,key+"|complete","目标发音完整性",completeness),
       extra:select(art,key+"|extra","额外语音",extra),
       occurrence:select(art,key+"|count","目标发音次数",occurrence),notes:note(art,key+"|notes")});
   }
 }
}
function state(){return Object.fromEntries(fields.map(f=>[f.key,f.x.value]))}
function progress(){const n=fields.filter(f=>f.required).length,k=fields.filter(f=>f.required&&f.x.value).length;document.getElementById("progress").textContent=`已填写 ${k}/${n} 个必填项`;try{localStorage.setItem(storageKey,JSON.stringify(state()))}catch(e){}}
for(const f of fields)f.x.addEventListener("input",progress);
progress();
document.getElementById("export").onclick=()=>{
 if(fields.some(f=>f.required&&!f.x.value)){document.getElementById("msg").textContent="请完成必填项（不确定可选）";return}
 const rows=records.map(r=>r.control?{sample_id:r.s.sample_id,stable_id:r.s.stable_id,role:r.s.role,context_wav_sha256:r.s.context.wav_sha256,boundary_decision:r.control.value,notes:r.notes.value}:
 {sample_id:r.s.sample_id,stable_id:r.s.stable_id,review_id:r.c.review_id,wav_sha256:r.c.wav_sha256,start_sample:r.c.start_sample,end_sample_exclusive:r.c.end_sample_exclusive,span_completeness:r.completeness.value,extra_speech:r.extra.value,target_occurrence:r.occurrence.value,notes:r.notes.value});
 const out=JSON.stringify({schema:"round28d_pilot_audio_review_v1",pilot_report_sha256:data.report_sha256,reviewed_at:new Date().toISOString(),records:rows},null,2);
 document.getElementById("backup").value=out;
 const u=URL.createObjectURL(new Blob([out],{type:"application/json"})),a=document.createElement("a");a.href=u;a.download="round28d_pilot_review.json";document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);document.getElementById("msg").textContent="已生成 JSON（也可在页面底部复制）";
};
</script></html>"""

def prepare(pool_file, root, output):
    pool_bytes=pool_file.read_bytes()
    pool=json.loads(pool_bytes)
    if pool.get("schema")!="round28c_annotated_context_pool_v1":
        raise ValueError("Unexpected pool schema")
    ids=pool["priority_audio_review_ids"]
    all_samples={s["sample_id"]:s for s in pool["samples"]}
    if len(all_samples)!=len(pool["samples"]) or len(set(ids))!=len(ids):
        raise ValueError("Duplicate sample IDs")
    selected=[all_samples[i] for i in ids]
    if len({s["stable_id"] for s in selected})!=len(selected):
        raise ValueError("Duplicate stable IDs")
    if any(s["recording"] in pool["excluded_recordings"] for s in selected):
        raise ValueError("Prior development recording found in pilot")
    paths={}
    for s in selected:
        p=(root / s["source_path_to_verify"]).resolve()
        if not p.is_relative_to(root.resolve()) or not p.is_file():
            raise ValueError(f"Missing/outside source path: {p}")
        paths.setdefault(p,[]).append(s)
    output.mkdir(parents=True,exist_ok=False)
    report=dict(schema="round28d_pilot_audio_v1",scope="exploratory fixed-span stress probes, not acoustic generator or holdout",
                pool_sha256=sha(pool_bytes),sample_rate=SR,recordings=[],samples=[])
    for p,group in paths.items():
        source_hash=sha(p.read_bytes())
        pcm=decode(p)
        if sha(p.read_bytes())!=source_hash:
            raise ValueError(f"Source changed: {p}")
        report["recordings"].append(dict(path=str(p),current_source_sha256=source_hash,
                 full_pcm_sha256=sha(pcm.tobytes()),total_samples=len(pcm)))
        for s in group:
            a,b,rs=ranges(s,len(pcm))
            ident=f"{s['sample_id']:03d}"
            role="context_control" if s["context_annotation"]["boundary_decision"]=="merge" else "target_audio_pilot"
            item=dict(sample_id=s["sample_id"],stable_id=s["stable_id"],recording=s["recording"],
                      source_audio=str(p),current_source_sha256=source_hash,role=role,
                      target_text=s["left_text"],left_text=s["left_text"],right_text=s["right_text"],
                      context=make_clip(pcm,a,b,output,f"{ident}/context.wav"),candidates=[])
            if role!="context_control":
                pairs=list(rs.items())
                random.Random(int(sha(s["stable_id"].encode())[:16],16)).shuffle(pairs)
                for i,((lo,hi),variants) in enumerate(pairs,1):
                    c=make_clip(pcm,lo,hi,output,f"{ident}/probe_{i:02d}.wav")
                    c.update(review_id=f"probe_{i:02d}",variant_sources=variants,label_status="UNASSESSED")
                    item["candidates"].append(c)
            report["samples"].append(item)
    report["samples"].sort(key=lambda s:ids.index(s["sample_id"]))
    report["candidate_count"]=sum(len(s["candidates"]) for s in report["samples"])
    report_bytes=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8")
    (output/"pilot_report.json").write_bytes(report_bytes)
    # Embed exact WAV bytes (no network or local-file access required by browser).
    ui=json.loads(report_bytes)
    ui["report_sha256"]=sha(report_bytes)
    for s in ui["samples"]:
        for c in [s["context"],*s["candidates"]]:
            c.pop("variant_sources",None)
            data=(output/c["audio_path"]).read_bytes()
            if sha(data)!=c["wav_sha256"]: raise ValueError("WAV changed")
            c["audio_b64"]=base64.b64encode(data).decode("ascii")
    payload=json.dumps(ui,ensure_ascii=False,allow_nan=False).replace("<","\\u003c").replace("\u2028","\\u2028").replace("\u2029","\\u2029")
    (output/"pilot_review.html").write_text(HTML.replace("__DATA__",payload),encoding="utf-8")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pool",type=Path,required=True)
    p.add_argument("--root",type=Path,default=Path.cwd())
    p.add_argument("--output-dir",type=Path,required=True)
    args=p.parse_args()
    r=prepare(args.pool,args.root,args.output_dir)
    print(f"{len(r['samples'])} contexts; {r['candidate_count']} unassessed probes; {len(r['recordings'])} source recordings")
    print("Report:",args.output_dir/"pilot_report.json")
    print("Review:",args.output_dir/"pilot_review.html")
if __name__=="__main__":
    main()
