from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_unix_runner_recreates_an_incompatible_virtual_environment(tmp_path: Path) -> None:
    # Git Bash can exist on Windows, but ``subprocess.run(["bash", windows_path])``
    # does not provide a portable POSIX path contract. The production Windows path is
    # covered by the PowerShell contract test below; keep this execution test POSIX-only.
    if os.name == "nt":
        pytest.skip("Unix shell runner contract is exercised on POSIX only")
    if shutil.which("bash") is None:
        pytest.skip("bash is required for the Unix runner contract")

    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    runner = scripts / "run_local.sh"
    shutil.copy2(ROOT / "scripts" / "run_local.sh", runner)
    runner.chmod(0o755)
    (repo / "constraints-dev.txt").write_text("", encoding="utf-8")

    stale_bin = repo / ".venv" / "bin"
    stale_bin.mkdir(parents=True)
    (repo / ".venv" / "stale-marker").write_text("stale", encoding="utf-8")
    (stale_bin / "python").write_text("#!/usr/bin/env bash\nprintf '3.12\\n'\n", encoding="utf-8")
    (stale_bin / "python").chmod(0o755)

    base_python = tmp_path / "base_python.py"
    base_python.write_text(
        """#!/usr/bin/env python3
from pathlib import Path
import sys

args = sys.argv[1:]
if args == ["-"]:
    sys.stdin.read()
    print("3.13")
    raise SystemExit(0)
if args[:2] == ["-m", "venv"] and len(args) == 3:
    venv = Path(args[2])
    bindir = venv / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    (venv / "created-by-base-python").write_text("created", encoding="utf-8")
    python = bindir / "python"
    python.write_text("#!/usr/bin/env bash\\nexit 0\\n", encoding="utf-8")
    python.chmod(0o755)
    activate = bindir / "activate"
    activate.write_text("PATH=\\\"$(dirname \\\"${BASH_SOURCE[0]}\\\"):$PATH\\\"\\nexport PATH\\n", encoding="utf-8")
    agentguard = bindir / "agentguard"
    agentguard.write_text("#!/usr/bin/env bash\\nexit 0\\n", encoding="utf-8")
    agentguard.chmod(0o755)
    raise SystemExit(0)
raise SystemExit(0)
""",
        encoding="utf-8",
    )
    base_python.chmod(0o755)

    env = os.environ | {"PYTHON_BIN": str(base_python), "PATH": os.environ["PATH"]}
    completed = subprocess.run(
        ["bash", str(runner)], cwd=repo, env=env, text=True, capture_output=True, timeout=30
    )
    assert completed.returncode == 0, completed.stderr
    assert not (repo / ".venv" / "stale-marker").exists()
    assert (repo / ".venv" / "created-by-base-python").is_file()


def test_windows_runner_uses_the_same_recreate_or_reuse_contract() -> None:
    script = (ROOT / "scripts" / "run_local.ps1").read_text(encoding="utf-8")
    assert "$ReuseVenv" in script
    assert "Remove-Item -LiteralPath $VenvPath -Recurse -Force" in script
    assert 'Invoke-BasePython -Arguments @("-m", "venv", ".venv")' in script


def test_package_normalizes_native_thread_environment_before_pipeline_import() -> None:
    package_init = (ROOT / "src" / "agentguard_mcp" / "__init__.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("AGENTGUARD_NUMERICAL_THREADS", "1")' in package_init
    assert '"OPENBLAS_NUM_THREADS"' in package_init
    assert "os.environ[_native_thread_variable] = _NATIVE_THREAD_DEFAULT" in package_init


def test_full_unix_runner_preserves_the_thread_policy_after_local_smoke() -> None:
    script = (ROOT / "scripts" / "run_full_validation.sh").read_text(encoding="utf-8")
    assert 'export AGENTGUARD_NUMERICAL_THREADS="${AGENTGUARD_NUMERICAL_THREADS:-1}"' in script
    assert 'bash "$ROOT/scripts/run_local.sh"' in script
    assert '"$PYTHON" -m agentguard_mcp.cli run-improvement' in script
    assert '"$PYTHON" -m agentguard_mcp.cli verify-improvement' in script


def test_full_improvement_configuration_uses_a_windows_tolerant_seed_timeout() -> None:
    import json

    config = json.loads((ROOT / "configs" / "improvement.json").read_text(encoding="utf-8"))
    assert config["per_seed_timeout_seconds"] >= 600
