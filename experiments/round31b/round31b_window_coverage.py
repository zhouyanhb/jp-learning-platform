#!/usr/bin/env python3
"""Round 31B: bounded-window coverage experiment, never a repair decision.

Run from jp-learning-platform root. Reuse verified Round 31A script and existing PCM.
Default preflight: no inference. --measure: 30 frozen BLOCKED + 6 replay controls;
one CTC model load, one PCM read/recording, no ranker or production changes.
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
import time

RATE = 16_000
CONTEXT = 8_000               # existing 500 ms context, not a decision threshold
CAP = 12 * RATE               # maximum experimental inference duration, incl context
MIN_ANCHOR_CHAINS = 20         # engineering feasibility, not a repair criterion
MIN_WITH_CANDIDATES = 15
AUDIT_SHA = "24d6b47185a72120599100e815708057aedd8f9bb1f26ea86e52e1f978193537"
PLAN_SHA = "c0f3ab26744ecca016f73c2072582788a36004d67bbd4114f95fe44b9153c0e4"
BASELINE_HASHES = {
    "observer": "c13b08231a9d3307b4a6bdf2c5397bbaa155be6e903144d55e2417e6e83bf05f",
    "pcm_reader": "6207df7b72dc648a85acd2a2d84d41bd4ce88e2ffce6b9e0025b7a8f2378bc1a",
    "aligner": "b26d33bcd12c1eeccd1738eb87526656d8e2a4fc462cdc8bf489989257a7bba8",
    "feature_module": "52fb8ecd21f7be11dd252c61ee7722249177818460c7c30616ecf05949063792",
}
FROZEN_HASHES = {
    "acoustic_core": "f230bd89e1ac3611f2059547482e2a7a4d2663a1863cfc0ba84103883c3624d5",
    "ctc_core": "3c07d279f31c085bef78a14956facd9d5007bf8dc508700dd73a227a4d9805bf",
    "shadow_ranker": "4b83491bacbcec695ea5acaef1e787f9003005bdfa8d615cf436152de9ba4e03",
    "ctc_candidate_competition": "8cec359e4c195c3cf2d056b48c87351ad603a494fe40f73ad16a009aade8dc83",
}
WINDOW_BLOCK = "Frozen window builder refused the range: Original target hull exceeds maximum allowed window"
# First 2 with nonempty frozen anchors & candidates in each recording, in frozen
# sample presentation order. Test controls only. No human labels used.
CONTROL_IDS = ("R31A-004", "R31A-019", "R31A-016", "R31A-018", "R31A-002", "R31A-006")
PROTOCOL = {"rate": RATE, "context_samples_per_side": CONTEXT, "cap_samples": CAP,
            "sample_plan_sha256": PLAN_SHA, "blocked_sample_count": 30,
            "control_ids": list(CONTROL_IDS), "automatic_action": "ABSTAIN",
            "min_blocked_complete_anchor_chains": MIN_ANCHOR_CHAINS,
            "min_blocked_with_candidates": MIN_WITH_CANDIDATES,
            "no_manual_labels_in_planning_or_measurement": True,
            "selection": "All frozen Round 31A BLOCKED sampled cues, and six pre-specified analyzed replay controls; no substitution.",
            "stop": "One preflight, then at most 36 generation calls. No threshold search, no ranking, no extra samples.",
            "success": "Engineering feasibility only: >=20/30 complete anchor chains, >=15/30 with generated candidates, all six controls exactly replay coordinates and candidate ranges, no measurement errors or input changes. No safety claim."}


def req(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def span(obj, total, allow_empty=False):
    start, end = (obj[k] for k in ("start_seconds", "end_seconds"))
    req(finite(start) and finite(end) and 0 <= start <= end, "Invalid input time")
    a, b = round(start * RATE), round(end * RATE)
    req(0 <= a <= b <= total and (allow_empty or a < b), "Invalid input sample range")
    return a, b


def hull(a, b):
    return min(a[0], b[0]), max(a[1], b[1])


def contains(a, b):
    return a[0] <= b[0] <= b[1] <= a[1]


def blocked_by_hull(record):
    return record.get("status") == "BLOCKED" and record.get("trigger_reason") == "LOCAL_WINDOW_BLOCKED" and record.get("message") == WINDOW_BLOCK


def source_slice(sub, sentence, total):
    """Use source offsets exactly, not display text or estimated character times."""
    text = sentence["text"]
    a, b = sub["start_char"], sub["end_char"]
    req(isinstance(text, str) and type(a) is int and type(b) is int and 0 <= a < b <= len(text), "INVALID_SOURCE_CHAR_RANGE")
    target = text[a:b]
    req(target.strip(), "EMPTY_TARGET_TEXT")
    st = span(sentence, total)
    if a == 0 and b == len(text):
        return target, st, "FULL_SOURCE_SENTENCE"
    # Strict concatenation and monotone source timestamps: no interpolation.
    words = sentence.get("words")
    if not isinstance(words, list) or not words or not all(isinstance(w, dict) and isinstance(w.get("text"), str) and w["text"] for w in words) or "".join(w["text"] for w in words) != text:
        return target, st, "FULL_SENTENCE_FALLBACK_UNVERIFIED_WORD_MAPPING"
    pos = 0
    ranges = []
    prev = (st[0], st[0])
    for w in words:
        try:
            ts = span(w, total, allow_empty=True)
        except (KeyError, TypeError, ValueError):
            return target, st, "FULL_SENTENCE_FALLBACK_INVALID_WORD_TIME"
        if not contains(st, ts) or ts[0] < prev[0] or ts[1] < prev[1]:
            return target, st, "FULL_SENTENCE_FALLBACK_NONMONOTONE_OR_OUTSIDE_WORD_TIME"
        nxt = pos + len(w["text"])
        if pos < b and a < nxt:
            ranges.append(ts)  # complete overlapping word, even if target cuts within it
        prev = ts
        pos = nxt
    if not ranges or ranges[0][0] >= ranges[-1][1]:
        return target, st, "FULL_SENTENCE_FALLBACK_EMPTY_WORD_SUPPORT"
    return target, (ranges[0][0], ranges[-1][1]), "EXACT_SOURCE_WORD_HULL"


def plan_window(sub, sentence, total):
    """For the old blocked path only. Complete target hull + 500ms each side."""
    original = span(sub, total)
    target, support, mode = source_slice(sub, sentence, total)
    old_hull = hull(original, span(sentence, total))
    th = hull(original, support)
    win = max(0, th[0] - CONTEXT), min(total, th[1] + CONTEXT)
    status = "WINDOW_READY" if win[1] - win[0] <= CAP else "RESOURCE_CAP_BLOCKED"
    return {"status": status, "original_range_samples": list(original), "source_sentence_range_samples": list(span(sentence,total)),
            "old_target_hull_samples": list(old_hull), "source_target_hull_samples": list(support),
            "required_target_hull_samples": list(th), "window_range_samples": list(win),
            "window_duration_samples": win[1]-win[0], "source_mapping": mode, "target_text": target,
            "display_matches_source_slice": sub["text"] == target,
            "context_before_target_samples": th[0] - win[0], "context_after_target_samples": win[1] - th[1],
            "automatic_action": "ABSTAIN"}


def plan_record(record, sub, sentences, total):
    req(all(record["identity"][k] == sub[k] for k in ("index","text","source_sentence_index","start_char","end_char")), "Official identity mismatch")
    si = sub["source_sentence_index"]
    req(type(si) is int and 0 <= si < len(sentences), "Source index mismatch")
    req(span(record["subtitle_time_range"], total) == span(sub, total), "Official range mismatch")
    return plan_window(sub, sentences[si], total)


def audit_module(path):
    path = path.expanduser().resolve()
    req(path.is_file() and sha(path) == AUDIT_SHA, "Round31A script missing or SHA differs; use original frozen script via --audit-script")
    spec = importlib.util.spec_from_file_location("r31a_frozen", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    req(module.PLAN_SHA == PLAN_SHA, "Round31A selection drift")
    return module


def control_window(record, sub, sentences, total):
    p = plan_record(record, sub, sentences, total)
    req(record["source_sentence"]["target_text"] == p["target_text"], "Control target mismatch")
    w = record["window"]
    win = [w["start_sample"], w["end_sample_exclusive"]]
    req(all(type(x) is int for x in win) and 0 <= win[0]<win[1]<=total and win[1]-win[0]<=CAP
        and contains(win,p["original_range_samples"]), "Control window mismatch")
    p.update(status="WINDOW_READY", window_range_samples=win,window_duration_samples=win[1]-win[0],
             source_mapping="FROZEN_CONTROL_WINDOW",context_before_target_samples=None,context_after_target_samples=None)
    return p


def all_plans(report, official, total):
    """All population records: only original hull BLOCKED rows are eligible."""
    sentences = [s for seg in official["segments"] for s in seg["sentences"]]
    bysub = {s["index"]: s for s in official["subtitles"]}
    rows = []
    for r in report["subtitles"]:
        if not blocked_by_hull(r):
            continue
        item = {"identity": r["identity"], "baseline_status": r["status"]}
        try:
            item.update(plan_record(r, bysub[r["identity"]["index"]], sentences, total))
        except (KeyError, TypeError, ValueError) as e:
            item.update(status="MAPPING_BLOCKED", error=str(e),automatic_action="ABSTAIN")
        rows.append(item)
    return rows, sentences, bysub


def plan_stats(rows):
    durations = [x["window_duration_samples"] for x in rows if x.get("status")=="WINDOW_READY"]
    return {"total":len(rows),"status_counts":dict(Counter(r["status"] for r in rows)),
            "mapping_counts":dict(Counter(r.get("source_mapping","UNAVAILABLE") for r in rows)),
            "ready_max_window_seconds":max(durations)/RATE if durations else None,
            "ready_total_window_seconds":sum(durations)/RATE,
            "ready_le_3_seconds":sum(x<=3*RATE for x in durations),
            "ready_over_3_seconds":sum(x>3*RATE for x in durations)}


def model_geometry(config):
    kernels, strides = config.conv_kernel, config.conv_stride
    req(len(kernels)==len(strides)>0, "Invalid convolution config")
    width, hop = 1, 1
    for k,s in zip(kernels,strides):
        req(type(k) is int and type(s) is int and k>0 and s>0, "Invalid convolution geometry")
        width += (k-1)*hop
        hop *= s
    req((width,hop)==(400,320), "Frozen anchor frame geometry drift")
    return width,hop


def validate_anchor_chain(anchors, tokens, dictionary, win, geometry):
    width,hop=geometry
    req(len(anchors)==len(tokens)>0, "Incomplete target anchor chain")
    supports=[]
    for i,(a,t) in enumerate(zip(anchors,tokens)):
        f,p,q = a["frame"],a["global_sample"],a["probability"]
        req(a["target_index"]==i and a["token"]==t and a["token_id"]==dictionary[t] and
            type(f) is int and f>=0 and type(p) is int and p==win[0]+f*hop and
            finite(q) and 0<=q<=1 and contains(win,(p,p+width)),
            "Anchor identity/coordinate mismatch")
        supports.append((p,p+width))
    req(all(a[0]<b[0] for a,b in zip(supports,supports[1:])), "Nonmonotone anchor support")
    return supports


def evidence(observer, reader, pcm, plan, old, control, geometry):
    import numpy as np
    win = plan["window_range_samples"]
    orig = plan["original_range_samples"]
    window = reader.window(pcm,start_sample=win[0],end_sample_exclusive=win[1])
    req(window is not None and [window.global_start_sample,window.global_end_sample_exclusive]==win,"Window not exact")
    window_hash = reader.window_sha256(window)
    if control:
        req(old["window_sha256"] == window_hash,"Control input bytes differ")
    # True frozen extraction & generator. No ranker, no score placeholders.
    result = observer._generate_candidates(acoustic_core=observer._frozen().acoustic_core(),
        window=window,sample_rate=RATE,text=plan["target_text"])
    basis = result["generation_basis"]
    anchors = basis.get("anchor_samples",[])
    out={"status":"ANCHORS_UNAVAILABLE","window_sha256":window_hash,
         "anchor_source":basis.get("anchor_source"),"generator_reason":basis.get("generator_reason"),
         "generator_error":basis.get("generator_error"),"region_error":basis.get("region_error"),
         "region_count":basis.get("region_count"),"anchors":anchors,"candidates":[],"automatic_action":"ABSTAIN"}
    state=observer._ctc_state
    tokens,unmapped=observer._map_target_tokens(text=plan["target_text"],dictionary=state["dictionary"],blank_id=state["blank_id"])
    out["target_tokens"]=tokens
    out["unmapped_characters"]=unmapped
    # Raw edge probes are descriptive, with full coverage required (no padding).
    n=1280
    probes={}
    for name,a,b in (("head_before",orig[0]-n,orig[0]),("head_inside",orig[0],orig[0]+n),
                     ("tail_inside",orig[1]-n,orig[1]),("tail_after",orig[1],orig[1]+n)):
        valid=contains(win,(a,b)) and ("inside" not in name or contains(orig,(a,b)))
        probes[name]={"range_samples":[a,b],"rms":float(np.sqrt(np.mean(window.samples[a-win[0]:b-win[0]].astype(np.float64)**2))) if valid else None}
    out["boundary_rms_80ms"]=probes
    if not anchors or unmapped:
        if control:out["control_replay_match"]=False
        return out
    req(basis["anchor_source"]=="CTC_VITERBI","Unexpected anchor source")
    support=validate_anchor_chain(anchors,tokens,state["dictionary"],win,geometry)
    # Convolution receptive input support is not a phoneme interval.
    out.update(status="ANCHORS_MEASURED",min_anchor_probability=min(a["probability"] for a in anchors),
               first_support_samples=list(support[0]),last_support_samples=list(support[-1]),
               first_support_start_minus_original_start_samples=support[0][0]-orig[0],
               last_support_end_minus_original_end_samples=support[-1][1]-orig[1],
               outside_original_support_count=sum(not contains(orig,s) for s in support))
    for c in result["candidates"]:
        a,b=c["start_sample"],c["end_sample_exclusive"]
        req(type(a) is int and type(b) is int and a<b and contains(win,(a,b)),"Candidate coordinate mismatch")
        samples=window.samples[a-win[0]:b-win[0]]
        x={"range_samples":[a,b],"pcm_float32_sha256":hashlib.sha256(samples.astype("<f4",copy=False).tobytes()).hexdigest(),
           "generation_method":c.get("generation_method"),"source_threshold":c.get("source_threshold"),
           "contains_all_anchor_supports":all(contains((a,b),s) for s in support)}
        for k in ("touches_window_edge","anchor_coverage_risk","adjacent_region_risk"):
            req(type(c.get(k)) is bool,"Missing candidate risk flag")
            x[k]=c[k]
        out["candidates"].append(x)
    req(len(out["candidates"])==len(result["candidates"]),"Candidate loss")
    if out["candidates"]:
        out["status"]="CANDIDATES_GENERATED_NOT_RANKED"
    if control:
        def identity(a):return [(x["target_index"],x["token"],x["token_id"],x["frame"],x["global_sample"]) for x in a]
        def ranges(cs):return sorted((c["start_sample"],c["end_sample_exclusive"]) for c in cs)
        out["control_anchor_identity_match"]=identity(anchors)==identity(old["generation_basis"]["anchor_samples"])
        out["control_candidate_ranges_match"]=sorted(tuple(c["range_samples"]) for c in out["candidates"])==ranges(old["candidates"])
        out["control_replay_match"]=out["control_anchor_identity_match"] and out["control_candidate_ranges_match"]
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-script",type=Path,default=Path(__file__).with_name("round31a_defect_audit.py"))
    parser.add_argument("--measure",action="store_true",help="Run only the frozen 36-cue experiment; default no inference")
    for y in ("2025","2024","2023"):parser.add_argument("--pcm-"+y,type=Path)
    args=parser.parse_args()
    audit=audit_module(args.audit_script)
    root=Path.cwd()
    population={}; selected=[]; inputs={}; protected={}
    for y in ("2025","2024","2023"):
        print(f"Validate frozen {y} files and plan windows",flush=True)
        d=audit.validate_recording(root,y,getattr(args,"pcm_"+y))
        inputs[y]=d
        for field in ("report","official","source","pcm"):
            path=d[field];actual_sha=sha(path)
            expected=d["info"][{"report":"report_sha256","official":"official_sha256","source":"source_sha256","pcm":"pcm_sha256"}[field]]
            req(actual_sha==expected,"Input changed during preflight")
            protected[str(path)]=actual_sha
        srt=d["official"].with_suffix(".srt")
        if srt.exists():protected[str(srt)]=sha(srt)
        report,official=load(d["report"]),load(d["official"])
        req(official.get("char_offset_unit")=="unicode_code_point","Invalid char offset unit")
        req({k:v["sha256"] for k,v in report["frozen_sources"].items()}=={k:v for k,v in FROZEN_HASHES.items() if k!="ctc_candidate_competition"},"Frozen report provenance drift")
        total=d["info"]["total_samples"]
        rows,sentences,submap=all_plans(report,official,total)
        population[y]={"summary":plan_stats(rows),"records":rows}
        byidx={r["identity"]["index"]:r for r in rows}
        byold={r["identity"]["index"]:r for r in report["subtitles"]}
        for item in audit.PLAN["sample"]:
            if item["year"]!=y:continue
            idx=item["identity"]["index"];old=byold[idx]
            if item["stratum"].endswith("-BLOCKED"):
                req(blocked_by_hull(old) and idx in byidx,"Frozen blocked sample mismatch")
                p=byidx[idx];control=False
            elif item["item_id"] in CONTROL_IDS:
                req(old["status"]=="ANALYZED" and old["generation_basis"]["anchor_samples"] and old["candidates"],"Frozen control mismatch")
                p=control_window(old,submap[idx],sentences,total);control=True
            else:continue
            selected.append((item,p,old,control))
    req(sum(not x[3] for x in selected)==30 and sum(x[3] for x in selected)==6 and {x[0]["item_id"] for x in selected if x[3]}==set(CONTROL_IDS),"Frozen sample count mismatch")
    req(sum(x["summary"]["total"] for x in population.values())==852,"Population blocker count differs")
    parent=root/"reports"/"round31b_window_coverage";parent.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix="run-",dir=parent))
    def unchanged():
        req(all(Path(p).is_file() and sha(p)==h for p,h in protected.items()),"Protected source/output changed")
    common={"schema":"round31b-window-coverage-v1","protocol":PROTOCOL,"script_sha256":sha(__file__),
            "audit_script_sha256":AUDIT_SHA,"inputs_sha256":protected,"population_plan":population,
            "selected":[{"item_id":it["item_id"],"year":it["year"],"control":c,"plan":p} for it,p,old,c in selected],
            "automatic_action":"ABSTAIN"}
    unchanged()
    dump(out/"window_preflight.json",dict(common,mode="PREFLIGHT_NO_INFERENCE",protected_inputs_unchanged=True))
    for y,x in population.items():print(y,x["summary"],flush=True)
    print("Preflight:",out/"window_preflight.json",flush=True)
    if not args.measure:return 0
    # Check exact previously executed code identity, no migration or monkey patch.
    from jp_learning_platform.infrastructure.acoustic_shadow_observer import AcousticShadowObserver
    from jp_learning_platform.infrastructure.acoustic_shadow_pcm import PcmEvidenceReader
    from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
    from jp_learning_platform.infrastructure import acoustic_shadow_features
    code={k:sha(inspect.getfile(v)) for k,v in (("observer",AcousticShadowObserver),("pcm_reader",PcmEvidenceReader),("aligner",WhisperXAlignerAdapter),("feature_module",acoustic_shadow_features))}
    req(code==BASELINE_HASHES,"Current source differs from frozen Round30H; do not override, report hashes: "+str(code))
    observer=AcousticShadowObserver(report_directory=out,aligner=WhisperXAlignerAdapter(device="cpu",language_code="ja"),write_audio_previews=False)
    observer._provenance();observer.source_module_loader.ctc_candidate_competition()
    provenance=observer.source_module_loader.provenance()
    req({k:v["sha256"] for k,v in provenance.items()}==FROZEN_HASHES,"Frozen algorithm drift")
    observer.ensure_model_loaded("Round 31B bounded source-window coverage only")
    observer._ensure_ctc_state()
    req(observer._model_load.count==1 and observer._ctc_state,"CTC model unavailable")
    geo=model_geometry(observer._ctc_state["model"].config)
    dictionary=observer._ctc_state["dictionary"]
    reader=PcmEvidenceReader()
    results=[];calls=0
    # Read one recording at a time; release PCM cache via new reader for each.
    decode_total=0
    for y in ("2025","2024","2023"):
        reader=PcmEvidenceReader()
        pcm=inputs[y]["pcm"]
        req(reader.read(pcm) is not None,"Existing PCM unavailable")
        ev=reader.evidence_for(pcm)
        req(ev.sha256==inputs[y]["info"]["pcm_sha256"] and ev.sample_rate==RATE and ev.total_samples==inputs[y]["info"]["total_samples"],"PCM identity mismatch")
        for item,p,old,control in selected:
            if item["year"]!=y:continue
            row={"item_id":item["item_id"],"year":y,"control":control,"identity":item["identity"],
                 "plan":p,"automatic_action":"ABSTAIN"}
            start=time.monotonic()
            if p["status"]!="WINDOW_READY":
                row["evidence"]={"status":p["status"],"automatic_action":"ABSTAIN"}
            else:
                calls+=1
                try:row["evidence"]=evidence(observer,reader,pcm,p,old,control,geo)
                except Exception as e:
                    row["evidence"]={"status":"MEASUREMENT_ERROR","error":f"{type(e).__name__}: {e}","automatic_action":"ABSTAIN"}
            row["elapsed_seconds"]=round(time.monotonic()-start,3);results.append(row)
            print(item["item_id"],"CONTROL" if control else "BLOCKED_FALLBACK",row["evidence"]["status"],row["elapsed_seconds"],flush=True)
        req(reader.decode_count==1,"PCM repeated decode")
        decode_total+=reader.decode_count
        del reader
    req(calls<=36 and len(results)==36 and observer._model_load.count==1 and decode_total==3,"Run resource contract failed")
    unchanged()
    sections={k:dict(Counter(r["evidence"]["status"] for r in results if r["control"]==v)) for k,v in (("blocked_sample",False),("controls",True))}
    control_matches=sum(r["evidence"].get("control_replay_match") is True for r in results if r["control"])
    chain_count=sum(r["evidence"]["status"] in ("ANCHORS_MEASURED","CANDIDATES_GENERATED_NOT_RANKED") for r in results if not r["control"])
    candidate_count=sum(r["evidence"]["status"]=="CANDIDATES_GENERATED_NOT_RANKED" for r in results if not r["control"])
    errors=sum(r["evidence"]["status"]=="MEASUREMENT_ERROR" for r in results)
    met=control_matches==6 and errors==0 and chain_count>=MIN_ANCHOR_CHAINS and candidate_count>=MIN_WITH_CANDIDATES
    receipt={"schema":common["schema"],"mode":"REAL_CTC_GENERATION_ONLY","protocol":PROTOCOL,"script_sha256":sha(__file__),
             "preflight_sha256":sha(out/"window_preflight.json"),"inputs_sha256":protected,"protected_inputs_unchanged":True,
             "code_sha256":code,"frozen_provenance":provenance,"model_load_count":observer._model_load.count,
             "pcm_decode_count":decode_total,"generation_call_count":calls,"geometry":{"width":geo[0],"hop":geo[1]},
             "dictionary_sha256":hashlib.sha256(json.dumps(dictionary,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
             "status_counts":sections,"controls_exact_replay_count":control_matches,"measurement_error_count":errors,
             "blocked_complete_anchor_chain_count":chain_count,"blocked_with_candidates_count":candidate_count,
             "model_config_name_or_path":str(getattr(observer._ctc_state["model"].config,"_name_or_path","")),
             "records":results,"automatic_action":"ABSTAIN",
             "engineering_status":"COVERAGE_TARGET_MET_DIAGNOSTIC_ONLY" if met else "ENGINEERING_TARGET_NOT_MET",
             "limitations":["Anchor chain is forced alignment, not proof of completeness or ownership.","Candidates generated, never ranked or proposed for repair.","Raw RMS probes are measurements, not thresholds.","Sample is development data, not independent deployment acceptance."]}
    dump(out/"round31b_window_evidence.json",receipt)
    print("Evidence:",out/"round31b_window_evidence.json",flush=True)
    print(sections,"controls exact",control_matches,"errors",errors,flush=True)
    return 0 if met else 1


if __name__=="__main__":
    try:sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        print("ROUND31B_BLOCKED:",error,file=sys.stderr);sys.exit(1)
