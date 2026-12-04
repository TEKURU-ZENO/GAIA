"""Failure-inject PostgreSQL restart and worker death during an active lease."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import time
from uuid import UUID

from distributed.contracts import WorkerIdentity, WorkloadDefinition
from distributed.control_plane import ControlPlane
from security.tenant_storage import tenant_scope


def _claim_and_wait(database_url: str, api_keys: str, tenant: str, worker_id: str, output) -> None:
    os.environ["GAIA_DATABASE_URL"] = database_url
    os.environ["GAIA_API_KEYS"] = api_keys
    try:
        with tenant_scope(tenant):
            assignment = ControlPlane().claim(UUID(worker_id), lease_seconds=2)
            if assignment is None:
                output.put({"error": "no workload was claimable"})
                return
            output.put({"workload_id": str(assignment.workload_id), "token": str(assignment.lease.token)})
            time.sleep(60)
    except BaseException as exc:
        output.put({"error": f"{type(exc).__name__}: {exc}"})
        raise


def _ready(container_id: str, timeout: float = 40) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(["docker", "exec", container_id, "pg_isready", "-U", "gaia", "-d", "gaia"],
                                capture_output=True, text=True)
        if result.returncode == 0:
            return
        time.sleep(0.5)
    raise TimeoutError("PostgreSQL did not become ready after restart")


def run_postgres_reliability_drill(database_url: str, container_id: str, api_keys: str) -> dict:
    if not database_url or not container_id:
        raise ValueError("database_url and PostgreSQL container_id are required")
    os.environ["GAIA_DATABASE_URL"] = database_url
    os.environ["GAIA_API_KEYS"] = api_keys
    tenant = "research-pg-failure-drill"
    worker_a = WorkerIdentity(name="drill-worker-a", node="ci-a", tenant_id=tenant,
                              capabilities=["simulation"], capacity={"cpu": 2})
    worker_b = WorkerIdentity(name="drill-worker-b", node="ci-b", tenant_id=tenant,
                              capabilities=["simulation"], capacity={"cpu": 2})
    workload = WorkloadDefinition(tenant_id=tenant, owner="pg-reliability-drill", kind="simulation",
                                  payload={"drill": "worker-death-db-restart"},
                                  requirements=["simulation"], idempotency_key=f"pg-drill-{time.time_ns()}")
    with tenant_scope(tenant):
        plane = ControlPlane()
        plane.register(worker_a)
        plane.register(worker_b)
        submitted = plane.submit(workload)

    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    process = context.Process(target=_claim_and_wait,
                              args=(database_url, api_keys, tenant, str(worker_a.id), output))
    process.start()
    claimed = output.get(timeout=30)
    if claimed.get("error"):
        raise RuntimeError(claimed["error"])
    process.terminate()
    process.join(timeout=15)
    if process.is_alive():
        process.kill()
        process.join()
    if process.exitcode == 0:
        raise RuntimeError("Worker failure injection did not terminate the lease holder")

    restart = subprocess.run(["docker", "restart", container_id], capture_output=True, text=True, timeout=60)
    if restart.returncode:
        raise RuntimeError(f"PostgreSQL restart failed: {restart.stderr[-1000:]}")
    _ready(container_id)

    # Wait out the two-second lease, reclaim it, and prove the old token is fenced.
    time.sleep(2.1)
    with tenant_scope(tenant):
        plane = ControlPlane()
        reaped = plane.reap_expired()
        reassignment = plane.claim(worker_b.id, lease_seconds=30)
        if reassignment is None:
            raise RuntimeError("Expired workload was not reassigned to worker B")
        stale_rejected = False
        try:
            plane.complete(submitted.id, UUID(claimed["token"]), {"stale": True})
        except ValueError as exc:
            stale_rejected = "Invalid lease token" in str(exc)
        if not stale_rejected:
            raise RuntimeError("Stale completion from the dead worker was not rejected")
        completed = plane.complete(submitted.id, reassignment.lease.token, {"recovered": True})
        duplicate_rejected = False
        try:
            plane.complete(submitted.id, reassignment.lease.token, {"duplicate": True})
        except ValueError:
            duplicate_rejected = True
        if not duplicate_rejected:
            raise RuntimeError("Duplicate completion was not rejected")
        final = plane.workload(submitted.id, tenant)
        events = plane.events(tenant)
    other_tenant_visible = False
    with tenant_scope("research-pg-other-tenant"):
        other_tenant_visible = ControlPlane().workload(submitted.id, "research-pg-other-tenant") is not None
    if final["state"] != "completed" or final["result"] != {"recovered": True}:
        raise RuntimeError(f"Recovery produced unexpected final workload: {final}")
    return {
        "drill": "gaia-postgres-worker-death-restart-lease-reassignment-v1",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "database_container_restarted": True,
        "worker_a_terminated_while_holding_lease": True,
        "expired_leases_reaped": reaped,
        "attempt_after_reassignment": reassignment.lease.attempt,
        "stale_completion_rejected": stale_rejected,
        "duplicate_completion_rejected": duplicate_rejected,
        "cross_tenant_workload_visible": other_tenant_visible,
        "final_state": final["state"],
        "event_count": len(events),
        "result": "passed",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("GAIA_DATABASE_URL"))
    parser.add_argument("--container-id", required=True)
    parser.add_argument("--api-keys", default=os.getenv("GAIA_API_KEYS", ""))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run_postgres_reliability_drill(args.database_url, args.container_id, args.api_keys)
    encoded = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
