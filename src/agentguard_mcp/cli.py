from __future__ import annotations

import json
from pathlib import Path

import typer
from rich import print

from .mcp_client import validate_local_mcp
from .pipeline import run_improvement, run_smoke
from .scenarios import generate_scenarios, write_manifest
from .utils import verify_artifact_checksums, verify_improvement_artifacts

app = typer.Typer(help="AgentGuard-MCP synthetic reliability benchmark and improvement harness.")


@app.command("run-smoke")
def run_smoke_command(
    output: Path = typer.Option(
        Path("artifacts/runs/smoke"), help="Dedicated artifact output directory."
    ),
    config: Path = typer.Option(Path("configs/smoke.json"), help="Run configuration JSON."),
) -> None:
    result = run_smoke(config, output)
    print(
        {
            "status": "PASS",
            "output": result["output_dir"],
            "champion": result["champion"],
            "artifact_verification": result["artifact_verification"]["ok"],
            "mcp_status": result.get("mcp_validation", {}).get("status", "NOT_REPORTED"),
        }
    )


@app.command("run-improvement")
def run_improvement_command(
    output: Path = typer.Option(
        Path("artifacts/runs/improvement"), help="Dedicated multi-seed artifact output directory."
    ),
    config: Path = typer.Option(
        Path("configs/improvement.json"), help="Multi-seed improvement config JSON."
    ),
    mcp_evidence: Path = typer.Option(
        ...,
        help="Verified mcp_integration.json emitted by an independently completed canonical smoke run.",
    ),
) -> None:
    result = run_improvement(config, output, mcp_evidence)
    print(
        {
            "status": result["verdict"],
            "output": result["output_dir"],
            "mcp_status": result.get("mcp_validation", {}).get("status", "NOT_REPORTED"),
            "artifact_verification": result.get("artifact_verification", {}).get("ok", False),
        }
    )


@app.command("generate-data")
def generate_data_command(
    output: Path = typer.Option(Path("artifacts/data/generated/manifest.jsonl")),
    seed: int = typer.Option(20260626),
) -> None:
    rows = generate_scenarios(
        {"train": 300, "validation": 100, "test": 120, "challenge": 120, "fixture": 24},
        seed=seed,
    )
    print(write_manifest(rows, output))


@app.command("validate-mcp")
def validate_mcp_command(
    db: Path = typer.Option(Path("artifacts/mcp_demo.sqlite")),
    output: Path | None = typer.Option(None, help="Optional JSON evidence path."),
) -> None:
    result = validate_local_mcp(db)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(result)
    if not result.get("ok"):
        raise typer.Exit(code=1)


@app.command("verify-run")
def verify_run_command(run: Path = typer.Option(Path("artifacts/runs/smoke"))) -> None:
    """Verify required evidence files and all recorded SHA-256 digests."""

    result = verify_artifact_checksums(run)
    print(result)
    if not result["ok"]:
        raise typer.Exit(code=1)


@app.command("verify-improvement")
def verify_improvement_command(
    run: Path = typer.Option(Path("artifacts/runs/improvement")),
) -> None:
    """Verify aggregate multi-seed checksums, MCP evidence, and seed-lineage completeness."""

    result = verify_improvement_artifacts(run)
    print(result)
    if not result["ok"]:
        raise typer.Exit(code=1)


@app.command("report")
def report_command(run: Path = typer.Option(Path("artifacts/runs/smoke"))) -> None:
    verification = verify_artifact_checksums(run)
    if not verification["ok"]:
        raise typer.BadParameter(f"run artifact verification failed: {verification}")
    print(
        {
            "status": "AVAILABLE",
            "run": str(run),
            "reports": [str(path) for path in sorted((run / "reports").glob("*.md"))],
            "verified_artifacts": verification["checked"],
        }
    )


if __name__ == "__main__":
    app()
