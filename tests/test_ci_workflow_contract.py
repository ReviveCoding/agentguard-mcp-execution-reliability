from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _job_block(name: str) -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        flags=re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    assert match is not None, f"missing CI job: {name}"
    return match.group(0)


def test_ci_declares_the_required_cross_platform_release_path():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in text
    assert "concurrency:" in text
    for job in ["quality", "smoke-linux", "multi-seed-evidence", "windows-local-run", "package"]:
        assert f"  {job}:" in text
        assert "timeout-minutes:" in _job_block(job)


def test_ci_runs_one_canonical_smoke_and_transfers_verified_evidence_to_multiseed():
    quality = _job_block("quality")
    smoke = _job_block("smoke-linux")
    multiseed = _job_block("multi-seed-evidence")
    package = _job_block("package")

    assert "agentguard run-smoke" not in quality
    assert (
        "agentguard run-smoke --config configs/smoke.json --output artifacts/runs/ci-smoke" in smoke
    )
    assert "agentguard verify-run --run artifacts/runs/ci-smoke" in smoke
    assert "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02" in smoke
    assert "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093" in multiseed
    assert multiseed.index("agentguard verify-run --run artifacts/runs/ci-smoke") < multiseed.index(
        "agentguard run-improvement"
    )
    assert "agentguard run-smoke" not in multiseed
    assert "--mcp-evidence artifacts/runs/ci-smoke/mcp_integration.json" in multiseed
    assert "needs: [smoke-linux, multi-seed-evidence, windows-local-run]" in package
    assert "python -m twine check dist/*.whl dist/*.tar.gz" in package
    assert (
        "scripts/create_source_release.py --output dist/agentguard-mcp-source.zip --verify"
        in package
    )
    assert "--no-deps --force-reinstall dist/*.whl" in package
    assert "scripts/verify_installed_package.py" in package


def test_ci_pins_external_actions_and_uses_read_only_checkout_credentials():
    text = WORKFLOW.read_text(encoding="utf-8")
    for action_sha in [
        "actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10",
        "actions/setup-python@83679a892e2d95755f2dac6acb0bfd1e9ac5d548",
        "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02",
        "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093",
    ]:
        assert action_sha in text
    assert text.count("persist-credentials: false") == 5
