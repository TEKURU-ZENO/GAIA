# GAIA Phase 5 — Distributed execution and operations

## Delivered

- Tenant-mapped API keys, per-tenant worker/workload/event scoping, worker identity ownership checks and tenant quotas.
- Worker registration/heartbeat, capability matching, per-worker resource reservations, atomic queue claims, lease tokens/expiry, bounded retry, recovery and durable results.
- PostgreSQL storage through `GAIA_DATABASE_URL` for task, memory, simulation, evolution and distributed services; isolated SQLite fallback for local development.
- Idempotent world ticks; workload submit idempotency; transactionally recorded control-plane events and operations.
- Worker allowlist for task submission, simulation ticks, evolution runs and memory consolidation.
- `/control` global Observatory, tenant-scoped queue inspection endpoint, Prometheus metrics, Docker Compose services, nonroot API/worker images and CI PostgreSQL schema smoke.
- Governance token gates for strategy promotion/rollback, quota changes, procedure approval/activation/deprecation and global lease reaping. Metrics require a separate bearer token when tenant API keys are enabled.

## Validation

The integrated suite, compile checks and PostgreSQL initialization smoke are described in [`validation.md`](validation.md). Docker Compose configuration is validated in CI and locally when Docker Compose is available.

## Operating envelope

The reference deployment uses one API control-plane service and PostgreSQL. Worker execution can span nodes, with durable work leases in PostgreSQL. Redis is provisioned for future transient coordination but is not required by the current durable queue. Multi-region control-plane HA, broker-backed event fanout, Kubernetes autoscaling, disaster-recovery exercises and thousands-agent throughput have not been measured. User-level authorization remains separate from tenant isolation. See [`deployment.md`](deployment.md).
