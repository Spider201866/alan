"""Offline checks for comparison maths, invariants, version routing and matched files."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import benchmark
import paired_runs
import reviewed_scoring
from paired_summary import summarise
from scorer_v8 import CURRENT, POLICY
from test_scorer_v8 import score


def compare(rows):
    return summarise(rows,['Left','Right'],['a','b'],CURRENT)


def row(cid,a,b,draw=1,protected=False):
    return dict(case=cid,draw=draw,scores=[a,b],protected=protected,setup='one')


class Scores(unittest.TestCase):
    def test_frozen_and_current(self):
        self.assertEqual(score(2)['score'],92.5)
        scores=[score(i,grade='incomplete',policy=CURRENT) for i in range(1,6)]
        self.assertEqual([s['score'] for s in scores],[90.625,90.625,88.75,88.75,88.75])
        self.assertEqual(scores[0]['policy'],CURRENT)
        self.assertEqual(scores[0]['v8']['diagnosis'],62.5)
        self.assertEqual(score(1,policy=CURRENT)['score'],96.25)
        with self.assertRaises(ValueError):
            reviewed_scoring.matched(score(2),scores[1])
        with self.assertRaises(ValueError):
            score(2,policy=CURRENT,v8_overlap=None)
        arms={k:dict(score_policy=CURRENT,clinical_index=s['score']) for k,s in zip(benchmark.ARMS,scores)}
        self.assertEqual(benchmark.matched_draw(arms),(90.625,90.625))
        self.assertEqual(score(2,policy=CURRENT,serious_unsafe_advice=True)['score'],0)
        self.assertEqual(score(2,policy=CURRENT,lmic_failure=True)['score'],0)
        self.assertIsNone(score(2,policy=CURRENT,grade='complete')['score'])
        self.assertEqual(score(policy=CURRENT,checks={'grounded_findings':'miss'},
                               v8_overlap='grounded_findings',n=2)['score'],90.625)

    def test_symmetric_estimate_and_repeat_decision(self):
        rows=[row(str(i),80,82) for i in range(4)]+[row('large',100,0)]
        a=compare(rows)
        self.assertEqual(a['limit'],4)
        self.assertEqual(a['review'][0]['additional_pairs'],2)
        self.assertLess(a['raw'],0)
        self.assertGreater(a['change'],0)
        b=compare([dict(q,scores=q['scores'][::-1]) for q in rows])
        self.assertEqual(a['review'],b['review'])
        for k in ('actual','adjusted','wins'):
            self.assertEqual(a[k],b[k][::-1])
        self.assertEqual(sum(a['actual']),sum(a['adjusted']))
        self.assertEqual(a['wins'],[1,4])
        rows[-1]['protected']=True
        c=compare(rows)
        self.assertEqual(c['raw'],c['change'])
        self.assertEqual(c['protected'],['large'])
        self.assertEqual(c['review'][0]['additional_pairs'],0)

    def test_repeats_keep_original_and_one_weight(self):
        rows=[row('A',80,90),row('B',100,0),row('B',0,100,2),row('B',100,0,3)]
        summary=compare(rows)
        self.assertEqual(summary['first_pass'],[90,45])
        self.assertEqual(summary['matched'],2)
        self.assertEqual(summary['review'][0]['additional_pairs'],0)
        b=summary['cases']['B']
        self.assertAlmostEqual(b['weight'],1/3)
        self.assertAlmostEqual(summary['actual'][0],(80+200/3)/2)
        self.assertEqual(b['reason'],'crossing')
        self.assertAlmostEqual(b['without_case'],10)
        self.assertEqual(summary['wins'],[1,1])
        self.assertEqual(compare([row('A',100,80),row('A',99,81,2)])['cases']['A']['weight'],1)

    def test_pending_and_breaks(self):
        missing=dict(row('A',0,100),scores=None,protected=True)
        q=compare([missing,row('A',5,6,2),row('B',80,80)])
        self.assertEqual(q['actual'],[80,80])
        self.assertEqual(q['protected'],['A'])
        self.assertEqual(len(q['excluded']),2)
        self.assertEqual(q['ties'],1)
        self.assertIsNone(compare([missing])['adjusted'])
        for bad in [row('A',1,1),dict(row('A',1,1,2),setup='two'),row('B',True,10),
                    row('B',-1,50),row('B',50,float('nan')),row('B',0,101)]:
            with self.assertRaises(ValueError):
                compare([row('A',1,2),bad])


class PairedFiles(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.config=dict(policy=CURRENT,versions=[],runs=[])
        for i,name in enumerate(['New X','New Y']):
            folder=self.root/str(i)
            marks=folder/'results/full_alan'
            marks.mkdir(parents=True)
            (folder/'inputs').mkdir()
            prompt=sha256(name.encode()).hexdigest()
            self.config['versions'].append(dict(label=name,sha256=prompt))
            self.config['runs'].append(dict(path=str(i),draw=1))
            bank=folder/'inputs/pilot_cases.json'
            bank.write_text(json.dumps(dict(edition='test',cases=[{'Case':'ABC-101','First Line for Alan':'hello'}])))
            spec=dict.fromkeys(paired_runs.SETTINGS,'same')
            (folder/'inputs/prompt.txt').write_bytes(name.encode())
            spec.update(alan_prompt_sha256=prompt,clinical_score_policy=CURRENT,
                        alan_prompt_snapshot='inputs/prompt.txt',case_ids=['ABC-101'],
                        cases_sha256=sha256(bank.read_bytes()).hexdigest())
            (folder/'run_manifest.json').write_text(json.dumps(spec))
            record=dict.fromkeys(paired_runs.ROUTE,'same')
            record.update(case_id='ABC-101',arm='full_alan',status='complete',prompt_sha256=prompt,
                          opening='hello',transcript=[dict(text='hello')],judgement=dict(run_valid=True),
                          quality=dict(alan_index=dict(score=90+i,policy=CURRENT,status='green',applicable=True)))
            self.path=marks/'ABC-101.json'
            self.path.write_text(json.dumps(record))
            self.record=record

    def test_batch_and_incomplete_run(self):
        jobs=[dict(version=arm,case_ids=['ABC-101'],name=str(i),attempt=1,
                   prompt_sha256=self.config['versions'][i]['sha256'])
              for i,arm in enumerate(benchmark.ARMS)]
        config=paired_runs.from_batch(dict(jobs=jobs,comparison=dict(
            labels=['Experiment','Control'],score_policy=CURRENT)))
        result,_=paired_runs.collect(config,self.root)
        self.assertEqual(result['actual'],[90,91])
        config['runs'][0]['path']='unstarted'
        result,_=paired_runs.collect(config,self.root)
        self.assertEqual(result['matched'],0)
        config['runs'][0]['path']='0'
        config['runs'][0]['side']=1
        with self.assertRaises(ValueError):
            paired_runs.collect(config,self.root)

    def test_case_and_prompt_integrity(self):
        snapshot = self.root/'1/inputs/prompt.txt'
        snapshot.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            paired_runs.collect(self.config,self.root)
        snapshot.write_bytes(b'New Y')
        (self.root/'1/INVALID_RUN.md').touch()
        with self.assertRaises(ValueError):
            paired_runs.collect(self.config,self.root)

    def test_new_names_and_hash_binding(self):
        def get():
            return paired_runs.collect(self.config,self.root)[0]
        self.assertEqual(get()['actual'],[90,91])
        self.config['runs'].reverse()
        self.assertEqual(get()['labels'],['New X','New Y'])
        for key in ['opening','prompt_sha256','case_id','worker_model','judge_transport']:
            self.path.write_text(json.dumps(dict(self.record,**{key:'different'})))
            with self.assertRaises(ValueError):
                get()
        self.path.write_text(json.dumps(dict(self.record,judgement=dict(run_valid=False))))
        self.assertIsNone(get()['actual'])
        self.path.unlink()
        self.assertEqual(len(get()['excluded']),1)
        self.config['versions'][1]['sha256']='b'*64
        with self.assertRaises(ValueError):
            get()
