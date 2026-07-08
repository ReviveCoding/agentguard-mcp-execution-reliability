"""Run multi-seed numerical evidence with explicit canonical MCP-evidence linkage.

The actual stdio MCP transport probe is intentionally executed by the canonical smoke pipeline.
This driver consumes that independently verified evidence rather than starting a second nested
FastMCP process after numerical workers.  It keeps the evaluation lanes independent and records
the checksum and provenance of the transport evidence used for the aggregate release decision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .mcp_process import terminate_process_tree


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object: {path}")
    return value


def _validate_mcp_evidence(path: Path) -> dict[str, Any]:
    value = _read_json(path)
    public_faults = value.get("public_fault_parameters", {})
    if not (
        value.get("ok") is True
        and int(value.get("audit_count", 0)) >= 3
        and isinstance(public_faults, dict)
        and not public_faults
    ):
        raise ValueError(f"MCP evidence failed semantic validation: {path}")
    return value


def _stage_command(config: Path, output: Path, stage: str) -> list[str]:
    return [
        sys.executable,
        "-m",
        "agentguard_mcp.improvement_orchestrator",
        "--config",
        str(config),
        "--output",
        str(output),
        "--stage",
        stage,
    ]


def _seed_stage_timeout_seconds(
    per_seed_timeout: int, seed_count: int, *, platform_name: str | None = None
) -> int:
    """Return a bounded wall-clock budget for the complete seed stage.

    Windows executes full numerical seeds sequentially to avoid filesystem and native-thread
    contention.  Its stage budget must therefore include every seed watchdog, not merely one.
    POSIX runs up to three seed workers concurrently and only needs one watchdog window.
    """

    if per_seed_timeout < 30:
        raise ValueError("per_seed_timeout must be at least 30")
    if seed_count < 1:
        raise ValueError("seed_count must be positive")
    concurrent_workers = 1 if (platform_name or os.name) == "nt" else min(3, seed_count)
    batches = (seed_count + concurrent_workers - 1) // concurrent_workers
    return max(180, per_seed_timeout * batches + 120)


def _driver_timeout_seconds(
    per_seed_timeout: int, seed_count: int, *, platform_name: str | None = None
) -> int:
    """Budget seed stage, aggregate finalization, and parent-process handoff overhead."""

    return (
        _seed_stage_timeout_seconds(per_seed_timeout, seed_count, platform_name=platform_name)
        + 180
        + 120
    )


def _preserve_stage_logs(scratch_logs: Path, output: Path) -> None:
    """Copy diagnostic logs for both successful and failed orchestration attempts."""

    if not scratch_logs.is_dir():
        return
    destination = output / "orchestration_logs"
    destination.mkdir(parents=True, exist_ok=True)
    for path in scratch_logs.iterdir():
        if path.is_file():
            shutil.copy2(path, destination / path.name)


def _stage_popen_kwargs() -> dict[str, Any]:
    """Return platform-correct process-group arguments for an orchestration stage."""

    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _run_stage(config: Path, output: Path, logs: Path, stage: str, timeout: int) -> None:
    logs.mkdir(parents=True, exist_ok=True)
    stdout_path = logs / f"{stage}.stdout.log"
    stderr_path = logs / f"{stage}.stderr.log"
    started = time.monotonic()
    with (
        stdout_path.open("w", encoding="utf-8") as stdout_file,
        stderr_path.open("w", encoding="utf-8") as stderr_file,
    ):
        process = subprocess.Popen(
            _stage_command(config, output, stage),
            stdout=stdout_file,
            stderr=stderr_file,
            text=True,
            **_stage_popen_kwargs(),
        )
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            terminate_process_tree(process)
            raise RuntimeError(
                f"{stage} stage exceeded timeout_seconds={timeout}; inspect {stderr_path}"
            ) from exc
    if code != 0:
        raise RuntimeError(f"{stage} stage failed; inspect {stderr_path}")
    (logs / f"{stage}.stage.json").write_text(
        json.dumps(
            {
                "stage": stage,
                "return_code": code,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "stdout_log": str(stdout_path),
                "stderr_log": str(stderr_path),
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def _verify_canonical_smoke_source(source: Path) -> dict[str, Any]:
    """Verify the canonical smoke evidence before attaching it to multi-seed aggregation.

    The aggregate decision must not trust a standalone, semantically plausible MCP JSON file.
    It first verifies the source smoke's checksum manifest, run-manifest integrity status, and
    the exact MCP evidence digest. The small provenance copies then preserve that linkage even
    when the original source run is cleaned up after CI artifact transfer.
    """

    source_root = source.parent.resolve()
    checksum_path = source_root / "artifact_checksums.json"
    run_manifest_path = source_root / "run_manifest.json"
    if not checksum_path.is_file() or not run_manifest_path.is_file():
        raise ValueError(
            "MCP evidence must come from a verified canonical smoke directory with "
            "artifact_checksums.json and run_manifest.json"
        )
    checksums = _read_json(checksum_path)
    if not checksums or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in checksums.items()
    ):
        raise ValueError("canonical smoke artifact_checksums.json must be a non-empty string map")
    mismatched: dict[str, dict[str, str]] = {}
    for relative, expected in checksums.items():
        candidate = (source_root / relative).resolve()
        if not candidate.is_relative_to(source_root) or not candidate.is_file():
            raise ValueError(f"canonical smoke checksum entry is unsafe or missing: {relative}")
        observed = _sha256(candidate)
        if observed != expected:
            mismatched[relative] = {"expected": expected, "observed": observed}
    if mismatched:
        raise ValueError(f"canonical smoke artifact checksum verification failed: {mismatched}")
    evidence_digest = _sha256(source)
    if checksums.get("mcp_integration.json") != evidence_digest:
        raise ValueError("canonical smoke checksum manifest does not match mcp_integration.json")
    manifest = _read_json(run_manifest_path)
    if manifest.get("artifact_integrity", {}).get("status") != "VERIFIED":
        raise ValueError("canonical smoke run_manifest does not record verified artifact integrity")
    if manifest.get("mcp_transport_validated") is not True:
        raise ValueError(
            "canonical smoke run_manifest does not record successful MCP transport validation"
        )
    return {
        "checked": len(checksums),
        "source_artifact_checksums_sha256": _sha256(checksum_path),
        "source_run_manifest_sha256": _sha256(run_manifest_path),
        "mcp_evidence_sha256": evidence_digest,
        "source_run_source_fingerprint": manifest.get("source_fingerprint"),
    }


def _attach_mcp_evidence(source: Path, output: Path) -> None:
    evidence = _validate_mcp_evidence(source)
    source_verification = _verify_canonical_smoke_source(source)
    source_manifest = source.parent / "run_manifest.json"
    source_fingerprint = source_verification["source_run_source_fingerprint"]
    if not isinstance(source_fingerprint, str) or not source_fingerprint:
        raise ValueError("canonical MCP evidence run_manifest is missing source_fingerprint")
    destination = output / "mcp_integration.json"
    copied_checksum_manifest = output / "canonical_smoke_artifact_checksums.json"
    copied_run_manifest = output / "canonical_smoke_run_manifest.json"
    shutil.copy2(source, destination)
    shutil.copy2(source.parent / "artifact_checksums.json", copied_checksum_manifest)
    shutil.copy2(source_manifest, copied_run_manifest)
    provenance = {
        "source_path": str(source.resolve()),
        "source_sha256": source_verification["mcp_evidence_sha256"],
        "copied_path": str(destination.resolve()),
        "semantic_validation": {
            "ok": evidence.get("ok"),
            "audit_count": evidence.get("audit_count"),
            "public_fault_parameters": evidence.get("public_fault_parameters"),
        },
        "source_artifact_verification": {"ok": True, "checked": source_verification["checked"]},
        "source_artifact_checksums_sha256": source_verification["source_artifact_checksums_sha256"],
        "copied_artifact_checksums_path": str(copied_checksum_manifest.resolve()),
        "source_run_manifest_sha256": source_verification["source_run_manifest_sha256"],
        "copied_run_manifest_path": str(copied_run_manifest.resolve()),
        "source_run_source_fingerprint": source_fingerprint,
    }
    (output / "mcp_evidence_provenance.json").write_text(
        json.dumps(provenance, indent=2, sort_keys=True), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run AgentGuard multi-seed evidence in isolated stages"
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--mcp-evidence", required=True)
    args = parser.parse_args()
    config = Path(args.config).resolve()
    output = Path(args.output).resolve()
    mcp_evidence = Path(args.mcp_evidence).resolve()
    cfg = _read_json(config)
    seeds = cfg.get("seeds")
    if not isinstance(seeds, list) or len(seeds) < 3:
        raise ValueError("multi-seed improvement requires at least three seeds")
    per_seed = int(cfg.get("per_seed_timeout_seconds", 180))
    seed_count = len(seeds)
    # The seed stage clears output, so logs live beside it until finalization succeeds.
    scratch_logs = output.parent / f".{output.name}.driver_logs"
    if scratch_logs.exists():
        shutil.rmtree(scratch_logs)
    scratch_logs.mkdir(parents=True, exist_ok=False)
    seed_timeout = _seed_stage_timeout_seconds(per_seed, seed_count)
    try:
        _run_stage(config, output, scratch_logs, "seed", seed_timeout)
        _attach_mcp_evidence(mcp_evidence, output)
        _run_stage(config, output, scratch_logs, "finalize", 180)
        result = _read_json(output / "improvement_result.json")
    finally:
        _preserve_stage_logs(scratch_logs, output)
    print(json.dumps({"status": "PASS", "output_dir": str(output), "verdict": result["verdict"]}))


if __name__ == "__main__":
    main()
