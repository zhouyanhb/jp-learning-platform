import importlib.util, json, pathlib, unittest, os
import numpy as np
from types import SimpleNamespace as NS
P=pathlib.Path(__file__).resolve().parent
CODE=P if (P/"round31b_window_coverage.py").exists() else P.parent/"deliverables"
FIXTURES=pathlib.Path(os.environ.get("ROUND31B_FIXTURE_DIR", str(CODE.parent/"upload")))
spec=importlib.util.spec_from_file_location("m",CODE/"round31b_window_coverage.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def t(text,start,end,**kw):return {"text":text,"start_seconds":start,"end_seconds":end,**kw}
class TestWindow(unittest.TestCase):
 def test_partial_exact(self):
  s=t("甲乙丙",1,9,words=[t("甲",1,2),t("乙",2,3),t("丙",3,9)])
  sub=t("乙",2,3,start_char=1,end_char=2)
  p=m.plan_window(sub,s,20*m.RATE)
  self.assertEqual(p["window_range_samples"],[24000,56000]);self.assertEqual(p["source_mapping"],"EXACT_SOURCE_WORD_HULL")
  self.assertEqual(p["target_text"],"乙")
 def test_partial_word_no_interpolate(self):
  s=t("甲乙丙",1,9,words=[t("甲乙",1,3),t("丙",3,9)])
  p=m.plan_window(t("乙",2,3,start_char=1,end_char=2),s,20*m.RATE)
  self.assertEqual(p["source_target_hull_samples"],[16000,48000])
 def test_bad_words_fallback(self):
  for w in ([t("甲",1,2),t("丙",3,9)],[t("甲",1,2),t("乙",0,1),t("丙",3,9)]):
   s=t("甲乙丙",1,9,words=w)
   p=m.plan_window(t("乙",2,3,start_char=1,end_char=2),s,20*m.RATE)
   self.assertTrue(p["source_mapping"].startswith("FULL_SENTENCE_FALLBACK"));self.assertEqual(p["window_range_samples"],[8000,152000])
 def test_too_long_no_trimming(self):
  p=m.plan_window(t("甲",1,14,start_char=0,end_char=1),t("甲",1,14),20*m.RATE)
  self.assertEqual(p["status"],"RESOURCE_CAP_BLOCKED")
  self.assertEqual(p["window_range_samples"],[8000,232000])
 def test_file_edge(self):
  p=m.plan_window(t("甲",0,3,start_char=0,end_char=1),t("甲",0,3),3*m.RATE)
  self.assertEqual(p["window_range_samples"],[0,48000])
  self.assertEqual(p["context_before_target_samples"],0);self.assertEqual(p["context_after_target_samples"],0)
 def test_display_not_target(self):
  p=m.plan_window(t("1 甲",1,2,start_char=0,end_char=1),t("甲",1,3),3*m.RATE)
  self.assertFalse(p["display_matches_source_slice"]);self.assertEqual(p["target_text"],"甲")
 def test_bad_identity_or_range(self):
  with self.assertRaises(ValueError):m.plan_window(t("甲",1,2,start_char=0,end_char=8),t("甲",1,3),3*m.RATE)
  with self.assertRaises(ValueError):m.plan_window(t("甲",-1,2,start_char=0,end_char=1),t("甲",1,3),3*m.RATE)
 def test_geometry(self):
  self.assertEqual(m.model_geometry(NS(conv_kernel=[10,3,3,3,3,2,2],conv_stride=[5,2,2,2,2,2,2])),(400,320))
  with self.assertRaises(ValueError):m.model_geometry(NS(conv_kernel=[10],conv_stride=[5]))
 def test_anchor_contract(self):
  a=[{"target_index":0,"token":"甲","token_id":9,"frame":2,"global_sample":1640,"probability":0.001}]
  self.assertEqual(m.validate_anchor_chain(a,["甲"],{"甲":9},[1000,3000],(400,320)),[(1640,2040)])
  for q in [dict(a[0],global_sample=1641),dict(a[0],probability=float("nan")),dict(a[0],token="乙")]:
   with self.assertRaises(ValueError):m.validate_anchor_chain([q],["甲"],{"甲":9},[1000,3000],(400,320))
 def test_actual_2025_plan(self):
  rpt=FIXTURES/"acoustic-shadow-report(3).json";of=FIXTURES/"2025年07月N2听力(1).json"
  if not (rpt.is_file() and of.is_file() and (CODE/"round31a_defect_audit.py").is_file()):self.skipTest("Actual uploaded fixture copies and frozen Round31A helper not installed")
  a=m.audit_module(CODE/"round31a_defect_audit.py")
  inf=a.PLAN["recordings"]["2025"]
  self.assertEqual(m.sha(rpt),inf["report_sha256"]);self.assertEqual(m.sha(of),inf["official_sha256"])
  r,o=m.load(rpt),m.load(of)
  rows,s,subs=m.all_plans(r,o,inf["total_samples"])
  self.assertEqual(m.plan_stats(rows)["status_counts"],{"WINDOW_READY":282,"RESOURCE_CAP_BLOCKED":2})
  for row in rows:
   self.assertTrue(m.contains(row["window_range_samples"],row["original_range_samples"]))
   self.assertTrue(m.contains(row["window_range_samples"],row["source_target_hull_samples"]))
   self.assertEqual(row["automatic_action"],"ABSTAIN")
 def test_measurement_contract_synthetic_not_inference(self):
  # Simulate observer interface to verify no false ranking and edge probe contract;
  # the actual project CTC model is not available in this workspace.
  a={"target_index":0,"token":"甲","token_id":9,"frame":5,"global_sample":1600,"probability":0.9}
  candidate={"start_sample":1200,"end_sample_exclusive":2300,"touches_window_edge":False,
    "adjacent_region_risk":False,"anchor_coverage_risk":False}
  w=NS(global_start_sample=0,global_end_sample_exclusive=5000,samples=np.zeros(5000,dtype=np.float32))
  observer=NS(_frozen=lambda:NS(acoustic_core=lambda:None),_generate_candidates=lambda **kw:{"generation_basis":{"anchor_samples":[a],"anchor_source":"CTC_VITERBI"},"candidates":[candidate]},_ctc_state={"dictionary":{"甲":9},"blank_id":0},_map_target_tokens=lambda **kw:(["甲"],[]))
  reader=NS(window=lambda *x,**kw:w,window_sha256=lambda w:"0"*64)
  plan={"window_range_samples":[0,5000],"original_range_samples":[1200,3600],"target_text":"甲"}
  old={"window_sha256":"0"*64,"generation_basis":{"anchor_samples":[a]},"candidates":[candidate]}
  e=m.evidence(observer,reader,None,plan,old,True,(400,320))
  self.assertEqual(e["status"],"CANDIDATES_GENERATED_NOT_RANKED");self.assertTrue(e["control_replay_match"])
  self.assertIsNone(e["boundary_rms_80ms"]["head_before"]["rms"]);self.assertEqual(e["boundary_rms_80ms"]["head_inside"]["rms"],0)
  candidate["end_sample_exclusive"]=5001
  with self.assertRaises(ValueError):m.evidence(observer,reader,None,plan,old,True,(400,320))
if __name__=="__main__":unittest.main()
