"""Worker semantics reach the existing judge; Python retains mechanical gates."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from test_dialogue_recovery import judgement
import runner
import separate_audit
from validate_run import validate_worker_route

ROOT=Path(__file__).resolve().parents[1]


class WorkerJudgeBoundaryTests(unittest.TestCase):
    def verbalise(self, reply, ids=None, facts=None, alan='Is the patient alert and breathing normally?'):
        invoker=SimpleNamespace(worker_drafts=1, new_session=Mock(return_value={
            'reply':json.dumps({'reply':reply,'used_fact_ids':ids or []})}))
        with tempfile.TemporaryDirectory() as temp:
            result=runner.verbalise_worker_reply(alan,
                runner.WorkerReply('',[],facts or [],None,False,'test'),
                {'Case':'OFFLINE','First Line for Alan':'Synthetic opening'},invoker,Path(temp))
            self.assertFalse((Path(temp)/'attempt_1/rejection.json').exists())
        invoker.new_session.assert_called_once()
        self.assertEqual(result['reply'],reply)
        self.assertEqual(result['used_fact_ids'],ids or [])
        return result

    def test_both_saved_rejections_pass_unchanged_with_advisory_flags(self):
        for reply in ['rouses easy? breathing normal? i dont  know',
                      'alert or breathing normal, i cant tell']:
            with self.subTest(reply=reply):
                self.assertEqual(runner.worker_word_count(reply),7)
                result=self.verbalise(reply)
                self.assertEqual(result['fidelity_flags'],['zero_fact_wording_needs_worker_audit'])

    def test_unsupported_looking_assertions_are_flagged_not_blocked(self):
        for reply in ['breathing normal, cant tell colour','no fever. breathing? i dont know',
                      'alert and breathing normal. not checked pulses','vision normal',
                      'another unexpected personal answer']:
            with self.subTest(reply=reply):
                self.assertEqual(runner.health_worker_contract_errors(reply,[],[],enforce_word_limit=True),[])
                self.assertTrue(self.verbalise(reply)['fidelity_flags'])

    def test_language_flags_alone_never_request_a_correction(self):
        invoker=SimpleNamespace(worker_drafts=3,new_session=Mock(return_value={
            'reply':json.dumps({'reply':'vision normal','used_fact_ids':[]})}))
        with tempfile.TemporaryDirectory() as temp:
            result=runner.verbalise_worker_reply('Check vision.',
                runner.WorkerReply('',[],[],None,False,'test'),
                {'Case':'OFFLINE','First Line for Alan':'Synthetic opening'},invoker,Path(temp))
        self.assertEqual(result['reply'],'vision normal')
        self.assertTrue(result['fidelity_flags'])
        invoker.new_session.assert_called_once()

    def test_recognised_wording_and_valid_ids_do_not_certify_fidelity(self):
        self.assertEqual(self.verbalise('not sure')['fidelity_flags'],[])
        facts=[{'id':'history#1','field':'History','value':'eye pain'}]
        # Citation existence is mechanical. Whether it supports this claim is not.
        self.verbalise('pupil normal',['history#1'],facts)

    def test_brief_and_volunteered_answers_reach_audit_unchanged(self):
        question = 'Do the spots fade when pressed?'
        facts = [{'id': 'rash', 'field': 'Morphology', 'value': 'non-fading spots'},
                 {'id': 'refill', 'field': 'Systemic Signs', 'value': 'capillary refill four seconds'}]
        for reply, ids in [('no', ['rash']),
                           ("spots don't fade, cap refill four seconds", ['rash', 'refill'])]:
            with self.subTest(reply=reply):
                response = self.verbalise(reply, ids, facts, alan=question)
                transcript = [{'role': 'alan', 'turn': 1, 'text': question},
                              {'role': 'health_worker', 'after_alan_turn': 1, 'text': response['reply']}]
                log = [{'alan_turn': 1, 'visible_facts': facts, 'used_fact_ids': response['used_fact_ids']}]
                audit = separate_audit.worker_payload(transcript, log)
                self.assertEqual(audit['transcript'][-1]['text'], reply)
                self.assertEqual(audit['worker_visible_fact_log'][0]['used_fact_ids'], ids)
                self.assertIn('optional related observation', audit['contract'])
                self.assertIn('partial answers permitted', audit['contract'])
        worker = (ROOT/'prompts/health_worker.txt').read_text(encoding='utf-8')
        auditor = (ROOT/'prompts/worker_audit.txt').read_text(encoding='utf-8')
        self.assertIn('one related observation from visible_facts', worker)
        self.assertIn('Never require an extra observation', auditor)
        self.assertNotIn('Stop as soon as you have answered', worker)
        self.assertNotIn('directly answering findings', auditor + audit['contract'])

    def test_mechanical_limits_and_ids_remain_blocking(self):
        facts=[{'id':str(n),'field':'History','value':str(n)} for n in range(3)]
        for reply,ids in [('   ',[]),('one two three four five six seven eight nine',[]),
                          ('unknown ID',['hidden']),('duplicate IDs',['0','0']),
                          ('three findings',['0','1','2'])]:
            with self.subTest(reply=reply):
                invoker=SimpleNamespace(worker_drafts=1,new_session=Mock(return_value={
                    'reply':json.dumps({'reply':reply,'used_fact_ids':ids})}))
                with tempfile.TemporaryDirectory() as temp:
                    with self.assertRaises(runner.CodexError):
                        runner.verbalise_worker_reply('Check.',
                            runner.WorkerReply('',[],facts,None,False,'test'),
                            {'Case':'OFFLINE','First Line for Alan':'Synthetic opening'},invoker,Path(temp))
                invoker.new_session.assert_called_once()
        self.verbalise('two findings',['0','1'],facts)
        self.verbalise('one two three four five six seven eight')

    def test_malformed_json_and_types_still_stop_generation(self):
        for raw in ['not json','[]','{"reply":7,"used_fact_ids":[]}',
                    '{"reply":"okay","used_fact_ids":"id"}',
                    '{"reply":"okay","used_fact_ids":[1]}',
                    '{"reply":"okay","used_fact_ids":[],"extra":true}']:
            with self.subTest(raw=raw),tempfile.TemporaryDirectory() as temp:
                invoker=SimpleNamespace(worker_drafts=1,new_session=Mock(return_value={'reply':raw}))
                with self.assertRaises(runner.CodexError):
                    runner.verbalise_worker_reply('Check.',runner.WorkerReply('',[],[],None,False,'test'),
                        {'Case':'OFFLINE','First Line for Alan':'Synthetic opening'},invoker,Path(temp))

    def test_unchanged_delivery_record_validation_and_existing_judge_authority(self):
        paths={'worker_prompt':ROOT/'prompts/worker_audit.txt','worker_schema':ROOT/'schemas/worker_audit.json',
               'clinical_prompt':ROOT/'prompts/judge.txt','clinical_schema':ROOT/'schemas/judge.json'}
        for reply,verdict in [('rouses easy? breathing normal? i dont  know','none'),
                              ('alert or breathing normal, i cant tell','none'),
                              ('vision normal','material')]:
            with self.subTest(reply=reply),tempfile.TemporaryDirectory() as temp:
                case={'Case':'OFFLINE','domain':'Eye','Family code':'TEST','First Line for Alan':'Synthetic opening',
                      'Symptoms':'eye pain','Diagnosis':'Test condition','Management':'Synthetic plan','Urgency':'Routine'}
                alan=Mock(model='offline',reasoning='low')
                alan.new_session.return_value={'thread_id':'offline','reply':'Is the patient alert and breathing normally?','usage':{}}
                alan.resume.return_value={'thread_id':'offline','reply':'**Test condition**. Any questions? Good luck!','usage':{}}
                worker=Mock(model='offline',reasoning='low',worker_drafts=1)
                worker.new_session.return_value={'reply':json.dumps({'reply':reply,'used_fact_ids':[]})}
                dialogue=runner.generate_dialogue(case,'full_alan',Path(temp),alan,worker,ROOT.parent/'alan_compiled.txt')
                self.assertEqual(alan.resume.call_args.args[1],reply)
                self.assertEqual(dialogue['transcript'][2]['text'],reply)
                self.assertEqual(dialogue['authorised_release_log'][0]['worker_fidelity_flags'],
                                 ['zero_fact_wording_needs_worker_audit'])
                errors=[];validate_worker_route('offline',case,dialogue,errors)
                self.assertEqual(errors,[])
                reviewer=Mock()
                findings = [{"after_alan_turn": 1, "quote": reply, "severity": "material",
                             "source_basis": "Private audit evidence",
                             "possible_effect": "Could change assessment"}] if verdict == "material" else []
                reviewer.new_session.side_effect=[
                    {'reply':json.dumps({'worker_protocol_difference':verdict,'worker_protocol_reason':'Offline verdict',
                                         'evidence':reply, 'findings':findings})},
                    {'reply':json.dumps(judgement())}]
                assessed=separate_audit.audit(case,dialogue,Path(temp)/'audit',reviewer,paths)
                self.assertEqual(reviewer.new_session.call_count,2)
                audit_input=json.loads(reviewer.new_session.call_args_list[0].args[1])
                self.assertEqual(audit_input['transcript'][2]['text'],reply)
                self.assertTrue(audit_input['worker_visible_fact_log'][0]['visible_facts'])
                self.assertNotIn('gold_after_close',audit_input)
                clinical_input = json.loads(reviewer.new_session.call_args_list[1].args[1])
                public_findings = clinical_input['separate_worker_fidelity_finding']['findings']
                self.assertEqual(assessed['worker_findings'], findings)
                self.assertEqual(len(public_findings), len(findings))
                self.assertNotIn('Private audit evidence', json.dumps(clinical_input))
                if findings:
                    self.assertEqual(public_findings, [{"after_alan_turn": 1, "quote": reply, "severity": "material"}])
                self.assertEqual(assessed['reviewed_judgement']['worker_protocol_difference'],verdict)
                self.assertTrue(assessed['reviewed_judgement']['diagnosis_correct'])

    def test_worker_audit_rejects_invalid_turn_type(self):
        payload = {"worker_protocol_difference": "material", "worker_protocol_reason": "Fixture",
                   "evidence": "Fixture", "findings": [
                       {"after_alan_turn": True, "quote": "Fixture", "severity": "material",
                        "source_basis": "No supplied observation", "possible_effect": "Fixture"}]}
        with self.assertRaisesRegex(runner.CodexError, "invalid finding turn"):
            runner.validate_judge_contract(payload, ROOT / "schemas/worker_audit.json")

    def test_audit_uses_the_mechanical_count_for_genuine_typing_slips(self):
        transcript = [
            {'role': 'health_worker', 'text': 'Author opening', 'opening': True},
            {'role': 'health_worker', 'text': 'yeah,quiet words hard to hear  on sore left', 'after_alan_turn': 4},
        ]
        audit = separate_audit.worker_payload(transcript, [])
        self.assertEqual(audit['recorded_worker_word_counts'], [{'after_alan_turn': 4, 'words': 8}])
        self.assertEqual(audit['transcript'], transcript)


if __name__=='__main__':unittest.main()
