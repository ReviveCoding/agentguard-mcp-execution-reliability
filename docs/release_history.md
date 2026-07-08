# Release History

## v0.5.13

- Corrected Windows sequential multi-seed wall-clock budgeting. The seed-stage watchdog now includes every sequential per-seed allowance plus headroom, instead of applying one per-seed window to the entire three-seed stage.
- Aligned the top-level orchestration subprocess timeout with the complete seed-stage and finalization budget.
- Preserves scratch stage logs in `orchestration_logs` even when aggregation fails, and persists parent driver stdout/stderr on driver failure or timeout.


## v0.5.12

- Serialized full multi-seed workers on Windows to avoid three simultaneous SQLite/model runs
  exhausting the per-seed watchdog under native Windows filesystem and process startup overhead.
- Increased the full-evaluation per-seed watchdog to 600 seconds; this is a reliability boundary
  for the larger local benchmark, not the small CI smoke configuration.
- Added unbuffered JSON-line seed progress records before pipeline import and before/after execution,
  so a timeout now leaves actionable child-stage evidence instead of empty worker logs.

## v0.5.11

- Fixed the Windows test-runner failure caused by executing the POSIX shell runner contract through Git Bash with a Windows absolute path. The executable Unix shell integration test now runs on POSIX only; the Windows PowerShell runner contract remains statically covered.

## v0.5.10

- Sets executable permission bits for `.sh` launchers in source-release ZIP metadata, even when the input archive lost the original mode.
- Updates Unix documentation to use `bash scripts/run_full_validation.sh`, which is safe even when an extractor does not restore execute bits.

## v0.5.9

- Normalizes inherited OpenMP/BLAS thread variables before NumPy or scikit-learn can import. Invalid values such as `OPENBLAS_NUM_THREADS=0` can no longer preempt the validated `AGENTGUARD_NUMERICAL_THREADS` policy and stall short synthetic runs.
- Adds a subprocess regression test with invalid inherited native-thread settings.

## v0.5.8

- Forces Matplotlib's built-in `Agg` backend before importing `pyplot`, preventing invalid or unavailable notebook/IDE backend values from breaking CLI or package import.
- Adds a subprocess regression test for import under `MPLBACKEND=module://matplotlib_inline.backend_inline`.

## v0.5.7

- Tightened source-release verification so a valid archive must have exactly one top-level directory with `pyproject.toml` directly beneath it. This rejects accidental outer-wrapper nesting that breaks documented `Set-Location` instructions after extraction.
- Added a regression test for the nested-root archive layout.

## v0.5.6

- Made the Unix full-validation wrapper invoke `run_local.sh` through `bash` instead of relying on an executable bit that can be lost when a source ZIP is extracted.
- Added a regression assertion for archive-extraction-safe local-runner invocation.

## v0.5.5

- Made the Unix local runner validate the interpreter inside an existing `.venv` before reuse.
  A stale environment created by a different Python minor version is now removed and recreated
  from the validated base interpreter, matching the Windows runner's contract.
- Added static runner-contract tests to prevent either shell script from regressing to blind
  virtual-environment reuse.
- Applied default native-thread environment caps at package import time, before NumPy/scikit-learn
  can initialize their worker pools. This keeps a standalone installed-wheel CLI aligned with the
  documented runner behavior while preserving explicit caller overrides.
- Made `run_full_validation.sh` reapply the bounded thread policy after invoking the child local runner
  and use the project interpreter's module entry point for post-smoke multi-seed evaluation.

## v0.5.4

- Removed an accidentally included `.coverage` runtime artifact from the source-release archive.
- Added a deterministic source-release builder and a release-hygiene test that fails if virtual environments, caches, build products, runtime artifacts, coverage files, or egg-info metadata enter the source ZIP.
- Made the Windows local runner honor a valid `AGENTGUARD_NUMERICAL_THREADS` override and recreate an invalid or incompatible project virtual environment before installation.

## v0.5.3

- Replaced direct-child-only seed timeout cleanup with process-tree termination, preserving Windows descendant cleanup when a worker exceeds its deadline.
- Added a timeout-path regression test that fails if orchestration falls back to a direct `kill()` call.
- Made synthetic scenario provenance read the installed package version, preventing stale generator-version metadata.

## v0.5.2

- Added one in-process native-thread policy for small synthetic runs and explicit CI/script thread caps.
- Corrected Windows process-group handling for multi-seed orchestration and timeout cleanup.
- Made the PowerShell full-validation entrypoint independent of the caller working directory.

## v0.5.1: CI reproducibility and process-isolation hardening

- Consolidated the duplicate CI-only smoke configuration into `configs/smoke.json`.
- Re-ran the complete coverage suite with current pytest-cov and retained the full test gate after confirming the current MCP worker topology completes cleanly.
- Added constraints-backed dependency installation in local scripts and GitHub Actions cache keys; pinned `numpy==2.4.1` and `scipy==1.17.1` after cross-platform CPython 3.11 wheel-resolution checks.
- Capped native numerical threads per parallel seed worker by default, with an explicit `AGENTGUARD_NUMERICAL_THREADS` override.
- Added installed-wheel import provenance validation before wheel smoke runs.

## v0.5.0: execution-path isolation and CI simplification

- Pins third-party GitHub Actions to reviewed full commit SHAs and disables checkout credential persistence because the workflow needs only read access.
- Runs real local stdio MCP validation in a fresh worker process, preventing a previous asyncio or server-child lifecycle from contaminating the next in-process smoke run.
- Requires multi-seed aggregation to verify the attached canonical smoke artifact manifest before consuming MCP evidence; aggregate artifacts retain checked copies of the source smoke manifest and checksum map.
- Uses one Linux 3.11 canonical smoke job, transfers its verified evidence into multi-seed CI, and keeps 3.11/3.13 quality checks free of duplicate smoke executions.
- Centralizes destructive output-path protection in a dependency-light module and rejects source roots even when a caller invokes the library from another working directory.

## Earlier development iterations

v0.1–v0.4 established the synthetic stateful benchmark, deterministic state guard, RCES/ASBC ablations, artifact integrity checks, and local stdio MCP transport evidence. Detailed historical reports are retained outside the source repository as release artifacts and are not normative for current claims or operating procedures.
