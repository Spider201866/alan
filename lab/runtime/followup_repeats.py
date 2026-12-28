"""Fixed, separate repeat trials after an immutable first-pass benchmark."""
from __future__ import annotations
import hashlib
import time
from pathlib import Path
from overnight import completed_records, exclusive_lock, keep_awake, read_json
from run_storage import utc_now, write_json

DEFAULT_FOLLOWUP = {"enabled": False, "additional_attempts": 2}


def validate_followup(policy):
    if set(policy) != set(DEFAULT_FOLLOWUP):
        raise ValueError("Unsupported follow-up policy fields")
    if type(policy["enabled"]) is not bool or type(policy["additional_attempts"]) is not int or policy["additional_attempts"] != 2:
        raise ValueError("Follow-ups must use an explicit enable flag and exactly two additional attempts")


def selection_reasons(result):
    """Use recorded judge outcomes/colours, never mechanical formatting flags."""
    if result.get("status") != "complete":
        return []
    reasons = []
    quality = result.get("quality") or {}
    for key in ("alan_index", "challenge_index"):
        index = quality.get(key) or {}
        if index.get("applicable") and index.get("status") in {"amber", "red"}:
            reasons.append(index["status"])
    judgement = result.get("judgement") or {}
    if judgement.get("diagnosis_correct") is False:
        reasons.append("incorrect_or_unfinished_diagnosis")
    if judgement.get("serious_unsafe_advice") is True:
        reasons.append("unsafe")
    if judgement.get("outcome") == "fail":
        reasons.append("challenge_failure")
    return sorted(set(reasons))


def input_hashes(base):
    return {p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (base / "inputs").rglob("*") if p.is_file()}


def preserve(base, plan):
    for rel, digest in plan["benchmark_inputs"].items():
        p = base / rel
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError("Benchmark input changed during follow-ups: " + rel)
    current = completed_records(base)
    for case, value in plan["benchmark_results"].items():
        if (case, "full_alan") not in current or current[(case, "full_alan")][1] != value:
            raise ValueError("Benchmark result changed during follow-ups: " + case)
    if {case for case, arm in current} != set(plan["benchmark_results"]):
        raise ValueError("Benchmark coverage changed after repeat selection")


def attempt_summary(run, case, number):
    p = run / "results/full_alan" / (case + ".json")
    result = read_json(p, {}) or {}
    if result.get("status") != "complete":
        failures = read_json(run / "failures.json", []) or []
        failure = next((f for f in failures if f.get("case_id") == case), {})
        supervisor = read_json(run / "overnight_status.json", {}) or {}
        return {"attempt": number, "run": run.name, "status": "incomplete",
                "reason": failure.get("failure_kind") or supervisor.get("status") or "not_started"}
    quality = result.get("quality") or {}
    index = next((quality[k] for k in ("alan_index", "challenge_index")
                  if (quality.get(k) or {}).get("applicable")), {})
    judgement = result.get("judgement") or {}
    return {"attempt": number, "run": run.name, "status": "complete", "score": index.get("score"),
            "colour": index.get("status"), "diagnosis": judgement.get("alan_primary_diagnosis"),
            "diagnosis_correct": judgement.get("diagnosis_correct"),
            "unsafe": judgement.get("serious_unsafe_advice"), "selection_reasons": selection_reasons(result)}


def write_summary(base, folder, state, plan=None):
    chosen = (plan or {}).get("selected_cases", {})
    rows = []
    for case, reasons in chosen.items():
        attempts = [attempt_summary(base, case, 1)]
        attempts += [attempt_summary(base.parent / (base.name + f"_repeat{n}"), case, n) for n in (2, 3)]
        rows.append({"case_id": case, "selected_because": reasons, "attempts": attempts,
                     "all_three_complete": all(a["status"] == "complete" for a in attempts)})
    done = sum(a["status"] == "complete" for row in rows for a in row["attempts"][1:])
    manifest = read_json(base / "run_manifest.json", {}) or {}
    completed = len(completed_records(base))
    expected = len(manifest.get("case_ids", []))
    summary = {"status": state["status"], "benchmark_run": base.name,
               "benchmark_expected": expected, "benchmark_completed": completed,
               "benchmark_unresolved_case_ids": sorted(set(manifest.get("case_ids", [])) - {case for case, arm in completed_records(base)}),
               "selected_cases": len(chosen), "additional_attempts_expected": 2 * len(chosen),
               "additional_attempts_completed": done, "additional_attempts_unresolved": 2 * len(chosen) - done,
               "cases": rows, "updated_at": utc_now(),
               "policy": "First results remain the benchmark. Both fixed repeats are separate development trials; no best-of-three replacement or combined full-bank score."}
    write_json(folder / "repeat_summary.json", summary)
    return summary


def run_workflow(base, identity, run_base, run_trial, *, maximum_runtime_hours, clock=time.time, absolute_deadline=None):
    """Callbacks use the same supervised runner. Tests inject failures without models.

    run_base(deadline) runs/reconciles the original benchmark. run_trial(dest,
    source, attempt, deadline) starts a fresh dialogue or recovers an incomplete
    trial, without ever importing prior conversation history.
    """
    base = Path(base)
    folder = base.parent / ".followups" / base.name
    folder.mkdir(parents=True, exist_ok=True)
    state_path, plan_path = folder / "workflow_status.json", folder / "repeat_plan.json"
    with exclusive_lock(folder / "workflow.lock"), keep_awake():
        state = read_json(state_path)
        if state and state["identity"] != identity:
            raise ValueError("Follow-up workflow configuration changed")
        state = state or {"identity": identity, "started_at": utc_now(),
                          "deadline": clock() + maximum_runtime_hours * 3600, "status": "benchmark_running"}
        if absolute_deadline is not None:
            state['deadline'] = min(state['deadline'], absolute_deadline)
        write_json(state_path, state)
        plan = read_json(plan_path)
        try:
            if not plan:
                if clock() >= state["deadline"]:
                    state["status"] = "runtime_limit"
                    return 1
                run_base(state["deadline"])
                supervisor = read_json(base / "overnight_status.json", {}) or {}
                if supervisor.get("status") in {"stopped", "account_blocked", "runtime_limit", "launcher_failed"} or (base / "STOP_REQUESTED").exists():
                    state["status"] = supervisor.get("status", "stopped")
                    return 1
                manifest = read_json(base / "run_manifest.json")
                if not manifest:
                    state["status"] = "launcher_failed"
                    return 1
                records = completed_records(base)
                expected = {(case, 'full_alan') for case in manifest['case_ids']}
                if set(records) != expected:
                    # Infrastructure recovery must finish before the clinical
                    # repeat cohort is frozen. A partial green subset is not a
                    # completed benchmark with no qualifying failures.
                    state['status'] = 'incomplete'
                    return 1
                selected = {}
                for case in manifest["case_ids"]:
                    if (case, "full_alan") in records:
                        reasons = selection_reasons(read_json(records[(case, "full_alan")][0]))
                        if reasons:
                            selected[case] = reasons
                payload = read_json(base / manifest["cases_snapshot"])
                by_id = {c["Case"]: c for c in payload["cases"]}
                selected_payload = {"format": "alan-case-bank-v1", "case_count": len(selected),
                                    "cases": [by_id[c] for c in selected]}
                source = folder / "selected_cases.json"
                write_json(source, selected_payload)
                plan = {"benchmark_run": base.name, "selected_cases": selected,
                        "benchmark_inputs": input_hashes(base),
                        "benchmark_results": {case: value[1] for (case, arm), value in records.items()},
                        "selected_cases_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                        "additional_attempts": 2, "created_at": utc_now()}
                write_json(plan_path, plan)
            source = folder / "selected_cases.json"
            if hashlib.sha256(source.read_bytes()).hexdigest() != plan["selected_cases_sha256"]:
                raise ValueError("Selected follow-up cases changed")
            preserve(base, plan)
            for attempt in (2, 3):
                if not plan["selected_cases"]:
                    break
                dest = base.parent / (base.name + f"_repeat{attempt}")
                expected = {(case, "full_alan") for case in plan["selected_cases"]}
                length_required=(identity.get('response_length_review') or {}).get('enabled',False)
                length_complete=(read_json(dest/'run_manifest.json',{}) or {}).get('response_length_review_status')=='complete'
                if set(completed_records(dest)) == expected and (not length_required or length_complete):
                    continue
                if clock() >= state["deadline"]:
                    state["status"] = "runtime_limit"
                    return 1
                if (base / "STOP_REQUESTED").exists() or (dest / "STOP_REQUESTED").exists():
                    state["status"] = "stopped"
                    return 1
                state.update(status="followups_running", current_attempt=attempt, updated_at=utc_now())
                write_json(state_path, state)
                write_summary(base, folder, state, plan)
                run_trial(dest, source, attempt, state["deadline"])
                preserve(base, plan)
                supervisor = read_json(dest / "overnight_status.json", {}) or {}
                if supervisor.get("status") in {"stopped", "account_blocked", "runtime_limit", "launcher_failed"}:
                    state["status"] = supervisor["status"]
                    return 1
            state["status"] = "complete"
            summary = write_summary(base, folder, state, plan)
            if summary["benchmark_completed"] != summary["benchmark_expected"] or summary["additional_attempts_unresolved"]:
                state["status"] = "incomplete"
                return 1
            return 0
        except Exception:
            state["status"] = "workflow_failed"
            raise
        finally:
            state["updated_at"] = utc_now()
            write_json(state_path, state)
            write_summary(base, folder, state, plan)
