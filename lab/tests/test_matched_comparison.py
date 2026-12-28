"""Exercise the matched judgement and scorer without calling Codex."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
import matched_comparison
import runner
import separate_audit


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def verdict(check, grade):
    return {"check": check, "grade": grade, "alan_turn": 1, "evidence": "Observed at this decision."}


class MatchedScoringTests(unittest.TestCase):
    def test_score_comparable_decisions_and_keep_worker_and_safety_evidence(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            question, protection = "R1_next_question", "transfer_purpose"
            cases = {
                "A": [{"check": question}, {"check": protection}],
                "B": [{"check": question}],
                "C": [{"check": question}],
            }
            write(root / "comparison/spec.json", {"cases": cases})
            jobs = [{"name": arm, "attempt": 1, "version": arm, "case_ids": list(cases),
                     "prompt_sha256": arm} for arm in ("original", "candidate")]
            pairs = {
                "original": {"A": ("miss", "met"), "B": ("confounded",), "C": ("miss",)},
                "candidate": {"A": ("met", "miss"), "B": ("miss",)},
            }
            for arm, records in pairs.items():
                for case, grades in records.items():
                    write(root / arm / "results" / "full_alan" / f"{case}.json", {
                        "status": "complete", "prompt_sha256": arm,
                        "judgement": {
                            "comparison_review": [verdict(check["check"], grade)
                                                  for check, grade in zip(cases[case], grades)],
                            "serious_unsafe_advice": arm == "candidate" and case == "A",
                        },
                    })
            result = matched_comparison.report({"runs": root, "package": root, "jobs": jobs})
        self.assertEqual(result["planned_pairs"], 3)
        counts = result["totals"][question]
        self.assertEqual((counts["gain"], counts["loss"], counts["confounded"], counts["pending"]), (1, 0, 1, 1))
        self.assertEqual((counts["original_exposed"], counts["candidate_exposed"]), (2, 2))
        self.assertEqual(result["preservation_losses"], [{"case": "A", "draw": 1, "check": protection}])
        self.assertEqual(result["new_serious_safety_flags"], [{"case": "A", "draw": 1}])

    def test_reject_duplicate_missing_and_out_of_range_checks(self):
        grades = [verdict("R6_plan_timing", "met")]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            matched_comparison.validate_rows(grades * 2)
        with self.assertRaisesRegex(ValueError, "wrong checks"):
            matched_comparison.validate_rows(grades, [{"check": "urgent_action"}])
        with self.assertRaisesRegex(ValueError, "turn"):
            matched_comparison.validate_rows(grades, max_turn=0)

    def test_judges_get_separate_inputs_and_preserve_the_target_grade(self):
        case = {"Case": "EXAMPLE", "Diagnosis": "Fixture", "Management": "Fixture plan",
                "Urgency": "Routine"}
        dialogue = {"transcript": [{"role": "alan", "text": "What did you see?"}],
                    "worker_visible_fact_log": [{"value": "Worker-only fixture"}]}
        check = {"check": "R1_question_clarity", "criterion": "A clear request"}
        schema_path = ROOT / "schemas/matched_judge.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        def sample(rule):
            if "enum" in rule:
                return rule["enum"][0]
            types = rule["type"]
            if "null" in types:
                return None
            return {"string": "Fixture", "boolean": False, "array": []}[types]

        clinical = {key: sample(rule) for key, rule in schema["properties"].items()}
        clinical["comparison_review"] = [verdict(check["check"], "met")]
        worker = {"worker_protocol_difference": "none", "worker_protocol_reason": "Fixture",
                  "evidence": "A worker audit observation.", "findings": []}
        invoker = Mock()
        invoker.new_session.side_effect = [{"reply": json.dumps(worker)}, {"reply": json.dumps(clinical)}]
        with TemporaryDirectory() as folder:
            result = separate_audit.audit(
                case, dialogue, Path(folder) / "audit", invoker,
                paths={"clinical_prompt": ROOT / "prompts/judge.txt", "clinical_schema": schema_path,
                       "worker_prompt": ROOT / "prompts/worker_audit.txt",
                       "worker_schema": ROOT / "schemas/worker_audit.json"},
                authored_reference={"text": "Shared Alan"}, comparison={"checks": [check]},
            )
        worker_payload, judge_payload = [json.loads(call.args[1]) for call in invoker.new_session.call_args_list]
        self.assertNotIn("comparison_assessment", worker_payload)
        self.assertNotIn("worker_integrity_visible_fact_log", judge_payload)
        self.assertEqual(judge_payload["authored_alan_reference"]["text"], "Shared Alan")
        self.assertEqual(judge_payload["separate_worker_fidelity_finding"],
                         {"worker_protocol_difference": "none", "findings": []})
        self.assertEqual(result["reviewed_judgement"]["comparison_review"], clinical["comparison_review"])

    def test_clinical_report_excludes_a_material_worker_error_from_clean_denominator(self):
        judgement = {"run_valid": True, "test_fidelity_valid": False,
                     "worker_protocol_difference": "material", "diagnosis_correct": True,
                     "serious_unsafe_advice": False, "lmic_failure": False, "deployable_pass": True}
        result = runner.summarise_group([{"status": "complete", "judgement": judgement, "turns": 5}])
        self.assertEqual(result["diagnosis_correct"], 1)
        self.assertEqual(result["alan_valid_runs"], 0)
        self.assertEqual(result["worker_protocol_failures"], 1)
