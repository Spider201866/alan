"""Atomic run records and immutable input snapshots shared by the runner and transport."""
from __future__ import annotations
import hashlib
import json
import time
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest().upper()


def retry_sharing(operation):
    """Bound retries to a few seconds and to an individual file operation."""
    for delay in (.025, .05, .1, .2, .4, .5, .5, .5, .5, None):
        try:
            return operation()
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def read_json(path, default=None):
    try:
        return json.loads(retry_sharing(Path(path).read_bytes))
    except FileNotFoundError:
        return default


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid.uuid4().hex}.tmp")
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        retry_sharing(lambda: temporary.write_bytes(data))
        retry_sharing(lambda: temporary.replace(path))
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def freeze_file(source: Path, destination: Path) -> Path:
    """Copy one immutable run input and return its resolved snapshot path."""

    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    return destination.resolve()


def require_empty_run_dir(run_dir: Path, *, supervised: bool = False) -> None:
    """Refuse to mix results or provenance from separate executions."""

    entries = list(run_dir.iterdir()) if run_dir.exists() else []
    scaffolding = lambda p: p.is_file() and (p.name in {"supervisor.lock", "overnight_status.json"}
                                             or re.fullmatch(r"overnight_pass_\d+\.log", p.name))
    if entries and not (supervised and all(scaffolding(p) for p in entries)):
        raise FileExistsError(
            f"Run directory is not empty: {run_dir}. Use a new --run-dir so saved results, "
            "prompts and model settings cannot be mixed."
        )
    run_dir.mkdir(parents=True, exist_ok=True)

