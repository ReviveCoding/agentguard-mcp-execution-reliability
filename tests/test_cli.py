from __future__ import annotations

import json

from typer.testing import CliRunner

from agentguard_mcp import cli


def test_cli_routes_smoke_improvement_and_mcp_validation(monkeypatch, tmp_path):
    runner = CliRunner()
    captured: dict[str, object] = {}

    def fake_smoke(config, output):
        captured["smoke"] = (str(config), str(output))
        return {
            "output_dir": str(output),
            "champion": "C1",
            "artifact_verification": {"ok": True},
        }

    def fake_improvement(config, output, mcp_evidence):
        captured["improvement"] = (str(config), str(output), str(mcp_evidence))
        return {"output_dir": str(output), "verdict": "ITERATE: MULTI-SEED GATE NOT MET"}

    def fake_mcp(db):
        captured["mcp"] = str(db)
        return {"ok": True, "audit_count": 3}

    monkeypatch.setattr(cli, "run_smoke", fake_smoke)
    monkeypatch.setattr(cli, "run_improvement", fake_improvement)
    monkeypatch.setattr(cli, "validate_local_mcp", fake_mcp)

    smoke = runner.invoke(
        cli.app,
        ["run-smoke", "--config", str(tmp_path / "smoke.json"), "--output", str(tmp_path / "run")],
    )
    assert smoke.exit_code == 0
    assert captured["smoke"] == (str(tmp_path / "smoke.json"), str(tmp_path / "run"))

    mcp_evidence = tmp_path / "mcp-evidence.json"
    mcp_evidence.write_text("{}", encoding="utf-8")
    improvement = runner.invoke(
        cli.app,
        [
            "run-improvement",
            "--config",
            str(tmp_path / "improvement.json"),
            "--output",
            str(tmp_path / "improvement"),
            "--mcp-evidence",
            str(mcp_evidence),
        ],
    )
    assert improvement.exit_code == 0
    assert "ITERATE" in improvement.output
    assert captured["improvement"] == (
        str(tmp_path / "improvement.json"),
        str(tmp_path / "improvement"),
        str(mcp_evidence),
    )

    evidence = tmp_path / "mcp.json"
    mcp = runner.invoke(
        cli.app,
        ["validate-mcp", "--db", str(tmp_path / "mcp.sqlite"), "--output", str(evidence)],
    )
    assert mcp.exit_code == 0
    assert json.loads(evidence.read_text(encoding="utf-8"))["audit_count"] == 3


def test_cli_integrity_commands_fail_closed(monkeypatch, tmp_path):
    runner = CliRunner()
    ok = {
        "ok": True,
        "run_dir": str(tmp_path),
        "missing_required": [],
        "missing_from_manifest": [],
        "mismatched": {},
        "checked": 10,
    }
    monkeypatch.setattr(cli, "verify_artifact_checksums", lambda _: ok)
    report = runner.invoke(cli.app, ["report", "--run", str(tmp_path)])
    assert report.exit_code == 0
    assert "AVAILABLE" in report.output
    verify = runner.invoke(cli.app, ["verify-run", "--run", str(tmp_path)])
    assert verify.exit_code == 0

    bad = ok | {"ok": False, "mismatched": {"metrics.json": {"expected": "a", "observed": "b"}}}
    monkeypatch.setattr(cli, "verify_artifact_checksums", lambda _: bad)
    verify_bad = runner.invoke(cli.app, ["verify-run", "--run", str(tmp_path)])
    assert verify_bad.exit_code == 1
    report_bad = runner.invoke(cli.app, ["report", "--run", str(tmp_path)])
    assert report_bad.exit_code != 0
