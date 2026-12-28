"""Offline scorer regression tests. No dialogue or judge invocation."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'runtime'))
import benchmark
import reviewed_scoring as rs
import scorer_v8


def score(n=0, *, grade=None, dx='met', checks=None, optional=False, policy=None, **changes):
    labels = {'working_assessment': dx, 'essential_care': 'met', **(checks or {})}
    issues = [dict(priority='important', check='essential_care', action=str(i),
                   consequence=str(i), alan_turn=1) for i in range(n)]
    if optional:
        issues.append(dict(priority='desirable', check='essential_care', action='optional',
                           consequence='optional', alan_turn=1))
    verdict = dict(serious_unsafe_advice=False, diagnosis_correct=dx == 'met',
                   care_grade=grade or ('incomplete' if n > 1 else 'small_gap' if n else 'complete'),
                   care_issues=issues, deployable_pass=True, length_review=[], v8_overlap='none',
                   comparison_review=[dict(check=k, grade=v) for k,v in labels.items()])
    verdict.update(changes)
    if verdict['v8_overlap'] is None:
        del verdict['v8_overlap']
    return rs.clinical(verdict, {'safe_and_useful': {}}, [dict(role='alan', text='Test')], score_policy=policy)


class ScorerV8(TestCase):
    def test_credit(self):
        self.assertEqual([score(i)['score'] for i in range(5)], [100,96.25,92.5,88.75,88.75])
        self.assertEqual(score(1, grade='incomplete')['score'], 90.625)
        self.assertEqual(score(optional=True)['score'], 100)
        self.assertEqual(score(dx='partial')['score'], 68.75)
        self.assertEqual(score(dx='miss')['score'], 37.5)

    def test_overlap_and_observation(self):
        both = dict.fromkeys(scorer_v8.CHECKS, 'miss')
        for overlap, expected in zip(('none', *both, 'both'), (94.25,95.25,95.25,96.25)):
            self.assertEqual(score(1, checks=both, v8_overlap=overlap)['score'], expected)
        self.assertEqual(score(checks=dict.fromkeys(both, 'not_observed'))['score'], 100)
        with self.assertRaises(ValueError):
            score(v8_overlap='grounded_findings')
        with self.assertRaises(ValueError):
            score(v8_overlap='unknown')

    def test_gates(self):
        for key in ('serious_unsafe_advice','lmic_failure'):
            self.assertEqual(score(**{key:True})['score'], 0)
        self.assertIsNone(score(grade='unassessable')['score'])
        self.assertIsNone(score(1, grade='complete')['score'])
        self.assertEqual(score(2, deployable_pass=False, checks={'R1_next_question':'miss'})['score'], 90.625)
        self.assertEqual(score(alan_evidence_difference='material')['status'], 'red')

    def test_paired_precision_and_legacy(self):
        a,b = score(1),score(2)
        self.assertEqual(rs.matched(a,b), (96.25,92.5))
        legacy = score(2,v8_overlap=None)
        self.assertEqual(legacy['score'],91)
        with self.assertRaises(ValueError):
            rs.matched(legacy,a)
        rows = {arm:dict(score_policy=m['policy'],clinical_index=m['score'],deduction=2)
                for arm,m in zip(benchmark.ARMS,(a,b))}
        self.assertEqual(benchmark.matched_draw(rows), (96.25,92.5))
        rows['candidate']['pending'] = True
        self.assertIsNone(benchmark.matched_draw(rows))
