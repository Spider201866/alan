"""Exercise the published configuration and input boundaries without a live runner."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB))
import harness
from run_contract_guard import digest
from response_contracts import assessment_root


class Distribution(unittest.TestCase):
    def test_no_unspecified_live_selection(self):
        with redirect_stderr(io.StringIO()), patch.object(harness, "resolve_codex") as resolve:
            for command in ("run", "overnight"):
                with self.assertRaises(SystemExit):
                    harness.main([command])
            resolve.assert_not_called()

    def test_all_openings_bind_to_the_same_judge(self):
        bank = LAB / "data/edition_2_9"
        with patch.object(harness, "resolve_codex") as resolve:
            for source in sorted(bank.glob("cases*.json")):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(harness.main(["check", "--case-bank", str(source)]), 0)
                self.assertIn("alan-diagnosis-care-v8.2", output.getvalue())
                self.assertIn("Opening form: " + source.name, output.getvalue())
                self.assertIn("judge gpt-6.3-astra high prompt " + digest(bank / "comparison/judge.txt")[:12],
                              output.getvalue())
            resolve.assert_not_called()

    def test_selected_inputs_keep_the_edition_and_reject_changed_facts(self):
        config = harness.load_config()
        source = LAB / config["case_bank"]
        selected = harness.select_cases(harness.load_explicit_cases(source), "EYE-001,EXT-E01")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            data = dict(cases=selected, edition=json.loads(source.read_bytes())["edition"],
                        source_case_bank_sha256=digest(source))
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(assessment_root(LAB, path), source.parent)
            args = harness.engine_arguments(config, "run", path, Path(tmp) / "output")
            parsed = harness.runner.make_parser().parse_args(args)
            self.assertEqual(Path(parsed.alan_prompt), LAB.parent / "alan_compiled.txt")
            self.assertFalse(parsed.refresh_alan_github)
            self.assertEqual(Path(parsed.worker_prompt), LAB / "prompts/health_worker.txt")
            selected[0]["Age"] = 101
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "differs"):
                assessment_root(LAB, path)

    def test_runtime_snapshot_is_complete(self):
        for name in harness.runner.RUNTIME_FILES:
            self.assertTrue((LAB / "runtime" / name).is_file(), name)
        import run_contract_guard
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "EVALUATION_RUN_CONTRACT.json").write_text(
                json.dumps({"live_runs": {"authorised": False}}), encoding="utf-8")
            with self.assertRaises((ValueError, RuntimeError)):
                run_contract_guard.assert_live_allowed(root)
