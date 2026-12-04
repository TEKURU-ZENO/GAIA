# GAIA Phase 1–5 integrated validation

**Recorded:** 2026-12-04

## Local checks

- `python -m compileall -q gaia_core backend agents memory social simulation evolution distributed security observability tests` — passed.
- `python -m pytest -q` — **62 passed, 1 skipped**, one warning.
- `docker compose config -q` — passed; CI YAML and Compose YAML parsed successfully.

The skipped test exercises the ASGI tenant-boundary middleware directly. The local Windows sandbox blocks the event-loop socketpair needed by the test client; the test runs on the Linux CI runner. The remaining warning comes from the installed LangChain compatibility layer importing Pydantic V1 under the local Python 3.14 runtime. The project targets Python 3.12+, and CI installs Python 3.12.

## CI checks configured

GitHub Actions runs compilation and the full test suite against an isolated SQLite file, checks installed dependency consistency, validates the Compose model, and starts PostgreSQL 16 with pgvector. The run on the pushed Phase 1–5 implementation passed all **63 tests** and initialized `Store`, `ControlPlane`, `EvolutionService`, `MemoryService` and `WorldEngine` under two tenants, verifying their tables are present in distinct tenant schemas. [Workflow run](https://github.com/TEKURU-ZENO/GAIA/actions/runs/47385119287).

## Evidence boundary

The PostgreSQL result is from GitHub-hosted CI, not a local PostgreSQL instance. There is no live model-provider quality run, multi-node PostgreSQL race/load test, disaster-recovery drill or large-population benchmark in this validation record.

The suite validates software behavior and deterministic fixtures. It does not establish domain factuality, general intelligence, trained MARL gains or production availability targets.
