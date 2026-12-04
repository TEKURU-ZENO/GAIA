from gaia_core.contracts import Task
from gaia_core.store import Store
from memory.service import MemoryService
from memory.contracts import MemoryRecord,MemoryScope,MemoryType
from distributed.control_plane import ControlPlane
from distributed.contracts import WorkloadDefinition
from simulation.engine import WorldEngine
from simulation.contracts import WorldDefinition
from security.tenant_storage import tenant_scope,tenant_schema,configure_postgres_connection
import backend.main as api
from security.tenant_storage import current_tenant
import pytest
import sys


def test_local_fallback_stores_are_isolated_by_authenticated_tenant(tmp_path,monkeypatch):
    monkeypatch.delenv('GAIA_DATABASE_URL',raising=False)
    monkeypatch.setenv('GAIA_API_KEYS','key-a:tenant-a,key-b:tenant-b')
    monkeypatch.setenv('GAIA_DB_PATH',str(tmp_path/'gaia.db'))
    monkeypatch.delenv('GAIA_WORLD_DB_PATH',raising=False)
    monkeypatch.delenv('GAIA_EVOLUTION_DB_PATH',raising=False)
    with tenant_scope('tenant-a'):
        store=Store();task=Task(description='Tenant A private task');store.save_task(task)
        memory=MemoryService();record=MemoryRecord(type=MemoryType.SEMANTIC,scope=MemoryScope.TEAM,content='Tenant A only',provenance={'fixture':'tenant-a'},confidence=.9);memory.put(record)
        control=ControlPlane();job=WorkloadDefinition(tenant_id='tenant-a',owner='test',kind='agent',payload={},idempotency_key='same');control.submit(job)
        worlds=WorldEngine();world,_=worlds.create(WorldDefinition(name='A',population_size=1))
    with tenant_scope('tenant-b'):
        assert Store().tasks()==[]
        assert MemoryService().list_memories()==[]
        assert ControlPlane().overview('tenant-b')['workloads']=={}
        assert WorldEngine().list()==[]
    with tenant_scope('tenant-a'):
        assert Store().task(task.id) is not None
        assert MemoryService().list_memories()[0].id==record.id
        assert ControlPlane().workload(job.id,'tenant-a') is not None
        assert WorldEngine().get(world.id) is not None


def test_postgres_tenant_schema_is_hashed_and_configured(monkeypatch):
    monkeypatch.setenv('GAIA_API_KEYS','secret:tenant-A/unsafe')
    class FakeConnection:
        def __init__(self):self.statements=[]
        def execute(self,sql):self.statements.append(sql)
    connection=FakeConnection()
    with tenant_scope('tenant-A/unsafe'):
        configure_postgres_connection(connection)
        expected=tenant_schema()
    assert expected.startswith('gaia_t_') and '/' not in expected
    assert connection.statements==[f'CREATE SCHEMA IF NOT EXISTS "{expected}"',f'SET search_path TO "{expected}"']


def test_api_boundary_binds_authorized_tenant_and_rejects_mismatch(monkeypatch):
    if sys.platform == 'win32':
        pytest.skip('ASGI event-loop socketpair is blocked by the Windows sandbox; this runs in Linux CI')
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setenv('GAIA_API_KEYS','key-a:tenant-a,key-b:tenant-b')
    monkeypatch.setattr(api,'prepare_tenant_storage',lambda tenant:None)
    probe=FastAPI()
    probe.add_middleware(api.TenantBoundaryMiddleware)
    @probe.get('/api/v1/agents')
    def tenant_echo():return {'tenant':current_tenant()}
    with TestClient(probe) as client:
        assert client.get('/api/v1/agents',headers={'Authorization':'Bearer key-a','X-GAIA-Tenant':'tenant-a'}).json()=={'tenant':'tenant-a'}
        assert client.get('/api/v1/agents',headers={'Authorization':'Bearer key-b','X-GAIA-Tenant':'tenant-b'}).json()=={'tenant':'tenant-b'}
        assert client.get('/api/v1/agents',headers={'Authorization':'Bearer key-a','X-GAIA-Tenant':'tenant-b'}).status_code==403
