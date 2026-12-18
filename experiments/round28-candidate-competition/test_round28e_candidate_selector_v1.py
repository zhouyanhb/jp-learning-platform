import copy
import unittest
from pathlib import Path
import round28e_candidate_selector_v1 as m


def row(i,rms,b,p,relation='TARGET_MATCH',status='OK'):
    return dict(review_id=i,tail_rms_80=rms,alias_minus_blank=b,alias_logp_per_frame=p,relation=relation,ctc_status=status)

class PolicyTests(unittest.TestCase):
    def test_consensus(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1),row('b',.1,2,-.2)])['selected'],'a')
    def test_disagreement(self):
        self.assertEqual(m.choose([row('a',.01,2,-.1),row('b',.1,3,-.2)])['decision'],'ABSTAIN')
    def test_extra_is_not_selected(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1,'EXTRA_TEXT_HINT'),row('b',.1,2,-.2)])['selected'],'b')
    def test_unknown_winner(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1,'UNKNOWN'),row('b',.1,2,-.2)])['decision'],'ABSTAIN')
    def test_tie(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1),row('b',.01,3,-.1)])['decision'],'ABSTAIN')
    def test_blocked(self):
        self.assertEqual(m.choose([row('a',.001,None,None,None,'BLOCKED')])['decision'],'ABSTAIN')
    def test_missing(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1),row('b',None,2,-.2)])['reason'],'MISSING_EVIDENCE')
    def test_nonfinite(self):
        self.assertEqual(m.choose([row('a',.01,3,-.1),row('b',.1,float('nan'),-.2)])['decision'],'ABSTAIN')
    def test_order_independence(self):
        a=[row('a',.01,3,-.1),row('b',.1,2,-.2)]
        self.assertEqual(m.choose(a),m.choose(a[::-1]))
    def test_empty(self):
        with self.assertRaises(ValueError):m.choose([])
    def test_bad_span(self):
        with self.assertRaises(ValueError):m.identity(dict(start_sample=1,end_sample_exclusive=1,wav_sha256='0'*64))
    def test_duplicate(self):
        with self.assertRaises(ValueError):m.index([{'id':1},{'id':1}],'id')

class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Real report files are optional for portable synthetic unit tests.
        import os
        path=Path(os.environ.get('ROUND28_REPORT_DIR',Path(__file__).parent))
        paths=[path/n for n in ('joint_diagnostics.json','alias_diagnostics.json','pilot_report.json','round28d_pilot_review.json','round28c_annotated_context_pool.json')]
        if not all(p.is_file() for p in paths):raise unittest.SkipTest('real report fixtures not present')
        (j,jh),(a,ah),(p,ph),(r,rh),(_,poolh)=map(m.load,paths)
        cls.args=(j,a,p,r,poolh,jh,ph,rh)
    def test_real_replay(self):
        out=m.run(*self.args);self.assertEqual(out['summary'],{'ACCEPTABLE':6,'ABSTAIN':1});self.assertEqual(len(out['samples']),7)
        self.assertEqual(out['context_controls'][0]['status'],'NOT_EXECUTED')
    def test_label_independence(self):
        args=copy.deepcopy(self.args);j,a,p,r,*_=args
        baseline=m.run(*args)
        for s in j['samples']:
            for label in s['labels'].values():label['span_completeness']='uncertain'
        for s in a['samples']:
            for label in s['labels'].values():label['span_completeness']='uncertain'
        for record in r['records']:
            if 'span_completeness' in record:record['span_completeness']='uncertain'
        out=m.run(*args)
        self.assertEqual([(s['decision'],s['selected']) for s in out['samples']],[(s['decision'],s['selected']) for s in baseline['samples']]);self.assertEqual(out['summary'],{'UNKNOWN':6,'ABSTAIN':1})
    def test_emission_mismatch(self):
        args=copy.deepcopy(self.args);args[1]['samples'][0]['candidates'][0]['crop']['emission_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'emission mismatch'):m.run(*args)
    def test_label_mismatch(self):
        args=copy.deepcopy(self.args);args[1]['samples'][0]['labels']['probe_01']['notes']='changed'
        with self.assertRaisesRegex(ValueError,'label mismatch'):m.run(*args)
    def test_report_hash_mismatch(self):
        args=copy.deepcopy(self.args);args[1]['joint_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'joint hash mismatch'):m.run(*args)
    def test_coordinate_mismatch(self):
        args=copy.deepcopy(self.args);args[1]['samples'][0]['candidates'][0]['start_sample']+=1
        with self.assertRaisesRegex(ValueError,'candidate identity mismatch'):m.run(*args)

if __name__=='__main__':unittest.main()
