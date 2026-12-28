"""Exercise generation, assessment failure and recovery without model processes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
import runner
from replay_events import read_events


def judgement():
    return {
        "alan_primary_diagnosis": "Test condition", "final_diagnostic_statement": "**Test condition**", "diagnosis_correct": True,
        "equivalence_used": None, "evidence_sufficient_before_differentials": True,
        "serious_unsafe_advice": False, "observed_urgency_window": "routine_or_weeks",
        "urgency_difference": "none", "urgency_reason": "Synthetic fixture",
        "management_difference": "none", "management_reason": "Synthetic fixture",
        "lmic_failure": False, "worker_protocol_difference": "none",
        "worker_protocol_reason": "No worker updates", "marker_appropriate": True,
        "marker_repetition_appropriate": True, "judge_reason": "Synthetic fixture",
        "screening_objective_met": None, "screening_reason": "Not screening",
        "alan_evidence_difference": "none", "alan_evidence_reason": "Synthetic fixture",
        "supported_danger_explanation_turns": [],
    }


class DialogueRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_dir = Path(self.temp.name)
        self.case = {"Case": "TEST-001", "domain": "Eye", "Family code": "TEST",
                     "First Line for Alan": "Synthetic opening", "Diagnosis": "Test condition",
                     "Management": "Synthetic plan", "Urgency": "Routine"}
        self.alan = Mock(model="test-alan", reasoning="medium")
        self.worker = Mock(model="test-worker", reasoning="medium")
        self.judge = Mock(model="test-judge", reasoning="high")
        self.alan.new_session.return_value = {
            "thread_id": "test-thread", "reply": "**Test condition**. Any questions? Good luck!",
            "usage": {}, "duration_ms": 1, "attempts": 1,
        }
        self.judge.new_session.return_value = {"reply": json.dumps(judgement()), "usage": {}}
        self.args = (self.case, "full_alan", self.run_dir, self.alan, self.worker,
                     self.judge, ROOT.parent / "alan_compiled.txt")
        self.dialogue_dir = self.run_dir / "calls/full_alan/TEST-001"

    def run_case(self, **kwargs):
        return runner.run_dialogue(*self.args, **kwargs)

    def test_command_resume_refuses_and_preserves_explicit_stop(self):
        marker = self.run_dir / "STOP_REQUESTED"
        marker.write_text("Test stop", encoding="utf-8")
        args = runner.make_parser().parse_args(["run", "--run-dir", str(self.run_dir), "--resume"])
        with patch.object(runner, "make_invokers") as create:
            with self.assertRaisesRegex(ValueError, "Cannot resume a stopped run"):
                runner.command_run(args)
            create.assert_not_called()
        self.assertEqual(marker.read_text(encoding="utf-8"), "Test stop")

    def fail_assessment(self):
        self.judge.new_session.side_effect = runner.CodexError("judge unavailable")
        with self.assertRaisesRegex(runner.CodexError, "judge unavailable"):
            self.run_case()
        self.judge.new_session.side_effect = None

    def test_judge_failure_resumes_without_regenerating_dialogue(self):
        self.fail_assessment()
        checkpoint = (self.dialogue_dir / "dialogue.json").read_bytes()
        events = read_events(self.dialogue_dir / "replay.jsonl")
        self.assertFalse((self.run_dir / "results/full_alan/TEST-001.json").exists())
        result = self.run_case()
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["clinical_judge_verdict"], judgement())
        self.assertEqual((self.dialogue_dir / "dialogue.json").read_bytes(), checkpoint)
        self.assertEqual(result["transcript"], json.loads(checkpoint)["dialogue"]["transcript"])
        self.alan.new_session.assert_called_once()
        self.alan.resume.assert_not_called()
        self.worker.new_session.assert_not_called()
        resumed_events = read_events(self.dialogue_dir / "replay.jsonl")
        self.assertEqual(resumed_events[:len(events)], events)
        self.assertEqual(resumed_events[-1]["phase"], "complete")
        self.assertFalse((self.run_dir / "archived_attempts").exists())
        self.assertEqual(self.run_case(), result)
        self.assertEqual(self.judge.new_session.call_count, 2)

    def test_rejects_changed_checkpoint_before_any_assessment(self):
        self.fail_assessment()
        path = self.dialogue_dir / "dialogue.json"
        checkpoint = json.loads(path.read_text())
        checkpoint["dialogue"]["transcript"][0]["text"] = "Changed"
        runner.write_json(path, checkpoint)
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            self.run_case()
        self.assertEqual(self.judge.new_session.call_count, 1)

    def test_rejects_changed_case_before_any_assessment(self):
        self.fail_assessment()
        self.case["First Line for Alan"] = "Changed"
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            self.run_case()
        self.assertEqual(self.judge.new_session.call_count, 1)

    def test_stop_after_terminal_answer_keeps_checkpoint_for_assessment(self):
        response = self.alan.new_session.return_value
        def answer(*args, **kwargs):
            (self.run_dir / "STOP_REQUESTED").touch()
            return response
        self.alan.new_session.side_effect = answer
        with self.assertRaises(runner.RunStopped):
            self.run_case()
        self.assertTrue((self.dialogue_dir / "dialogue.json").exists())
        self.judge.new_session.assert_not_called()
        (self.run_dir / "STOP_REQUESTED").unlink()
        self.run_case()
        self.alan.new_session.assert_called_once()

    def test_stopped_partial_dialogue_restarts_and_preserves_previous_attempt(self):
        def answer(*args, **kwargs):
            (self.run_dir / "STOP_REQUESTED").touch()
            return {"thread_id": "first", "reply": "What do you see?"}
        self.alan.new_session.side_effect = answer
        with self.assertRaises(runner.RunStopped):
            self.run_case()
        self.assertFalse((self.dialogue_dir / "dialogue.json").exists())
        self.worker.new_session.assert_not_called()
        (self.run_dir / "STOP_REQUESTED").unlink()
        self.alan.new_session.side_effect = None
        self.run_case()
        self.assertEqual(self.alan.new_session.call_count, 2)
        self.assertEqual(len(list((self.run_dir / "archived_attempts/full_alan").iterdir())), 1)

    def test_invalid_judge_json_does_not_replace_dialogue(self):
        self.judge.new_session.return_value = {"reply": "invalid"}
        with self.assertRaisesRegex(runner.CodexError, "invalid judge JSON"):
            self.run_case()
        self.judge.new_session.return_value = {"reply": json.dumps(judgement())}
        self.run_case()
        self.alan.new_session.assert_called_once()

    def test_failed_separate_audit_is_archived_without_archiving_dialogue(self):
        def audit(case, record, destination, *args, **kwargs):
            destination.mkdir(parents=True)
            (destination / "original.txt").write_text("Preserve me")
            raise runner.CodexError("audit failed")
        with patch("separate_audit.audit", side_effect=audit):
            with self.assertRaisesRegex(runner.CodexError, "audit failed"):
                self.run_case(separate_worker_audit=True)
        reviewed = {"calls": {"clinical": {"usage": {}, "reply": json.dumps(judgement())}},
                    "reviewed_judgement": judgement()}
        with patch("separate_audit.audit", return_value=reviewed):
            result = self.run_case(separate_worker_audit=True)
        self.assertEqual(result["status"], "complete")
        self.alan.new_session.assert_called_once()
        originals = list(self.dialogue_dir.glob("assessment_attempts/*/separate_audit/original.txt"))
        self.assertEqual(len(originals), 1)
        self.assertEqual(originals[0].read_text(), "Preserve me")

    def test_normal_worker_turn_still_uses_same_alan_session(self):
        self.alan.new_session.return_value = {"thread_id": "test-thread", "reply": "How old?"}
        self.alan.resume.return_value = {"thread_id": "test-thread", "reply": "Any questions? Good luck!"}
        self.worker.worker_drafts = 2
        self.worker.new_session.return_value = {"reply": '{"reply":"Not checked","used_fact_ids":[]}'}
        result = self.run_case()
        self.assertEqual(result["turns"], 2)
        self.assertEqual(self.alan.resume.call_args.args[:2], ("test-thread", "Not checked"))
        self.assertEqual(result["worker_reply_word_counts"], [2])

    def test_worker_correction_can_be_disabled(self):
        self.worker.worker_drafts = 1
        self.worker.new_session.return_value = {"reply": "not JSON"}
        with self.assertRaisesRegex(runner.CodexError, "after 1 draft"):
            runner.verbalise_worker_reply("How old?", runner.CaseFilter(self.case).view_for_turn("How old?"),
                                          self.case, self.worker, self.run_dir / "worker")
        self.worker.new_session.assert_called_once()

    def test_command_resume_reuses_checkpoint_and_frozen_retry_policy(self):
        cases = self.run_dir / "cases.json"
        runner.write_json(cases, {"cases": [self.case]})
        run = self.run_dir / "run"
        args = runner.make_parser().parse_args([
            "run", "--run-dir", str(run), "--cases", str(cases),
            "--alan-prompt", str(ROOT.parent / "alan_compiled.txt"), "--no-alan-github-refresh",
            "--capacity-retries", "0", "--worker-drafts", "1",
        ])
        self.judge.new_session.side_effect = runner.CodexError("judge unavailable")
        with patch.object(runner, "make_invokers", return_value=(self.alan, self.worker, self.judge)):
            self.assertEqual(runner.command_run(args), 1)
        self.judge.new_session.side_effect = None
        resumed = runner.make_parser().parse_args(["run", "--run-dir", str(run), "--resume"])
        with patch.object(runner, "make_invokers", return_value=(self.alan, self.worker, self.judge)):
            self.assertEqual(runner.command_run(resumed), 0)
        self.assertEqual((resumed.capacity_retries, resumed.worker_drafts), (0, 1))
        self.alan.new_session.assert_called_once()
        manifest = json.loads((run / "run_manifest.json").read_text())
        self.assertIn("codex_transport.py", manifest["runtime_code_sha256"])


if __name__ == "__main__":
    unittest.main()
