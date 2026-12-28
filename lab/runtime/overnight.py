"""Bounded infrastructure recovery. Clinical results are never selected for retry."""
from __future__ import annotations
import contextlib
import ctypes
import hashlib
import os
import subprocess
import time
from pathlib import Path
from run_storage import read_json, retry_sharing, utc_now, write_json

DEFAULT_POLICY = {
    "maximum_passes": 3, "recovery_delays_seconds": [300, 600],
    "stall_seconds": 600, "maximum_runtime_hours": 12,
    "consecutive_transport_failure_limit": 3,
}


def validate_policy(policy):
    for name in ("maximum_passes", "stall_seconds", "maximum_runtime_hours", "consecutive_transport_failure_limit"):
        if type(policy.get(name)) is not int or policy[name] < 1:
            raise ValueError(f"Overnight {name} must be a positive integer")
    delays = policy.get("recovery_delays_seconds")
    if not isinstance(delays, list) or len(delays) < policy["maximum_passes"] - 1 or any(type(n) is not int or n < 0 for n in delays):
        raise ValueError("Supply a non-negative recovery delay for each additional pass")


@contextlib.contextmanager
def exclusive_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0"); handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another overnight launcher owns this run") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def keep_awake():
    if os.name != "nt":
        yield; return
    kernel = ctypes.windll.kernel32
    kernel.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
    kernel.SetThreadExecutionState.restype = ctypes.c_uint32
    previous = kernel.SetThreadExecutionState(0x80000001)
    if not previous:
        raise OSError("Could not request temporary system-sleep prevention")
    try:
        yield
    finally:
        kernel.SetThreadExecutionState(previous)


def kill_owned_tree(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=30)
    else:
        import signal
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill(); process.wait(timeout=10)


def completed_records(run_dir):
    completed = {}
    for path in (run_dir / "results").glob("*/*.json"):
        result = read_json(path)
        if not isinstance(result, dict) or result.get("status") != "complete":
            continue
        key = (str(result["case_id"]), str(result["arm"]))
        if key in completed:
            raise ValueError("Duplicate completed case/arm result")
        completed[key] = (path, hashlib.sha256(retry_sharing(path.read_bytes)).hexdigest())
    return completed


def recovery_selection(expected, completed, failures, *, interrupted=False):
    failed = {(f["case_id"], f.get("arm", "full_alan")): f for f in failures}
    def cancelled(failure):
        error = str(failure.get('error', ''))
        return error.startswith('RunStopped(') or error in {
            repr(InterruptedError('Run stopped before the next model call')),
            repr(InterruptedError('Run stopped while waiting between model calls'))}
    return sorted({case for case, arm in expected if (case, arm) not in completed
                   and (failed.get((case, arm), {}).get("retryable") is True
                        or (interrupted and ((case, arm) not in failed
                            or cancelled(failed[(case, arm)]))))})


def reconcile(run_dir, expected, failures):
    records = completed_records(run_dir)
    expected = set(expected)
    if set(records) - expected:
        raise ValueError("Unexpected completed results outside the frozen case set")
    failed = {(f["case_id"], f.get("arm", "full_alan")): f for f in failures}
    unresolved = []
    for case, arm in sorted(expected - set(records)):
        failure = failed.get((case, arm), {})
        unresolved.append({"case_id": case, "arm": arm,
                           "reason": failure.get("failure_kind", "interrupted_or_not_started"),
                           "detail": failure.get("error", "No complete assessment was recorded")})
    receipt = {"expected": len(expected), "completed": len(records),
               "unresolved": unresolved, "all_accounted_for": len(records) + len(unresolved) == len(expected),
               "status": "complete" if not unresolved else "incomplete"}
    write_json(run_dir / "reconciliation.json", receipt)
    return receipt


def latest_activity(run_dir, log):
    paths = [log, run_dir / "run_manifest.json"]
    for name in ("live_state.json", "last.txt", "dialogue.json"):
        paths.extend((run_dir / "calls").rglob(name))
    return max((p.stat().st_mtime for p in paths if p.exists()), default=0)


def supervise(run_dir, expected, command_for, *, policy=None, resume=False,
              process_factory=subprocess.Popen, clock=time.time, sleep=time.sleep, absolute_deadline=None):
    """Run isolated child passes and record every remaining case, including outages.

    command_for(action, recovery_ids) must launch the same frozen runner. A child
    always restores its original model, prompt, schema and retry settings on resume.
    """
    policy = dict(DEFAULT_POLICY if policy is None else policy)
    validate_policy(policy)
    run_dir = Path(run_dir)
    expected = set(expected)
    if not expected:
        raise ValueError("No expected cases")
    state_path = run_dir / "overnight_status.json"
    if not resume and run_dir.exists() and any(run_dir.iterdir()):
        raise ValueError("Run already exists; use resume without replacing results")
    if resume and not (run_dir / "run_manifest.json").is_file():
        raise ValueError("Cannot resume without the original run manifest")
    if (run_dir / "STOP_REQUESTED").exists():
        raise ValueError("Stop is still requested; do not silently resume")
    run_dir.mkdir(parents=True, exist_ok=True)
    old = read_json(state_path, {}) or {}
    identity = sorted([list(pair) for pair in expected])
    if old and (old.get("expected") != identity or old.get("policy") != policy):
        raise ValueError("Overnight configuration changed")
    preserved = completed_records(run_dir)
    deadline = old.get("deadline", clock() + policy["maximum_runtime_hours"] * 3600)
    if absolute_deadline is not None:
        deadline = min(deadline, absolute_deadline)
    ledger = old or {"started_at": utc_now(), "expected": identity, "policy": policy,
                     "deadline": deadline, "passes": []}
    ledger["deadline"] = deadline
    action = "resume" if resume else "run"
    history = read_json(run_dir / "failures.json", []) or []
    selected = recovery_selection(expected, preserved, history, interrupted=True) if resume else []
    status = "running"
    with exclusive_lock(run_dir / "supervisor.lock"), keep_awake():
        planned_pauses = sum(bool(p.get('authorised_operational_pause')) for p in ledger['passes'])
        for number in range(len(ledger["passes"]) + 1, policy["maximum_passes"] + planned_pauses + 1):
            recovery_number = number - planned_pauses
            if clock() >= deadline:
                status = "runtime_limit"; break
            if action == "resume" and not selected:
                status = "complete" if len(preserved) == len(expected) else "needs_review"; break
            ledger.update(status="running", recovery_case_ids=selected, updated_at=utc_now())
            write_json(state_path, ledger)
            log = run_dir / f"overnight_pass_{number:02d}.log"
            record = {"pass": number, "action": action, "case_ids": selected, "started_at": utc_now()}
            ledger["passes"].append(record)
            write_json(state_path, ledger)
            interrupted = False
            process = None
            with log.open("w", encoding="utf-8", newline="\n") as stream:
                try:
                    process = process_factory(command_for(action, selected), stdout=stream, stderr=subprocess.STDOUT,
                                              start_new_session=os.name != "nt")
                    record['runner_pid'] = getattr(process, 'pid', None)
                    write_json(state_path, ledger)
                    while process.poll() is None:
                        if clock() >= deadline:
                            status = "runtime_limit"; interrupted = True; kill_owned_tree(process); break
                        if (run_dir / "STOP_REQUESTED").exists():
                            status = "stopped"
                            # The runner observes this after the current reply.
                            # Keep a bound in case that process stops responding.
                            stop_seen = record.setdefault("stop_seen", clock())
                            if clock() - stop_seen >= policy["stall_seconds"]:
                                interrupted = True; kill_owned_tree(process); break
                        if clock() - latest_activity(run_dir, log) > policy["stall_seconds"]:
                            interrupted = True; kill_owned_tree(process); break
                        sleep(2)
                    record.update(exit_code=process.returncode, interrupted=interrupted, finished_at=utc_now())
                finally:
                    if process is not None and process.poll() is None:
                        kill_owned_tree(process)
            for path, digest in preserved.values():
                if not path.is_file() or hashlib.sha256(retry_sharing(path.read_bytes)).hexdigest() != digest:
                    raise ValueError("A completed result changed during recovery")
            if not (run_dir / "run_manifest.json").exists():
                status = "launcher_failed"; break
            latest = read_json(run_dir / "failures.json", []) or []
            record["failures"] = latest
            # Old non-transient failures remain explicit even when a later pass
            # only attempts a different, retryable subset.
            by_key = {(f["case_id"], f.get("arm", "full_alan")): f for f in history + latest}
            history = list(by_key.values())
            preserved = completed_records(run_dir)
            if len(preserved) == len(expected):
                status = "complete"; break
            if status in {"stopped", "runtime_limit"}:
                break
            if any(f.get("failure_kind") in {"quota", "authentication"} for f in latest):
                status = "account_blocked"; break
            interrupted = interrupted or (process.returncode != 0 and not latest)
            selected = recovery_selection(expected, preserved, history, interrupted=interrupted)
            if not selected:
                status = "needs_review"; break
            if recovery_number == policy["maximum_passes"]:
                status = "recovery_exhausted"; break
            ledger.update(status="waiting_to_recover", recovery_case_ids=selected, updated_at=utc_now())
            write_json(state_path, ledger)
            delay_until = clock() + policy["recovery_delays_seconds"][recovery_number - 1]
            while clock() < min(delay_until, deadline) and not (run_dir / "STOP_REQUESTED").exists():
                sleep(max(0, min(2, delay_until - clock(), deadline - clock())))
            if (run_dir / "STOP_REQUESTED").exists():
                status = "stopped"; break
            action = "resume"
        else:
            status = "recovery_exhausted"
        coverage = reconcile(run_dir, expected, history)
        ledger.update(status=status, updated_at=utc_now(), finished_at=utc_now(), reconciliation=coverage)
        write_json(state_path, ledger)
    return 0 if status == "complete" and not coverage["unresolved"] else 1
