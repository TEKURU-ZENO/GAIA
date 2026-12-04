# GAIA security and isolation report

## Controls implemented

- `GAIA_API_KEYS` maps opaque bearer tokens to tenant IDs. In development, only the `development` tenant is accepted without keys.
- Distributed workers, workloads, results, quotas, and event streams are tenant-scoped. Worker IDs cannot be reassigned across tenants; claims are capability- and capacity-checked; completion requires a live matching lease token.
- All persistent Phase 1–5 service stores now select a tenant-specific PostgreSQL schema or SQLite file from the authenticated request context. PostgreSQL schema names are derived from a one-way tenant hash; schema-local migrations and startup recovery run before a tenant's first data request.
- Strategy promotion and rollback, quota changes, procedure approval/activation/deprecation, and lease recovery operations require `GAIA_GOVERNANCE_TOKEN`.
- When `GAIA_API_KEYS` is configured, `/metrics` requires a separate `GAIA_METRICS_TOKEN` bearer value.
- Tenant isolation uses one hashed PostgreSQL schema per tenant, or one derived SQLite file per tenant when PostgreSQL is not configured. New tenant schemas and service tables are initialized before their first API request; agent registries and recovery are tenant-specific.
- Tool execution requires an active task assignment, a registered tool, the agent's declared permission, validated Pydantic parameters, finite JSON results, a four-call cap and redacted audit digests. Model output is never evaluated as executable code.
- The API and worker containers run without root privileges; secrets are passed through environment configuration and should be sourced from an external secret manager in shared deployments.

## Trust and operations limits

- Tenant tokens identify a tenant, not an individual human. Per-user authorization, token rotation/revocation workflows, rate limiting and audit retention policy remain outside this implementation.
- Tool permissions are an internal agent capability boundary. Applications registering external-effect tools must add end-user authorization, handler timeouts, rate limits, idempotency and external audit as appropriate.
- TLS termination, ingress policy, database encryption, secret rotation, point-in-time recovery and backup restore drills are deployment responsibilities and have not been exercised here.
- `/` and `/control` provide session-scoped tenant/token inputs. API data requests enforce tenant auth. Static page delivery does not expose tenant records.
