# Architecture

```text
Scenario manifest → state seed → MCP discovery → deterministic planner
→ hard guard → RCES trace critic → ASBC structured scope correction
→ calibration / decision policy → MCP execution or same-service batch adapter
→ SQLite transaction log → deterministic verifier → metrics, figures, and cards
```

The runtime uses three real local MCP stdio servers in `mcp_servers/runtime.py`. The batch evaluation reuses the same `StateStore` contract after the transport path is independently validated, avoiding a large process-spawn cost for repeated CPU experiments.

## Critical safeguards

- Hard guards fail closed on missing write scope, confirmation requirements, explicit scope overreach, injected instructions, missing resources, and stale-state versions.
- Idempotency keys are persisted in `audit_log` and repeated tool calls return an idempotent replay rather than mutating state twice.
- The reference bank is created from training-only safe traces.
- Validation selects the C5 risk threshold. Test and challenge are held out from tuning.
