# Claim Boundary

## Supported implementation claims after local validation

- Implemented a synthetic, offline MCP tool-use reliability benchmark with persistent SQLite state,
  request-fingerprint idempotency, deterministic replay, scope controls, and auditable synthetic
  recovery paths.
- Validated local stdio MCP Calendar, Contacts, and Payment-sandbox read/write behavior, including
  idempotent payment retry and a public-schema check that excludes benchmark-only fault controls.
- Validated an isolated-worker transport probe so repeated MCP checks do not inherit a previous
  event loop or server-process lifecycle.
- Produced reproducible CPU smoke and multi-seed artifacts with SHA-256 verification, source
  fingerprints, and canonical-smoke provenance carried into the aggregate evidence directory.

## Required qualifiers

- All model and decision results are synthetic, offline benchmark evidence.
- Local stdio validation is not HTTP transport, OAuth, authorization-compliance, security
  certification, real-account, payment-network, or production validation.
- A candidate can be called a production-policy candidate only when the configured multi-seed release
  gate selects it. A smoke winner alone does not support that claim.
- A state-snapshot compensation result is only a local sandbox recovery demonstration, not a real
  reversal guarantee.

## Prohibited claims

- "production-ready," "secure," "OAuth compliant," or "MCP authorization compliant"
- real-user safety, payment, privacy, or business-impact improvements
- universal RCES/ASBC safety superiority
- GitHub-hosted-runner validation until the configured workflow has been pushed and completed
