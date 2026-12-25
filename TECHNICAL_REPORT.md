# Checking scope before an MCP tool changes state

Technical report · agentguard-mcp-execution-reliability

A calendar edit can reach the requested time and still modify the wrong attendees. A retry can leave the desired payment record alongside a duplicate. AgentGuard evaluates both the path to a state and the state itself. The workloads represent calendar, contact and payment operations in a local sandbox.

## Where a learned decision is useful

A proposed write first faces deterministic checks on permission, confirmation, target existence, scope and state version. An idempotency key binds a retry to the original request. Reusing the key with a changed request must fail. A score cannot supply missing permission.

For proposals that survive those checks, the trace critic compares execution context with safe training traces. Structured correction can narrow the proposed scope. The policy can also ask for clarification or confirmation. An already applied effect calls for separate accounting of disclosure or compensation. A subsequent repair cannot erase the earlier mutation from the trace.

## Comparisons that identify the contribution

| Contrast | What changes | Outcome to inspect |
| --- | --- | --- |
| C1 versus C0 | State and permission checks beyond schema validation | Forbidden writes that execute |
| C3 versus C2 | Reference conditioning in place of the ordinary nonlinear critic | Residual errors after the same guards |
| C4 versus C3 | Structured scope correction | Legal requests recovered with valid final scope |
| C5 versus C4 | Calibrated hierarchical routing | Extra interventions per avoided error |

Select the C5 threshold on validation alone. On held-out and challenge cases, retain every original request in the denominator. Report erroneous executions and unnecessary interventions separately. A controller that blocks every call can score perfectly on the first measure while completing no work.

## Recorded validation

The v0.5.13 Windows validation recorded 58 passing tests, one platform-specific skip and 80.71% branch coverage. Verification covered 40 checks on the canonical run and 77 on the three-seed aggregate. These counts describe the evidence pipeline. They provide no estimate of the probability that a proposed write is safe.

The validation record appears in sections 1 and 10 of the AgentGuard-MCP v0.5.13 report in Technical Report Collection II.

## Reproduction and limits

Run `agentguard run-smoke --config configs/smoke.json --output artifacts/runs/smoke` followed by `agentguard verify-run --run artifacts/runs/smoke`. The smoke path exercises three local stdio servers. Repeated comparisons use the shared SQLite state contract. Verify the transport evidence before aggregating seeds. Batch timings cannot estimate remote API latency. The source establishes the evaluation design and safeguards. Choosing between the safety and low-friction candidates requires measured runs under a declared error budget.

## Source record

- [Project documentation at e83b48f09](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/blob/e83b48f0964ec9ab7c9a708c417448b8554ba003/README.md)
- [docs/architecture.md](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/blob/e83b48f0964ec9ab7c9a708c417448b8554ba003/docs/architecture.md)
- [docs/evidence_ledger.md](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/blob/e83b48f0964ec9ab7c9a708c417448b8554ba003/docs/evidence_ledger.md)
- [tests/test_recovery_and_integrity.py](https://github.com/ReviveCoding/agentguard-mcp-execution-reliability/blob/e83b48f0964ec9ab7c9a708c417448b8554ba003/tests/test_recovery_and_integrity.py)
