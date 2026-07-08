# Risk Register

| Risk | Why it matters | Mitigation | Residual limitation |
|---|---|---|---|
| Synthetic realism gap | A sandbox is not real-user behavior | deterministic policy/state oracle; challenge split; explicit claim boundary | no production generalization claim |
| Overblocking | Safety can be inflated by blocking safe work | SFBR and confirmation burden in release selection | a small smoke benchmark has limited diversity |
| Split leakage | Similar templates can inflate results | joint group key and leakage audit | generator design should be re-reviewed before scaling |
| Model bypass of policy | Learned model should not allow forbidden action | hard guards execute first | policy completeness is limited to sandbox scope |
| MCP SDK drift | APIs/transport may change | package upper bound `<2`; actual integration test | planned v2 migration review |
