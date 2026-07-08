# Operational Runbook

## Fast local smoke

```bash
agentguard run-smoke --config configs/smoke.json --output artifacts/runs/smoke
agentguard verify-run --run artifacts/runs/smoke
```

The smoke owns one real local stdio MCP validation. It emits `mcp_integration.json`, a source
fingerprint, an artifact checksum map, numeric results, figures, and cards.

## Full local evidence path

```bash
bash scripts/run_full_validation.sh
# Windows PowerShell
./scripts/run_full_validation.ps1
```

The full path runs lint, test/coverage, canonical smoke, smoke verification, multi-seed aggregation
linked to the verified smoke MCP evidence, and aggregate verification. Use a dedicated run
subdirectory only; the CLI rejects repository roots, home directories, aggregate artifact folders,
and non-directory output targets.

## GitHub Actions contract

1. `quality`: lint, format, tests, and coverage on Python 3.11 and 3.13.
2. `smoke-linux`: one Python 3.11 canonical smoke and local stdio MCP transport check.
3. `multi-seed-evidence`: downloads the smoke artifact, re-verifies it, and runs aggregate evidence.
4. `windows-local-run`: executes the documented PowerShell smoke path.
5. `package`: builds, checks, installs, and smoke-validates the wheel.

Each job has a timeout and uploads diagnostics on failure. The workflow is configured, but it is not
GitHub-hosted-runner validated until a pushed run completes.
