import importlib.util
from pathlib import Path
import unittest
import tempfile
import wave
import hashlib
import contextlib
import io

p=Path(__file__).resolve().parent
script=next((f for f in (p/"round32a_extension_holdout.py",p.parent/"experiments/round32a/round32a_extension_holdout.py") if f.is_file()),None)
if script is None:raise RuntimeError("Place test beside experiment script or in tests/")
spec=importlib.util.spec_from_file_location("r32a",script);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def proposal(direction,old=(10,20),new=(5,20),joint=None,effect="ADD"):
    return dict(direction=direction,old=list(old),new=list(new),joint=joint,effect=effect)
class HoldoutTests(unittest.TestCase):
    def test_deterministic_selection_invariant_to_input_order(self):
        pop=[{"identity":{"index":i}} for i in range(50)]
        self.assertEqual(m.choose_sample("recording",pop),m.choose_sample("recording",pop[::-1]))
        self.assertEqual(len(m.choose_sample("recording",pop)),20)
    def test_no_replacement_or_duplicate(self):
        with self.assertRaises(ValueError):m.choose_sample("a",[{"identity":{"index":i}} for i in range(19)])
        with self.assertRaises(ValueError):m.choose_sample("a",[{"identity":{"index":1}}]*21)
    def test_valid_both_directions(self):
        self.assertTrue(m.extension_allowed(proposal("HEAD_EXTEND")))
        self.assertTrue(m.extension_allowed(proposal("TAIL_EXTEND",new=(10,25))))
    def test_reject_trim_shared_and_both_edges(self):
        self.assertFalse(m.extension_allowed(proposal("HEAD_TRIM",new=(12,20),effect="REMOVE")))
        self.assertFalse(m.extension_allowed(proposal("HEAD_EXTEND",joint={"index":1})))
        self.assertFalse(m.extension_allowed(proposal("HEAD_EXTEND",new=(5,25))))
    def test_reject_metadata_inconsistent(self):
        self.assertFalse(m.extension_allowed(proposal("TAIL_EXTEND",new=(10,15))))
        self.assertFalse(m.extension_allowed(proposal("HEAD_EXTEND",new=(10,20))))
    def test_batch_veto_both_and_not_other_recordings(self):
        xs=[dict(recording="x",item_id="a",proposal={"new":[0,16]}),dict(recording="x",item_id="b",proposal={"new":[15,21]}),dict(recording="y",item_id="c",proposal={"new":[15,21]}),dict(recording="x",item_id="d",proposal={"new":[21,30]})]
        self.assertEqual(m.conflicts(xs),{"a":["b"],"b":["a"]})
    def test_improvement_needs_matching_edge_and_ownership(self):
        self.assertEqual(m.classify("首部截断",m.CLEAN,"当前句发音","HEAD_EXTEND"),"CONFIRMED_IMPROVEMENT")
        self.assertEqual(m.classify("尾部截断",m.CLEAN,"当前句发音","TAIL_EXTEND"),"CONFIRMED_IMPROVEMENT")
        self.assertEqual(m.classify("尾部截断",m.CLEAN,"当前句发音","HEAD_EXTEND"),"UNRESOLVED_SAFETY")
        self.assertEqual(m.classify("尾部截断",m.CLEAN,"无法判断","TAIL_EXTEND"),"UNRESOLVED_SAFETY")
    def test_known_clean_unchanged(self):
        self.assertEqual(m.classify(m.CLEAN,m.CLEAN,"无法判断","HEAD_EXTEND"),"PRESERVED_CLEAN")
        self.assertEqual(m.classify(m.CLEAN,m.CLEAN,"下一句发音","TAIL_EXTEND"),"UNRESOLVED_SAFETY")
    def test_regression_or_ambiguity_blocks(self):
        self.assertEqual(m.classify(m.CLEAN,"首部串音","上一句发音","HEAD_EXTEND"),"REGRESSION")
        self.assertEqual(m.classify("首部截断","尾部串音","当前句发音","HEAD_EXTEND"),"REGRESSION_OR_NEW_DEFECT")
        self.assertEqual(m.classify(m.CLEAN,"无法判断","无法判断","HEAD_EXTEND"),"UNRESOLVED_SAFETY")
    def test_original_builder_not_replaced_with_numeric_guess(self):
        class B:
            WINDOW_BLOCK="Frozen window builder refused the range: Original target hull exceeds maximum allowed window"
            @staticmethod
            def span(s,t):return [round(s["start_seconds"]*16000),round(s["end_seconds"]*16000)]
            @staticmethod
            def plan_window(s,sent,t):return {"status":"RESOURCE_CAP_BLOCKED"}
        class Builder:
            calls=0
            def build_window(self,**kw):
                self.calls+=1
                if kw["target_start_time"]==0:raise ValueError("Original target hull exceeds maximum allowed window")
        x={"char_offset_unit":"unicode_code_point","subtitles":[{"index":1,"text":"x","start_seconds":0,"end_seconds":1,"source_sentence_index":0,"start_char":0,"end_char":1},{"index":2,"text":"y","start_seconds":3,"end_seconds":4,"source_sentence_index":1,"start_char":0,"end_char":1}],"segments":[{"sentences":[{"text":"x","start_seconds":0,"end_seconds":1},{"text":"y","start_seconds":3,"end_seconds":4}]}]}
        builder=Builder();rows,counts=m.population(x,80000,B,builder,"2017-test")
        self.assertEqual(builder.calls,2);self.assertEqual(len(rows),1);self.assertEqual(rows[0]["plan"]["status"],"RESOURCE_CAP_BLOCKED");self.assertEqual(counts,{"HULL_BLOCKED":1,"NOT_HULL_BLOCKED":1})
    def test_summarize_actual_synthetic_pcm_binding(self):
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            pcm=run/"source.wav"
            data=bytes(range(100))
            def write_wav(p,b):
                with wave.open(str(p),"wb") as w:
                    w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b)
            write_wav(pcm,data)
            def clip(name,r):
                dest=run/name;raw=data[2*r[0]:2*r[1]];write_wav(dest,raw)
                return {"file":name,"samples":r,"sha256":m.sha(dest),"pcm16_sha256":hashlib.sha256(raw).hexdigest()}
            pop={};chosen=[]
            for name in m.RECORDINGS:
                rows=[{"recording":name,"year":name[:4],"identity":{"index":i},"item_id":f"{name[:4]}-{i}","automatic_action":"ABSTAIN"} for i in range(20)]
                selected=m.choose_sample(name,rows);chosen.extend(selected)
                pop[name]={"blocked_population":rows,"sample_ids":[x["item_id"] for x in selected],"pcm_path":str(pcm),"pcm_sha256":m.sha(pcm)}
            protect={str(pcm.resolve()):m.sha(pcm)}
            plan={"protocol":m.PROTOCOL,"protected_inputs_sha256":protect,"population":pop,"selected":chosen}
            pp=run/"round32a_frozen_plan.json";m.dump(pp,plan)
            records=[dict(x,decision="NO_CANDIDATES") for x in chosen]
            old,new=[10,20],[5,20];o=proposal("HEAD_EXTEND");o.update(change_range=[5,10],adjacent=[])
            first=records[0];first.update(decision="REVIEW_ONLY",comparison={"proposal":o,"ranking":{"action":"ABSTAIN","ranking_status":"REVIEW_ONLY","review_candidate":"candidate_001","candidates":[dict(candidate_id=f"candidate_{i:03d}",start_sample=r[0],end_sample_exclusive=r[1],ctc_status="OK",ctc_candidate_scores={"logp_blank":-1,"logp_target":-2,"logp_double_target":-3}) for i,r in enumerate((old,new))]}})
            ep=run/"round32a_evidence.json";m.dump(ep,{"protocol":m.PROTOCOL,"script_sha256":m.sha(m.__file__),"plan_sha256":m.sha(pp),"protected_inputs_sha256":protect,"automatic_action":"ABSTAIN","protected_inputs_unchanged":True,"model_load_count":1,"pcm_decode_count":3,"records":records,"review_pair_count":1,"status_counts":{"REVIEW_ONLY":1,"NO_CANDIDATES":59}})
            a,b,ch=clip("A.wav",old),clip("B.wav",new),clip("change.wav",[5,10])
            key={"item_id":first["item_id"],"year":first["year"],"index":first["identity"]["index"],"direction":"HEAD_EXTEND","joint":None,"change":ch,"adjacent":[],"mapping":{"A":{"role":"original","current":a},"B":{"role":"proposal","current":b}}}
            kp=run/"review_key.json";m.dump(kp,{"schema":"round32a-review-key-v1","evidence_sha256":m.sha(ep),"pairs":[key]})
            rp=run/"review.json";m.dump(rp,{"schema":"round32a-blind-review-v1","review_key_sha256":m.sha(kp),"items":[{"item_id":first["item_id"],"change":ch,"adjacent":[],"sides":{"A":{"current":a},"B":{"current":b}},"labels":{"A":"首部截断","B":m.CLEAN,"ownership":"当前句发音"}}]})
            with contextlib.redirect_stdout(io.StringIO()):m.summarize(run,rp)
            receipt=m.load(run/"round32a_acceptance.json")
            self.assertEqual(receipt["outcome_counts"],{"CONFIRMED_IMPROVEMENT":1})
            self.assertEqual(receipt["status"],"STOP_NO_AUTO_ADMISSION")
            # A changed WAV must fail even though the exported hash still claims the old bytes.
            (run/"round32a_acceptance.json").unlink();write_wav(run/"A.wav",b"\x00"*20)
            with self.assertRaises(ValueError):m.summarize(run,rp)
if __name__=="__main__":unittest.main()
