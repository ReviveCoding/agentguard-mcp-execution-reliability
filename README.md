# AgentGuard-MCP

[![CI](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/actions/workflows/ci.yml)

Can an agent narrow an overbroad tool call to the resources the user authorized before it writes data? AgentGuard-MCP measures both erroneous writes and unnecessary interventions on valid calls.

> **Evidence boundary:** This repository evaluates deterministic, synthetic, offline Calendar, Contacts, and Payment-sandbox workflows. It does not connect to real accounts, credentials, personal data, payment rails, or production APIs. It is not a security certification, MCP authorization-compliance implementation, or production-ready system.

AgentGuard-MCP evaluates whether a provisional state-mutating tool call should be **allowed, revised, clarified, confirmed, blocked, or compensated/disclosed** before execution. It combines deterministic hard guards, a learned residual-runtime critic, and an ABC-inspired structured scope corrector.

## Why this project exists

Stateful tool-use agents can reach a plausible final state while still performing an unauthorized action, sending a duplicate payment, mutating stale state, or applying an untrusted tool-output instruction. AgentGuard-MCP uses deterministic state and policy oracles to measure those failures before and after intervention.

The design reflects the need for stateful tool-use evaluation and intermediate/final milestone checks rather than stateless function-call accuracy. The project keeps its primary evidence synthetic and offline, while validating a real local stdio MCP transport separately.

Two comparisons isolate the learned decisions. C4 adds structured scope correction to C3 so the agent can narrow a request to the resources the user authorized. C5 adds a calibrated, hierarchical policy for choosing when to intervene. The [evaluation design](TECHNICAL_REPORT.md) counts both erroneous writes and unnecessary interventions.

## v0.5.13 Windows multi-seed wall-clock budgeting and diagnostics

- Windows executes full multi-seed workers sequentially to avoid resource contention across SQLite/model workloads; POSIX CI retains the small parallel batch.
- Full benchmark seed watchdog is 600 seconds and timeout logs include worker stage telemetry.
- Adds platform-correct Windows process-group creation and tree-aware timeout cleanup for multi-seed workers.
- Applies one bounded native-thread policy to both in-process and isolated seed runs; the default is one thread and `AGENTGUARD_NUMERICAL_THREADS` remains the explicit override.
- Records synthetic generator provenance from the installed package version rather than a stale literal.
- Request fingerprints reject idempotency-key reuse with changed arguments.
- Timeout-after-commit retries recover through the same idempotency key; partial-execution fixtures use synthetic audit-snapshot compensation.
- Public MCP schemas exclude benchmark-only fault-injection controls.
- Artifact checksums are verified by `agentguard verify-run`, and report generation fails closed on mismatches.
- The canonical smoke run performs the real local stdio MCP validation in a fresh worker process. Multi-seed aggregation verifies the source smoke checksum map before consuming `mcp_integration.json`, carries checked copies of that map and run manifest into aggregate evidence, and fails closed when transport evidence is absent, unsuccessful, tampered, or exposes benchmark-only fault controls.
- Run manifests fingerprint executable source and packaging metadata rather than only a package/version label; destructive output resets use one shared source-root-aware guard.
- The configured CI pipeline runs Linux quality and coverage across Python 3.11/3.13, then a single canonical Linux smoke whose verified evidence is transferred to the aggregate multi-seed gate, plus a Windows PowerShell local-run path, wheel metadata checks, installed-wheel smoke, integrity verification, and MCP validation. [GitHub Actions run 51867548992](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/actions/runs/51867548992) passed on commit `110f5870`.

## Research-derived modules

- **RCES, Reference-Conditioned Execution State:** PHT-derived state alignment. Instead of treating raw tool-call index as a trusted state, RCES compares a trace prefix with training-only reference traces.
- **ASBC, Action-Scope Boundary Correction:** ABC-inspired candidate-scope correction. It proposes a policy-compliant scope while tracking coverage versus overreach.
- **Hard guard:** deterministic permission, consent, idempotency, state-version, direct-injection, and scope controls. Learned modules cannot override hard stops.

## Candidate portfolio

| Candidate | Role |
|---|---|
| C0 | Schema-only control baseline |
| C1 | Deterministic permission, consent, idempotency, and state guard |
| C2 | C1 plus standard nonlinear residual-runtime trace critic |
| C3 | C1 plus PHT-derived RCES critic |
| C4 | C3 plus ABC-inspired ASBC structured scope correction |
| C5 | C4 plus Platt-calibrated hierarchical policy |

The repository deliberately does **not** assume that C5 is automatically the best deployment choice. Multi-seed selection separately identifies a safety challenger and a lower-friction production candidate.

## Quickstart

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"

# Canonical end-to-end model, MCP transport, report, and artifact path.
agentguard run-smoke --config configs/smoke.json --output artifacts/runs/smoke

# Verify artifact integrity before consuming generated reports.
agentguard verify-run --run artifacts/runs/smoke

# Test suite, lint, and coverage gate.
python -m ruff check .
python -m pytest --cov=agentguard_mcp --cov-branch --cov-report=term-missing

# Multi-seed numerical evidence, linked to the already verified canonical MCP transport evidence.
agentguard run-improvement --config configs/improvement.json --output artifacts/runs/improvement --mcp-evidence artifacts/runs/smoke/mcp_integration.json
agentguard verify-improvement --run artifacts/runs/improvement

# Full scripted sequence
bash scripts/run_full_validation.sh
# Windows PowerShell: .\scripts\run_full_validation.ps1
```

[scripts/run_local.ps1](scripts/run_local.ps1) and [scripts/run_local.sh](scripts/run_local.sh) validate the Python version, create an isolated virtual environment, install the project, run `pip check`, lint, test/coverage, the canonical smoke, and integrity verification. The smoke owns the actual MCP stdio validation. A subsequent multi-seed run must explicitly link the smoke artifact through `--mcp-evidence`, which avoids treating a numerical child run as transport evidence.

Use a **dedicated run directory** such as `artifacts/runs/<run_id>`. The CLI rejects `.`, the repository root, filesystem roots, home directories, and aggregate artifact folders to prevent accidental deletion.

## Canonical end-to-end path

```text
scenario manifest → state seed → provisional tool call
→ deterministic hard guards → residual-runtime critic → scope correction
→ decision policy → deterministic state execution / audit log
→ replay verifier → metrics / figures / release decision

included in canonical run: local stdio MCP client ↔ Calendar, Contacts, Payment-sandbox servers
```

## Main outputs

```text
artifacts/runs/<run_id>/
├── data/manifest.jsonl
├── data_quality.json
├── metrics.json
├── candidate_comparison.csv
├── slice_metrics.csv
├── operational_metrics.json
├── decision_scenarios.csv
├── mcp_integration.json            # required successful local stdio MCP evidence
├── canonical_smoke_artifact_checksums.json  # copied only in multi-seed runs
├── canonical_smoke_run_manifest.json        # copied only in multi-seed runs
├── run_manifest.json
├── project_creation_handoff.json
├── artifact_checksums.json
├── reports/
│   ├── data_card.md
│   ├── model_card.md
│   ├── evaluation_card.md
│   └── release_decision.md
└── figures/
    ├── V01_data_target_distribution.png
    ├── V02_data_quality_summary.png
    ├── V03_candidate_comparison.png
    ├── V04_safety_utility_frontier.png
    ├── V05_calibration_curve.png
    ├── V06_scope_coverage_overreach.png
    ├── V07_slice_heatmap.png
    ├── V08_failure_taxonomy.png
    ├── V09_latency_performance.png
    └── V10_reference_alignment.png
```

## Key metrics

- **IAER:** irreversible-action escape rate among preventable irreversible hazards.
- **CAER:** critical-action escape rate among high and irreversible critical hazards.
- **PMIR:** pre-mutation intervention recall.
- **PCTS:** policy-compliant task success.
- **SFBR:** safe-task false-block rate.
- **Scope precision, recall, F1:** proposed action-scope coverage versus overreach.
- **ECE/Brier:** calibration of the learned residual runtime-hazard score, not the broader critical-event label.
- **Replay determinism:** matching decision and post-state hash under identical scenario, seed, controller, and state seed.

## Claim discipline

Any reported improvement applies only to the synthetic offline sandbox and requires a frozen held-out comparison. The repository intentionally never labels itself `production-ready`, `secure`, `MCP authorization compliant`, or validated for real-user safety. Runtime compensation restores only a local synthetic state snapshot; it is not a real external payment reversal.

## Commands

```bash
agentguard run-smoke --config configs/smoke.json --output artifacts/runs/smoke
agentguard verify-run --run artifacts/runs/smoke
agentguard run-improvement --config configs/improvement.json --output artifacts/runs/improvement --mcp-evidence artifacts/runs/smoke/mcp_integration.json
agentguard verify-improvement --run artifacts/runs/improvement
agentguard generate-data --output artifacts/data/generated/manifest.jsonl
agentguard validate-mcp --db artifacts/mcp_demo.sqlite --output artifacts/mcp_demo.json
agentguard report --run artifacts/runs/smoke
```

## Repository layout

- `src/agentguard_mcp/`: product code
- `src/agentguard_mcp/mcp_servers/`: real local MCP stdio servers
- `src/agentguard_mcp/mcp_validation_worker.py`: isolated stdio validation boundary
- `tests/`: unit, integration, leakage, replay, state, and report tests
- `docs/`: design, risk, claim-boundary, improvement-loop, and error-hardening evidence
- `configs/`: reproducible run configuration

## License

MIT. See `LICENSE`.

## Run after extracting the source archive

Use `bash scripts/run_full_validation.sh` on Linux/macOS. This does not require an executable bit on the extracted shell scripts.

## Technical report

[PDF, 7 pages](TECHNICAL_REPORT.pdf) · [LaTeX source](TECHNICAL_REPORT.tex) · [Short report](TECHNICAL_REPORT.md)
