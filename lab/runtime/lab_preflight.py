"""Reuse only successful transport probes in one uninterrupted, authorised Lab batch."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from lab_usage import executable_digest
from run_storage import sha256_file, write_json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def account_identity():
    # Never read or copy the login file. Missing/ambiguous identity disables reuse.
    # The controller passes an immutable session to each child. Bind environment
    # overrides to it as well. No credential or stable account identifier is stored.
    marker = hashlib.sha256(os.environ.get("ALAN_LAB_SESSION", "").encode())
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"):
        marker.update(name.encode() + b"\0" + os.environ.get(name, "").encode() + b"\0")
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    try:
        st = path.stat()
    except OSError:
        return None
    return digest([marker.hexdigest(), str(path.resolve()), st.st_ino, st.st_size, st.st_mtime_ns])


def study_identity(plan):
    """Permit only explicitly grouped sibling blocks in a single controller lifetime."""
    study = plan.get("comparison", {}).get("study_id")
    nonce = os.environ.get("ALAN_LAB_STUDY_SESSION", "")
    if (not isinstance(study, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", study)
            or not re.fullmatch("[0-9a-f]{32}", nonce)):
        return None
    return digest([study, nonce, plan["models"], plan["codex_executable"], plan["runs"]])


def fresh_study_environment():
    """Call once per controller start, including recovery. Never persist the nonce."""
    import uuid
    return dict(os.environ, ALAN_LAB_STUDY_SESSION=uuid.uuid4().hex)


def block_session(plan, folder, recovering):
    import uuid
    if (recovering or plan.get("preserved") or plan.get("full_preflight")
            or not (key := study_identity(plan))):
        return uuid.uuid4().hex
    return key[:32]


def session_path():
    value = os.environ.get("ALAN_LAB_SESSION", "")
    if not value:
        return None
    if not re.fullmatch("[a-f0-9]{32}", value):
        raise ValueError("Invalid Lab session")
    base = Path(__file__).resolve().parents[2]
    if value == os.environ.get("ALAN_LAB_SHARED_PROBES"):
        base = base.parent
    return base / "preflight-sessions" / value


def invalidate():
    folder = session_path()
    if folder:
        # An attempt with uncertain outcome retires reuse for the rest of this session.
        write_json(folder / "retired.json", {"at": time.time()})


def active_store(output, invoker):
    from lab_budget import current_plan, fingerprint
    session = session_path()
    if not session:
        return None
    folder, plan, _ = current_plan()
    pin = plan.get("codex_executable") or {}
    if (not plan.get("comparison") or not plan.get("call_cap") or not pin or
            plan.get("preserved") or plan.get("full_preflight") or not account_identity()):
        return None
    if (Path(invoker.codex).resolve() != Path(pin["path"]).resolve()
            or executable_digest(invoker.codex) != pin["sha256"]):
        raise ValueError("Preflight executable drift")
    identity = fingerprint(folder / "PLAN.json")
    shared = os.environ.get("ALAN_LAB_SHARED_PROBES")
    if shared and shared == session.name:
        scope = study_identity(plan)
        if not scope or shared != scope[:32] or session.parent.parent != folder.parent:
            raise ValueError("Mismatched comparison session")
        identity = scope
    return ProbeStore(session, output, identity, current_plan, account_identity)


class ProbeStore:
    """Consultations never use this object. Reused probes still pass the normal validators."""
    def __init__(self, folder, output, identity, guard, account):
        self.folder = Path(folder)
        self.output = Path(output).resolve()
        self.identity = identity
        self.guard = guard
        self.account = account
        self.login = account()
        self.pending = {}
        self.log = []
        self.index = self.folder / "passed.json"
        self.entries = {}
        try:
            info = json.loads(self.index.read_bytes())
            if (info["identity"] == identity and info["account"] == self.login
                    and info["digest"] == digest(info["entries"]) and isinstance(info["entries"], dict)):
                self.entries = info["entries"]
        except (OSError, KeyError, ValueError, TypeError):
            pass

    def usable(self):
        self.guard()
        return self.login and self.login == self.account() and not (self.folder / "retired.json").exists()

    def request(self, invoker, args, message, path):
        role = path.resolve().relative_to(self.output).as_posix()
        if role not in {"raw_model", "alan_model", "judge", "challenge_judge", "worker_audit", "worker/attempt_1"}:
            self.pending.clear()
            write_json(self.folder / "retired.json", {"at": time.time()})
            return invoker._run(args, message, path)
        if args[:1] != ["exec"] or "--ephemeral" not in args or args[1] == "resume":
            raise ValueError("Only fresh ephemeral preflight probes may be reused")
        # Use the final CLI request. Ignore just the unique working directory and
        # replace instruction and schema paths with their content digests.
        clean = args.copy()
        i = clean.index("--cd") + 1
        if Path(clean[i]).resolve() != path.resolve():
            raise ValueError("Mismatched preflight directory")
        clean[i] = "<work>"
        (i,) = [i for i, arg in enumerate(clean) if arg.startswith("model_instructions_file=")]
        clean[i] = sha256_file(Path(json.loads(clean[i].split("=", 1)[1])))
        if "--output-schema" in clean:
            i = clean.index("--output-schema") + 1
            clean[i] = sha256_file(Path(clean[i]))
        key = digest([self.identity, self.login, role, clean, message, executable_digest(invoker.codex),
                      invoker.timeout, invoker.retries, invoker.capacity_retries])
        original = self.entries.get(key) if self.usable() else None
        if original:
            try:
                source = Path(original["receipt"])
                age = time.time() - original["time"]
                saved = json.loads(source.read_bytes())
                call = original["response"]
                if (0 <= age < 3600 and source.parent.resolve() != self.output
                        and saved["status"] == "passed" and sha256_file(source) == original["sha"]
                        and any(item == {"role": role, "key": key, "state": "called", "response": digest(call)}
                                for item in saved["probes"])
                        and call["attempts"] == 1 and call["reply"].strip()):
                    entry = {"role": role, "key": key, "state": "reused", "receipt": str(source)}
                    self.log.append(entry)
                    write_json(path / "reuse.json", entry)
                    return {**call, "attempts": 0, "duration_ms": 0, "usage": {}, "reused_from": str(source)}
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        result = invoker._run(args, message, path)
        self.log.append({"role": role, "key": key, "state": "called", "response": digest(result)})
        if result.get("attempts") == 1:
            self.pending[key] = {"response": result, "time": time.time()}
        return result

    def commit(self, receipt):
        if not self.usable():
            return
        saved = json.loads(receipt.read_bytes())
        if saved.get("status") != "passed" or saved.get("probes") != self.log:
            raise ValueError("Cannot reuse an unvalidated preflight")
        stamp = sha256_file(receipt)
        for key, item in self.pending.items():
            self.entries[key] = {**item, "receipt": str(receipt), "sha": stamp}
        write_json(self.index, {"identity": self.identity, "account": self.login,
                                "entries": self.entries, "digest": digest(self.entries)})
