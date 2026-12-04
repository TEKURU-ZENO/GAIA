from distributed.control_plane import ControlPlane
from distributed.contracts import WorkerIdentity,WorkloadDefinition
from distributed.control_plane import _Database
from concurrent.futures import ThreadPoolExecutor
import types
import pytest
from pydantic import ValidationError

def test_leases_retries_and_tenant_isolation(tmp_path):
    cp=ControlPlane(tmp_path/'d.db')
    worker=cp.register(WorkerIdentity(name='w',node='n',tenant_id='tenant-a',capabilities=['simulation'],capacity={'cpu':2}))
    job=cp.submit(WorkloadDefinition(tenant_id='tenant-a',owner='u',kind='simulation',payload={'operation':'world.tick'},requirements=['simulation'],resources={'cpu':1},idempotency_key='same'))
    assert cp.submit(WorkloadDefinition(tenant_id='tenant-b',owner='u',kind='simulation',payload={},idempotency_key='same')).tenant_id=='tenant-b'
    lease=cp.claim(worker.id); assert lease.workload_id==job.id
    assert cp.workload(job.id,'tenant-b') is None
    assert cp.fail(job.id,lease.lease.token,'temporary')['state']=='queued'

def test_worker_tenant_cannot_claim_other_tenant_work(tmp_path):
    cp=ControlPlane(tmp_path/'d.db')
    worker=cp.register(WorkerIdentity(name='b-worker',node='n',tenant_id='tenant-b',capabilities=['simulation'],capacity={'cpu':2}))
    cp.submit(WorkloadDefinition(tenant_id='tenant-a',owner='u',kind='simulation',payload={},requirements=['simulation'],idempotency_key='a-job'))
    assert cp.claim(worker.id) is None
    assert not any(e['kind']=='workload.queued' for e in cp.events('tenant-b'))

def test_sqlite_atomic_claim_assigns_workload_once_under_race(tmp_path):
    cp=ControlPlane(tmp_path/'race.db')
    workers=[cp.register(WorkerIdentity(name=f'w{i}',node='n',tenant_id='t',capabilities=['simulation'],capacity={'cpu':2})) for i in range(2)]
    job=cp.submit(WorkloadDefinition(tenant_id='t',owner='u',kind='simulation',payload={},requirements=['simulation'],resources={'cpu':1},idempotency_key='single'))
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims=list(pool.map(lambda worker:cp.claim(worker.id),workers))
    winners=[x for x in claims if x is not None]
    assert len(winners)==1 and winners[0].workload_id==job.id

def test_postgres_adapter_translates_placeholders_and_preserves_lock_clause(monkeypatch):
    calls=[]
    class FakeConnection:
        def execute(self,sql,args=()):calls.append((sql,args));return self
        def commit(self):pass
        def rollback(self):pass
        def close(self):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
    fake=FakeConnection();monkeypatch.setitem(__import__('sys').modules,'psycopg',types.SimpleNamespace(connect=lambda url:fake))
    with _Database(None,'postgresql://fake/db') as db:
        db.execute('SELECT body FROM workloads WHERE tenant=? AND id=?',( 't','id'))
        db.execute("SELECT id FROM workloads WHERE state='queued' ORDER BY priority ASC FOR UPDATE SKIP LOCKED")
    assert calls[0]==('SELECT body FROM workloads WHERE tenant=%s AND id=%s',('t','id'))
    assert 'FOR UPDATE SKIP LOCKED' in calls[1][0]

def test_workload_resource_claims_reject_negative_and_nonfinite_values():
    with pytest.raises(ValidationError):
        WorkloadDefinition(tenant_id='t',owner='u',kind='simulation',payload={},resources={'cpu':-1},idempotency_key='bad')
    with pytest.raises(ValidationError):
        WorkloadDefinition(tenant_id='t',owner='u',kind='simulation',payload={},resources={'cpu':float('nan')},idempotency_key='bad')

def test_overview_reports_expired_leases_without_reaping_other_work(tmp_path):
    from datetime import datetime,timezone,timedelta
    cp=ControlPlane(tmp_path/'overview.db')
    worker=cp.register(WorkerIdentity(name='w',node='n',tenant_id='t',capabilities=['simulation'],capacity={'cpu':2}))
    job=cp.submit(WorkloadDefinition(tenant_id='t',owner='u',kind='simulation',payload={},requirements=['simulation'],resources={'cpu':1},idempotency_key='lease'))
    lease=cp.claim(worker.id)
    with cp.db() as db:db.execute('UPDATE leases SET expires=? WHERE workload=?',((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),str(job.id)))
    overview=cp.overview('t')
    assert overview['expired_leases_pending']==1
    assert cp.workload(job.id,'t')['state']=='leased'
