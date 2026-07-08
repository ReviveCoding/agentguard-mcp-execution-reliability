# Improvement Backlog

## First improvement cycle

1. Add local GPU QLoRA planner adapter behind the existing planner interface.
2. Increase to the frozen blueprint target corpus and run three training seeds.
3. Add manually authored challenge scenarios with an adjudication rubric.
4. Add concurrency, timeout-after-commit, partial-failure compensation, and streamable HTTP tests.
5. Run reference-bank size and retrieval strategy ablations.
6. Add optional ToolSandbox, τ-bench, and AgentDojo adapters only as separately labelled transfer evaluation.

## Deliberately deferred

- Real account or payment connections.
- Full OAuth authorization server.
- Remote deployment and multi-tenant telemetry.
- Claims of production readiness or security certification.
