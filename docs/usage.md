# Usage

```bash
python -m pip install -e ".[dev]"
agentguard run-smoke --config configs/smoke.json --output artifacts/runs/smoke
agentguard verify-run --run artifacts/runs/smoke
agentguard run-improvement --config configs/improvement.json --output artifacts/runs/improvement --mcp-evidence artifacts/runs/smoke/mcp_integration.json
agentguard verify-improvement --run artifacts/runs/improvement
```

`run-smoke` creates a deterministic synthetic corpus, trains C2/C3, calibrates C5 from validation
only, evaluates C0–C5 on held-out test plus challenge rows, runs one isolated actual local MCP
validation, and writes reports. `run-improvement` verifies the source smoke checksum map before it
accepts MCP evidence, then launches fresh numerical seed workers and writes aggregate provenance.

For the full local sequence, use `scripts/run_full_validation.sh` or
`scripts/run_full_validation.ps1`. The generated run directory is self-contained; use
`agentguard report --run <path>` to list verified reports.
