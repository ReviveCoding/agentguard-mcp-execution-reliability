# Requirements Traceability

| Blueprint requirement | Implementation evidence |
|---|---|
| Actual local MCP client calls all three servers | `mcp_client.validate_local_mcp`, `tests/test_mcp_integration.py` |
| Persistent state, idempotency, state version, replay | `state_store.py`, `tests/test_state_store.py` |
| C0–C5 candidate interfaces | `controllers.py`, `pipeline.py` |
| PHT-derived primary specialty | `RCESCritic` in `critics.py` |
| ABC-derived secondary specialty | `StructuredScopeCorrector` in `scope.py` |
| Group leakage protection | `scenarios.assert_group_leakage_free`, `tests/test_splits.py` |
| Validation-only threshold selection | `pipeline.run_smoke` |
| Synthetic-only claim boundary | `README.md`, `docs/claim_boundary.md`, generated cards |
| Numerical, visual, and report artifacts | `reporting.py`, run artifact output contract |
