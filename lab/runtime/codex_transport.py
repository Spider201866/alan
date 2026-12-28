"""Isolated Codex CLI calls with explicit retry limits and durable call evidence."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import time
import re
from pathlib import Path
from typing import Any
from run_storage import write_json
from call_pacing import slot


def compact_role_message(message: str) -> str:
    """Serialise the harness's structured inputs. Never shorten a field or a dialogue."""
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("Duplicate key in role payload")
        return obj

    data = json.loads(message, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("A structured role input must be an object")
    # A stable initial segment allows provider prefix reuse. Keep the transcript
    # and all fact lists in their original order, including repeated items.
    if "authored_alan_reference" in data:
        data = {"authored_alan_reference": data.pop("authored_alan_reference"), **data}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class CodexError(RuntimeError):
    def __init__(self, message, *, failure_kind="unknown"):
        super().__init__(message)
        self.failure_kind = failure_kind
        # A rejected draft already exhausted its in-turn correction allowance.
        # Replaying the consultation would silently give it another allowance.
        self.retryable = failure_kind in {"timeout", "connection", "capacity", "service"}


def transport_failure_kind(message: str) -> str:
    """Classify transport errors only, never the clinical contents of a reply."""
    text = message.lower()
    if any(part in text for part in ("usage limit", "insufficient_quota", "quota exceeded", "out of credits")):
        return "quota"
    if re.search(r"\b(?:401|403)\b", text) or any(part in text for part in (
            "authentication", "invalid_api_key", "not logged in", "login required", "sign in required")):
        return "authentication"
    if "at capacity" in text:
        return "capacity"
    if any(part in text for part in ("connection reset", "connection refused", "failed to connect",
            "network is unreachable", "error sending request", "stream disconnected",
            "stream ended", "unexpected eof", "connection timed out", "transport error")):
        return "connection"
    if re.search(r"\b(?:429|502|503|504)\b", text) or any(part in text for part in (
            "temporarily unavailable", "service unavailable", "internal server error", "rate limit")):
        return "service"
    return "unknown"


def transport_error_evidence(stdout: str, stderr: str) -> str:
    errors = [stderr]
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") in {"error", "turn.failed"}:
            errors.append(json.dumps(event))
    return "\n".join(errors)


class RunStopped(CodexError):
    pass


def resolve_codex():
    if os.name == "nt":
        return shutil.which("codex.exe") or shutil.which("codex.cmd")
    return shutil.which("codex")


def safe_capacity_failure(stdout: str) -> bool:
    """Retry only explicit capacity rejection with no generated item or completed turn."""
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    if any(e.get("type") in {"turn.completed", "item.started", "item.updated", "item.completed"} for e in events):
        return False
    return any(e.get("type") in {"error", "turn.failed"} and
               "at capacity" in json.dumps(e).lower() for e in events)


class CodexInvoker:
    @staticmethod
    def isolation_arguments() -> list[str]:
        # --ignore-rules concerns execpolicy, not AGENTS.md. Apply this on
        # every call, including resume, so project text cannot enter the case.
        return ["--config", "project_doc_max_bytes=0"]

    def __init__(self, model: str, reasoning: str, timeout: int, retries: int,
                 *, capacity_retries: int = 3, worker_drafts: int = 2) -> None:
        if retries < 0 or capacity_retries < 0 or worker_drafts < 1:
            raise ValueError("Retry counts must be non-negative and worker drafts positive")
        self.model = model
        self.reasoning = reasoning
        self.timeout = timeout
        self.retries = retries
        self.capacity_retries = capacity_retries
        self.worker_drafts = worker_drafts
        self.compact_role_input = False
        self.codex = resolve_codex()
        if not self.codex:
            raise CodexError("Could not find codex or codex.cmd on PATH")

    def _run(
        self,
        arguments: list[str],
        input_text: str,
        call_dir: Path,
        retries: int | None = None,
    ) -> dict[str, Any]:
        call_dir.mkdir(parents=True, exist_ok=True)
        retry_count = self.retries if retries is None else retries
        capacity_limit = getattr(self, "capacity_retries", 3)
        write_json(call_dir / "invocation.json", {
            "arguments": arguments,
            "user_message": input_text,
            "input_isolation": "no-project-instructions-v1",
            "retry_policy": {"ordinary": retry_count, "capacity": capacity_limit},
        })
        last_path = call_dir / "last.txt"
        started = time.perf_counter()
        last_error = ""
        failure_kind = "unknown"
        ordinary_retries = 0
        capacity_retries = 0
        for attempt in range(1 + retry_count + capacity_limit):
            if last_path.exists():
                last_path.unlink()
            command = [self.codex, *arguments, "--output-last-message", str(last_path), "-"]
            try:
                with slot(call_dir) as pacing_feedback:
                    from lab_budget import reserve_if_capped, finish
                    reservation = reserve_if_capped(call_dir, attempt + 1)
                    completed = subprocess.run(
                        command,
                        input=input_text,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=self.timeout,
                        check=False,
                        cwd=str(call_dir),
                        env=os.environ.copy(),
                    )
                    if pacing_feedback is not None:
                        usable = completed.returncode == 0 and last_path.is_file() and bool(last_path.read_text(encoding='utf-8').strip())
                        pacing_feedback['outcome'] = ('success' if usable else transport_failure_kind(
                            transport_error_evidence(completed.stdout, completed.stderr)))
            except subprocess.TimeoutExpired as exc:
                from lab_preflight import invalidate
                invalidate()
                failure_kind = "timeout"
                last_error = f"timeout after {self.timeout}s: {exc}"
                def timeout_text(value):
                    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
                (call_dir / f"events_attempt_{attempt + 1}.jsonl").write_text(timeout_text(exc.stdout), encoding="utf-8", newline="\n")
                (call_dir / f"stderr_attempt_{attempt + 1}.log").write_text(timeout_text(exc.stderr), encoding="utf-8", newline="\n")
                finish(reservation, arguments, timeout_text(exc.stdout))
                write_json(call_dir / f"timeout_attempt_{attempt + 1}.json", {"error": last_error, "timeout_seconds": self.timeout})
                if ordinary_retries >= retry_count:
                    break
                ordinary_retries += 1
                continue

            (call_dir / f"events_attempt_{attempt + 1}.jsonl").write_text(completed.stdout, encoding="utf-8", newline="\n")
            (call_dir / f"stderr_attempt_{attempt + 1}.log").write_text(completed.stderr, encoding="utf-8", newline="\n")
            finish(reservation, arguments, completed.stdout)
            reply = last_path.read_text(encoding="utf-8").strip() if last_path.exists() else ""
            if completed.returncode == 0 and reply:
                events = []
                for line in completed.stdout.splitlines():
                    try:
                        event = json.loads(line)
                        if isinstance(event, dict):
                            events.append(event)
                    except json.JSONDecodeError:
                        continue
                thread_id = next((event.get("thread_id") for event in events if event.get("type") == "thread.started"), None)
                usage = next((event.get("usage", {}) for event in reversed(events) if event.get("type") == "turn.completed"), {})
                return {
                    "reply": reply,
                    "thread_id": thread_id,
                    "usage": usage,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                    "attempts": attempt + 1,
                }
            from lab_preflight import invalidate
            invalidate()
            last_error = f"exit={completed.returncode}; stderr={completed.stderr[-1200:]}"
            failure_kind = transport_failure_kind(transport_error_evidence(completed.stdout, completed.stderr))
            if safe_capacity_failure(completed.stdout) and not reply:
                if capacity_retries >= capacity_limit:
                    break
                delay = (5, 15, 30)[min(capacity_retries, 2)]
                capacity_retries += 1
                last_error = "Selected model is at capacity"
                write_json(call_dir / f"capacity_retry_{capacity_retries}.json",
                           {"attempt": attempt + 1, "delay_seconds": delay, "reason": last_error})
                time.sleep(delay)
                continue
            if ordinary_retries >= retry_count:
                break
            ordinary_retries += 1
        raise CodexError(last_error or "Codex call failed", failure_kind=failure_kind)

    def new_session(
        self,
        instructions_path: Path,
        user_message: str,
        call_dir: Path,
        output_schema: Path | None = None,
        ephemeral: bool = False,
    ) -> dict[str, Any]:
        instruction_config = f'model_instructions_file="{instructions_path.resolve().as_posix()}"'
        arguments = [
            "exec",
            "--model", self.model,
            "--config", f'model_reasoning_effort="{self.reasoning}"',
            "--config", instruction_config,
            *self.isolation_arguments(),
            "--config", 'web_search="disabled"',
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox", "read-only",
            "--disable", "memories",
            "--disable", "apps",
            "--disable", "browser_use",
            "--disable", "browser_use_external",
            "--disable", "computer_use",
            "--disable", "image_generation",
            "--disable", "plugins",
            "--disable", "shell_tool",
            "--disable", "standalone_web_search",
            "--disable", "tool_suggest",
            "--skip-git-repo-check",
            "--cd", str(call_dir.resolve()),
            "--json",
        ]
        if output_schema:
            arguments.extend(["--output-schema", str(output_schema.resolve())])
            if self.compact_role_input:
                user_message = compact_role_message(user_message)
        if ephemeral:
            arguments.append("--ephemeral")
        if getattr(self, "preflight_store", None) is not None:
            return self.preflight_store.request(self, arguments, user_message, call_dir)
        return self._run(arguments, user_message, call_dir)

    def resume(self, thread_id: str, user_message: str, call_dir: Path) -> dict[str, Any]:
        arguments = [
            "exec", "resume",
            "--model", self.model,
            "--config", f'model_reasoning_effort="{self.reasoning}"',
            *self.isolation_arguments(),
            "--config", 'web_search="disabled"',
            "--ignore-user-config",
            "--ignore-rules",
            "--disable", "memories",
            "--disable", "apps",
            "--disable", "browser_use",
            "--disable", "browser_use_external",
            "--disable", "computer_use",
            "--disable", "image_generation",
            "--disable", "plugins",
            "--disable", "shell_tool",
            "--disable", "standalone_web_search",
            "--disable", "tool_suggest",
            "--skip-git-repo-check",
            "--json",
            thread_id,
        ]
        # A timed-out resume may already have appended the message remotely.
        # Re-sending it can corrupt the hidden thread while the saved transcript
        # records only one copy. Only explicit pre-generation capacity rejection
        # may be retried, under the separate capacity-retry policy.
        return self._run(arguments, user_message, call_dir, retries=0)
