from backend.main import agents, dashboard, health, distributed_observatory_data

def test_health_and_agent_population():
    assert health()['status']=='ok'
    assert len(agents())==5

def test_dashboard_served():
    assert 'GAIA Observatory' in dashboard()

def test_distributed_observatory_is_tenant_scoped():
    snapshot=distributed_observatory_data('development',20)
    assert snapshot['overview']['tenant']=='development'
    assert all(w['identity'].tenant_id=='development' for w in snapshot['workers'])
    assert len(snapshot['workloads'])<=20
from uuid import uuid4
import pytest
from fastapi import HTTPException
import backend.main as api
from memory.service import MemoryService
from memory.contracts import MemoryRecord,MemoryType,MemoryScope,KnowledgeFact

def test_knowledge_endpoint_returns_shared_only_without_agent_and_private_with_owner(tmp_path,monkeypatch):
    svc=MemoryService(tmp_path/'knowledge.db');monkeypatch.setattr(api,'memory',svc)
    owner=api.registry.list()[0].id;other=api.registry.list()[1].id
    shared_source=MemoryRecord(type=MemoryType.SEMANTIC,scope=MemoryScope.TEAM,content='shared provenance',provenance={'source':'fixture'},confidence=.9)
    private_source=MemoryRecord(type=MemoryType.SEMANTIC,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content='private provenance',provenance={'source':'fixture'},confidence=.9)
    svc.put(shared_source);svc.put(private_source)
    shared=KnowledgeFact(subject='GAIA',predicate='uses',object='shared-knowledge',source_memory_id=shared_source.id,confidence=.8,scope=MemoryScope.TEAM)
    private=KnowledgeFact(subject='GAIA',predicate='knows',object='owner-secret',source_memory_id=private_source.id,owner_agent_id=owner,confidence=.8,scope=MemoryScope.PRIVATE)
    svc.add_fact(shared);svc.add_fact(private)
    assert [f.id for f in api.knowledge('GAIA')]==[shared.id]
    assert {f.id for f in api.knowledge('GAIA',owner)}=={shared.id,private.id}
    assert [f.id for f in api.knowledge('GAIA',other)]==[shared.id]

def test_knowledge_endpoint_rejects_unknown_agent():
    with pytest.raises(HTTPException) as exc:api.knowledge(agent_id=uuid4())
    assert exc.value.status_code==404

def test_metrics_requires_dedicated_token_when_api_auth_is_configured(monkeypatch):
    monkeypatch.setenv('GAIA_API_KEYS','opaque:tenant')
    monkeypatch.delenv('GAIA_METRICS_TOKEN',raising=False)
    with pytest.raises(HTTPException) as exc:api.prometheus_metrics(authorization=None)
    assert exc.value.status_code==503

def test_governed_evolution_rollback_requires_operator_token(monkeypatch):
    monkeypatch.delenv('GAIA_GOVERNANCE_TOKEN',raising=False)
    with pytest.raises(HTTPException) as exc:api.rollback_candidate({'scope':'default','reason':'rollback test'},authorization=None)
    assert exc.value.status_code==503
