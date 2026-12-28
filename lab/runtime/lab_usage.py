"""Count attempts separately from usage. Raw CLI evidence is always retained."""
from __future__ import annotations

import json
from pathlib import Path
from functools import lru_cache
from run_storage import sha256_file

# Confirmed against the CLI's per-turn and thread totals on all 15 worker-check turns.
THREAD_TOTAL_BUILDS = {
    "592e4116302d6db45eebcdabd1fc7d264e28f6fb68a26a8b1d75bbc8022766b6",
    # 17 December 2026. All 321 raw totals and last-turn counters agreed in 64 threads.
    "936f05bae8f0ec31aa43ca681b6fa026ee1a5ed89feff92b106a7b91a1650dee",
}
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")


@lru_cache(maxsize=4)
def _digest(path, identity):
    return sha256_file(path).lower()


def executable_digest(path):
    path = Path(path).resolve()
    st = path.stat()
    return _digest(path, (st.st_ino, st.st_size, st.st_mtime_ns))


def delta(raw, previous=None):
    previous = dict.fromkeys(FIELDS, 0) if previous is None else previous
    for value in (previous, raw):
        if not isinstance(value, dict) or any(type(value.get(k)) is not int or value[k] < 0 for k in FIELDS):
            return None
    result = {key: raw[key] - previous[key] for key in FIELDS}
    if min(result.values()) < 0 or result["cached_input_tokens"] > result["input_tokens"] or (
            result["reasoning_output_tokens"] > result["output_tokens"]):
        return None
    return result


def account_turns(calls, executable):
    """Normalise a single fresh conversation. Never subtract across threads or guess a reset."""
    known = executable in THREAD_TOTAL_BUILDS
    before = None
    thread = None
    for number, call in enumerate(calls, 1):
        raw = call["reported_usage"] = call.get("usage") or {}
        current = call.get("thread_id")
        if number == 1:
            thread = current
        separate = number == 1
        valid = call.get("turn") == number and (separate or (known and thread and current == thread and before))
        usage = delta(raw, before) if valid else None
        call["usage"] = usage or {}
        call["usage_basis"] = ("fresh" if separate else "thread_delta") if usage else "unknown"
        before = raw if usage else None


def totals(calls):
    result = dict.fromkeys(FIELDS, 0)
    result.update(attempts=0, unknown_attempts=0)
    for call in calls:
        count = call.get("attempts", 1)
        if type(count) is not int or count < 1:
            # Old and simulated receipts can omit the attempt count. Flag it and
            # let the authoritative slot ledger supply the billable total.
            result["unknown_attempts"] += 1
            continue
        used = delta(call.get("usage"))
        result["attempts"] += count
        result["unknown_attempts"] += count - int(used is not None)
        if used:
            for field in FIELDS:
                result[field] += used[field]
    result["complete"] = not result["unknown_attempts"]
    return result


def result_usage(results):
    """Successful dialogue and assessment records only. Extra retries are tracked by the ledger."""
    calls = []
    for row in results:
        for call in row.get("model_calls", []):
            # Unversioned old resumes may contain thread totals.
            calls.append(call if call.get("usage_basis") or call.get("turn") == 1 else {**call, "usage": {}})
        calls.extend(row.get("worker_calls", []))
        calls.append(row.get("judge_call") or {})
        worker = (row.get("separate_worker_audit") or {}).get("calls", {}).get("worker")
        challenge = (row.get("challenge_worker_audit") or {}).get("call")
        if worker or challenge:
            calls.append(worker or challenge)
    return totals(calls)


def ledger_usage(folder, executable):
    """Include preflight, retries, interrupted attempts and additional judges in slot order."""
    ledger = Path(folder) / "call-ledger"
    records = []
    threads = {}
    for index, slot in enumerate(sorted(ledger.glob("*.slot")), 1):
        if slot.stem != f"{index:04d}":
            raise ValueError("Gap in call ledger")
        records.append({})
        resume = None
        try:
            entry = json.loads(slot.read_bytes())
            if entry["n"] != index:
                raise ValueError("Wrong slot number")
            if entry.get('accounting') == 'per-slot-v1':
                item = json.loads(slot.with_suffix('.usage').read_bytes())
                if item['n'] != index:
                    raise ValueError("Usage receipt has the wrong slot")
                resume = item['resume']
                thread, raw = item['thread'], item['usage']
            else:
                # Frozen older studies have the original event logs only.
                path = Path(entry["location"])
                args = json.loads((path / "invocation.json").read_bytes())["arguments"]
                lines = (path / f"events_attempt_{entry['attempt']}.jsonl").read_text(encoding="utf8").splitlines()
                events = [json.loads(line) for line in lines if line.strip()]
                thread, = [e["thread_id"] for e in events if e["type"] == "thread.started"]
                raw, = [e["usage"] for e in events if e["type"] == "turn.completed"]
                resume = args[-1] if args[:2] == ["exec", "resume"] else None
            resumed = resume is not None
            if resumed and isinstance(resume, str) and resume != thread:
                threads.pop(resume, None)
            if not thread or (resumed and (executable not in THREAD_TOTAL_BUILDS or
                                           resume != thread or thread not in threads)):
                continue
            if not resumed and thread in threads:
                raise ValueError("Reused independent session")
            used = delta(raw, threads.get(thread))
            if used:
                records[-1]["usage"] = used
                threads[thread] = raw
            else:
                threads.pop(thread, None)
        except (OSError, KeyError, TypeError, ValueError, IndexError):
            # A missing counter must not inflate a later turn in this thread.
            if isinstance(resume, str):
                threads.pop(resume, None)
            elif resume is None:
                threads.clear()  # No trustworthy identity for the missing receipt.
            # An unresolved reservation still costs one slot. Never treat it as a refund.
            continue
    return totals(records)
