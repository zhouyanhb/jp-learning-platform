"""Static topology / identity regression tests. No real CTC in these tests."""
import importlib.util
from pathlib import Path
import sys
import unittest
import wave
import tempfile

ROOT=Path(__file__).resolve().parent
SCRIPT=next((p for p in (ROOT/"round31c_one_sided_comparison.py",ROOT.parent/"experiments/round31c/round31c_one_sided_comparison.py") if p.is_file()),None)
if SCRIPT is None:raise RuntimeError("Place test beside Round31C script or in tests/")
spec=importlib.util.spec_from_file_location("r31c",SCRIPT)
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
def cue(idx,a,b):
    return {"index":idx,"text":"x","start_seconds":a/c.RATE,"end_seconds":b/c.RATE}
class BoundaryTests(unittest.TestCase):
    def test_shared_head_extend(self):
        t,reason=c.topology([cue(1,0,1000),cue(2,1000,2000),cue(3,2000,3000)],2,[900,2000],3000)
        self.assertIsNone(reason);self.assertEqual(t["joint"]["new"],[0,900]);self.assertEqual(t["joint"]["union"],[0,2000])
        self.assertEqual(t["effect"],"ADD")
    def test_shared_tail_trim(self):
        t,reason=c.topology([cue(1,0,1000),cue(2,1000,2000)],1,[0,900],2000)
        self.assertIsNone(reason);self.assertEqual(t["joint"]["new"],[900,2000]);self.assertEqual(t["effect"],"REMOVE")
    def test_gap_does_not_move_other(self):
        t,reason=c.topology([cue(1,0,1000),cue(2,1200,2000)],2,[1100,2000],3000)
        self.assertIsNone(reason);self.assertIsNone(t["joint"]);self.assertEqual(t["adjacent"][0]["range"],[0,1000])
    def test_overlap_rejected(self):
        subs=[cue(1,0,1000),cue(2,1200,2000)]
        self.assertEqual(c.topology(subs,2,[900,2000],3000)[1],"NEW_OTHER_OVERLAP")
        self.assertEqual(c.topology([cue(1,0,1300),subs[1]],2,[1400,2000],3000)[1],"ORIGINAL_OVERLAP")
    def test_neighbor_empty_and_third_overlap(self):
        self.assertEqual(c.topology([cue(1,0,1000),cue(2,1000,2000)],2,[0,2000],2000)[1],"NEIGHBOR_EMPTY_OR_INVALID")
        self.assertEqual(c.topology([cue(1,0,1000),cue(2,1000,2000),cue(3,1800,3000)],1,[0,1100],3000)[1],"NEIGHBOR_THIRD_CUE_OVERLAP")
    def test_both_edges_rejected(self):
        self.assertEqual(c.topology([cue(1,0,1000)],1,[1,999],1000)[1],"NOT_ONE_VALID_EDGE")
    def test_minimal_endpoint_and_support(self):
        p={"window_range_samples":[0,3000],"original_range_samples":[1000,2000],"target_text":"x"}
        row={"item_id":"test","year":"test","identity":{"index":2,"text":"x"},"plan":p,
             "evidence":{"anchors":[{"global_sample":1100},{"global_sample":1500}],"candidates":[{"range_samples":[800,2200]},{"range_samples":[900,2300]},{"range_samples":[1200,1800]}]}}
        plan=c.plan_row(row,[cue(1,0,1000),cue(2,1000,2000),cue(3,2000,3000)],3000)
        self.assertEqual({x["direction"]:x["new"] for x in plan["options"]},{"HEAD_EXTEND":[900,2000],"TAIL_EXTEND":[1000,2200]})
        self.assertEqual(plan["rejected"]["ANCHOR_SUPPORT_NOT_CONTAINED"],2)
    def test_nonfinite_explicit(self):
        self.assertEqual(c.json_safe({"score":float("-inf")}),{"score":"NONFINITE_NEG_INF"})
        self.assertFalse(c.finite(float("nan")))
    def test_safe_html_payload(self):
        self.assertNotIn("</script",c.safe_json({"text":"</script>"}))
    def test_exact_pcm_pair_conservation(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"test.wav"
            with wave.open(str(p),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(bytes(range(20)))
            self.assertEqual(c.pcm_bytes(p,[0,3])+c.pcm_bytes(p,[3,10]),c.pcm_bytes(p,[0,10]))
if __name__=="__main__":unittest.main()
