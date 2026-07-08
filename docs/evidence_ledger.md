# Evidence Ledger

## Primary external references

1. **Official MCP Python SDK, v1 stable documentation.** The SDK supports Python clients and servers, tools, resources, stdio, SSE, and Streamable HTTP. AgentGuard pins `mcp>=1.27,<2` because the current official README documents v1.x as stable while v2 remains alpha at the time of design. Source: https://github.com/modelcontextprotocol/python-sdk
2. **Apple ToolSandbox.** Apple describes a stateful conversational tool-use benchmark with state dependencies and intermediate/final milestones. AgentGuard adopts the stateful-oracle principle rather than copying ToolSandbox tasks. Source: https://machinelearning.apple.com/research/toolsandbox-stateful-conversational-llm-benchmark
3. **τ-bench.** The research evaluates dynamic tool-agent-user conversations against final database state and proposes repeated-trial reliability. AgentGuard uses deterministic state/final goal verification and keeps external τ-bench transfer work optional. Source: https://arxiv.org/abs/2406.12045

## User research specialty provenance

- **PHT:** The user’s RESS work learns a physical-health timestep using representative reference units when raw labels are not comparable across units. AgentGuard derives RCES as a reference-conditioned execution state, not a direct reuse of a prognostics model.
- **ABC Bbox:** The user’s ABC Bbox work separates coverage recovery from learned correction of overextended regions. AgentGuard derives ASBC to separate required action-scope coverage from recipient/resource/amount overreach.
- **Bias learning and multi-KPI assessment:** Used as design principles only, not as claims of direct domain equivalence.
