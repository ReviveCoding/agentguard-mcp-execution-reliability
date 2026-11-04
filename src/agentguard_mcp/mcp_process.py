"""Small subprocess helpers for bounded local stdio MCP validation."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def spawn_isolated(command: Sequence[str]) -> subprocess.Popen[bytes]:
    """Spawn a worker in a new process group with no inherited result pipes.

    MCP stdio runtimes may own descendant file descriptors longer than their caller. Result files,
    rather than captured stdout/stderr, prevent `communicate()` from waiting forever on a descendant
    that inherited a pipe after its direct worker exits.
    """

    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": {**os.environ, "PYTHONUNBUFFERED": "1"},
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(list(command), **kwargs)


def terminate_process_tree(process: subprocess.Popen[Any]) -> None:
    """Best-effort group termination for a worker plus inherited stdio-server descendants."""

    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            check=False,
            capture_output=True,
            text=True,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def wait_for_worker_result(
    process: subprocess.Popen[Any], result_path: Path, *, timeout_seconds: int
) -> dict[str, Any]:
    """Wait for a direct worker and read its atomic JSON result without pipe coupling."""

    deadline = time.monotonic() + timeout_seconds
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if process.poll() is None:
        terminate_process_tree(process)
        return {
            "ok": False,
            "error": "mcp_worker_timeout",
            "timeout_seconds": timeout_seconds,
            "return_code": process.returncode,
        }
    if not result_path.exists():
        return {
            "ok": False,
            "error": "mcp_worker_missing_result",
            "return_code": process.returncode,
        }
    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "error": f"mcp_worker_invalid_result:{exc.__class__.__name__}",
            "return_code": process.returncode,
        }
    if not isinstance(payload, dict):
        return {
            "ok": False,
            "error": "mcp_worker_non_object_result",
            "return_code": process.returncode,
        }
    if process.returncode != 0 or payload.get("ok") is not True:
        return {
            **payload,
            "ok": False,
            "error": payload.get("error", "mcp_worker_failed"),
            "return_code": process.returncode,
        }
    return payload


def write_json_result(path: Path, payload: dict[str, Any]) -> None:
    """Publish a result atomically so a parent never parses a partial JSON file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
