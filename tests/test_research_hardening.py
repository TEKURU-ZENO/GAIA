from datetime import datetime, timezone, timedelta

import pytest

from distributed.contracts import WorkerIdentity, WorkloadDefinition
from distributed.control_plane import ControlPlane
from security.tenant_storage import tenant_scope, tenant_schema


def workload(key, *, tenant="research", owner="runner", kind="simulation", resources=None, payload=None, requirements=None):
    return WorkloadDefinition(
        tenant_id=tenant,
        owner=owner,
        kind=kind,
        payload=payload or {"operation": "tick"},
        requirements=requirements or ["simulation"],
        resources=resources or {"cpu": 1},
        idempotency_key=key,
    )


def test_duplicate_submission_is_idempotent_even_at_full_quota(tmp_path):
    plane = ControlPlane(tmp_path / "idempotency.db")
    plane.set_quota("research", {"cpu": 1})
    original = workload("same")
    created = plane.submit(original)

    duplicate = plane.submit(workload("same"))
    assert duplicate.id == created.id
    with pytest.raises(ValueError, match="different workload"):
        plane.submit(workload("same", payload={"operation": "different"}))


def test_quota_cannot_be_lowered_below_active_reservations(tmp_path):
    plane = ControlPlane(tmp_path / "quota.db")
    plane.set_quota("research", {"cpu": 4})
    plane.submit(workload("reserved", resources={"cpu": 3}))

    with pytest.raises(ValueError, match="currently reserved"):
        plane.set_quota("research", {"cpu": 2})


def test_expired_lease_does_not_consume_worker_capacity(tmp_path):
    plane = ControlPlane(tmp_path / "expired-capacity.db")
    worker = plane.register(WorkerIdentity(name="worker", node="node", tenant_id="research", capabilities=["simulation"], capacity={"cpu": 1}))
    first = plane.submit(workload("first"))
    lease = plane.claim(worker.id)
    second = plane.submit(workload("second"))
    with plane.db() as db:
        db.execute("UPDATE leases SET expires=? WHERE workload=?", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), str(first.id)))

    reclaimed_capacity = plane.claim(worker.id)
    assert reclaimed_capacity is not None
    assert reclaimed_capacity.workload_id == second.id
    assert reclaimed_capacity.lease.token != lease.lease.token


def test_claim_rechecks_worker_state_under_transaction(tmp_path):
    plane = ControlPlane(tmp_path / "worker-state.db")
    worker = plane.register(WorkerIdentity(name="worker", node="node", tenant_id="research", capabilities=["simulation"], capacity={"cpu": 1}))
    plane.submit(workload("queued"))
    stale = worker.model_copy(update={"active": False})
    with plane.db() as db:
        db.execute("UPDATE workers SET body=? WHERE id=?", (stale.model_dump_json(), str(worker.id)))

    with pytest.raises(ValueError, match="Worker unavailable"):
        plane.claim(worker.id)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan"), 86401])
def test_lease_duration_is_bounded(duration, tmp_path):
    plane = ControlPlane(tmp_path / f"lease-{str(duration)}.db")
    worker = plane.register(WorkerIdentity(name="worker", node="node", tenant_id="research", capabilities=["simulation"], capacity={"cpu": 1}))
    with pytest.raises(ValueError, match="Lease duration"):
        plane.claim(worker.id, lease_seconds=duration)


def test_empty_tenant_cannot_fall_back_to_development_storage():
    with pytest.raises(ValueError, match="Tenant identifiers"):
        with tenant_scope(""):
            pass
    with pytest.raises(ValueError, match="Tenant identifiers"):
        tenant_schema("")


def test_public_health_response_exposes_no_tenant_runtime_metadata():
    from backend.main import health

    assert health() == {"status": "ok"}
