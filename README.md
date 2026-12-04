# GAIA — Generative Autonomous Intelligence Architecture

Python 3.12+ integrated multi-agent runtime, provenance-aware memory and social protocols, persistent civilization simulation, governed strategy evolution, and a tenant-scoped distributed worker control plane.

Run locally with `python -m pip install -e .` then `uvicorn backend.main:app --reload`, or use Docker Compose. Open `/` for the Civilization Observatory, `/evolution` for the Evolution Observatory, `/control` for the distributed control plane, `/docs` for API contracts, and `/metrics` for Prometheus counters.

Configure `GAIA_API_KEYS` as comma-separated `token:tenant` pairs to authorize and isolate all persistent Phase 1–5 data by tenant schema/file. Set `GAIA_GOVERNANCE_TOKEN` for strategy promotion/rollback, quota changes, procedure activation and lease reaping. When API keys are configured, also set `GAIA_METRICS_TOKEN` and send it as a bearer token plus `X-GAIA-Tenant` to `/metrics`. Without tenant keys, only the isolated `development` tenant is accepted.

Agent tool handlers are explicitly registered with a Pydantic input schema and required agent permission. OpenAI-compatible providers can emit structured calls; local mode stays deterministic. No external-effect tools are installed by default. Tool implementation boundaries: [tool-execution.md](docs/phase_01/tool-execution.md). Run `python -m pytest -q` for the repository suite.

Deployment notes and CI coverage: [deployment.md](docs/phase_05/deployment.md). Phase exit report: [validation.md](docs/phase_05/validation.md).

