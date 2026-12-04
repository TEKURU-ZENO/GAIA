# Phase 5 Control Observatory

`/control` is a read-only global control-plane dashboard. It shows tenant-scoped worker health and heartbeat age, workload queue totals, recent workload details (kind, operation, resources, priority and retry attempt), and the newest 100 distributed events. Tenant/API-token inputs are retained in browser storage for refreshes; the token is session-scoped. The view polls every five seconds and surfaces API/authentication errors in-page.

The underlying read endpoint is `GET /api/v1/distributed/observatory?limit=50` (`limit` 1–200). It scopes workers, workloads and events to the authenticated tenant and does not trigger lease recovery as a side effect. `/metrics` remains available for Prometheus counters.
