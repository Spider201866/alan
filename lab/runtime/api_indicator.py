"""Read-only billing indicator based on recorded provider evidence."""
from functools import lru_cache
import json
import os
from pathlib import Path
import time


def _running(pid):
    if type(pid) is not int or pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32")
            kernel.OpenProcess.restype = wintypes.HANDLE
            handle = kernel.OpenProcess(0x00100000, False, pid)
            if not handle:
                return False
            try:
                return kernel.WaitForSingleObject(wintypes.HANDLE(handle), 0) == 258
            finally:
                kernel.CloseHandle(wintypes.HANDLE(handle))
        os.kill(pid, 0)
        return True
    except (OSError, OverflowError):
        return False


@lru_cache(maxsize=128)
def _provider(path, changed):
    return json.loads(path.read_bytes()).get("provider")


def api_indicator(run_dir, supervisor, activity):
    if not run_dir:
        return None
    try:
        first = next((Path(run_dir) / "calls").glob("*/*/turn_*/invocation.json"), None)
        if not first or _provider(first, first.stat().st_mtime_ns) != "openai-responses":
            return None
        status = supervisor.get("status")
        if status == "complete":
            return "complete"
        if status == "running" and activity and 0 <= time.time() - activity <= 200:
            passes = supervisor.get("passes") or []
            if passes and _running(passes[-1].get("runner_pid")):
                return "live"
        return "recorded"
    except (OSError, ValueError, AttributeError, TypeError):
        return None
