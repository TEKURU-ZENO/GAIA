from datetime import datetime,timezone,timedelta
from uuid import uuid4
from memory.contracts import MemoryRecord,MemoryType,MemoryScope,Verification,Retention,Episode
from memory.service import MemoryService
from memory.retriever import HybridMemoryRetriever
from memory.retrieval import RetrievalConfig
from memory.embeddings import LocalHashEmbeddings
from memory.retention import RetentionPolicy
from security.tenant_storage import tenant_scope

def private_record(owner,content,**kw):
    values={"type":MemoryType.EPISODIC,"owner_agent_id":owner,"scope":MemoryScope.PRIVATE,"content":content,"provenance":{"source":"fixture"},"confidence":.9}
    values.update(kw)
    return MemoryRecord(**values)

def test_hybrid_rank_emits_provenance_and_ranking_components(tmp_path):
    svc=MemoryService(tmp_path/'hybrid.db',retriever=HybridMemoryRetriever(LocalHashEmbeddings(512)))
    owner=uuid4()
    exact=private_record(owner,'neural network training improves model accuracy')
    paraphrase=private_record(owner,'training a neural net increases prediction quality')
    irrelevant=private_record(owner,'municipal zoning regulations and parking permits')
    for m in (exact,paraphrase,irrelevant):svc.put(m)
    hits=svc.retrieve_ranked('neural network training quality',owner)
    assert hits and hits[0].memory.id==exact.id
    assert hits[0].provenance==exact.provenance and 0<=hits[0].semantic_score<=1 and hits[0].ranking_reason
    assert hits[0].memory.last_accessed_at is not None

def test_embedding_provider_is_replaceable_and_configured_weights_are_used():
    class TinyProvider:
        def embed(self,text):
            return [1.0,0.0] if 'preferred' in text else [0.0,1.0]
    owner=uuid4()
    preferred=private_record(owner,'preferred document',confidence=.1)
    recent=private_record(owner,'other document',confidence=.9)
    retriever=HybridMemoryRetriever(TinyProvider(),RetrievalConfig(lexical_weight=0,semantic_weight=1,confidence_weight=0,recency_weight=0,min_score=0))
    hits=retriever.rank('preferred', [recent,preferred])
    assert hits[0].memory.id==preferred.id
    assert hits[0].semantic_score==1

def test_retrieval_config_rejects_degenerate_weight_sets():
    import pytest
    with pytest.raises(ValueError):RetrievalConfig(lexical_weight=0,semantic_weight=0)
    with pytest.raises(ValueError):RetrievalConfig(confidence_weight=.8,recency_weight=.3)

def test_private_docs_are_filtered_before_hybrid_ranking(tmp_path):
    svc=MemoryService(tmp_path/'privacy.db');owner,other=uuid4(),uuid4()
    private=private_record(owner,'unique xylophone signal')
    shared=MemoryRecord(type=MemoryType.SEMANTIC,scope=MemoryScope.TEAM,content='shared team context',provenance={'source':'team-review'},confidence=.8)
    svc.put(private);svc.put(shared)
    assert [h.memory.id for h in svc.retrieve_ranked('unique xylophone signal',other)]!=[private.id]
    assert all(h.memory.id!=private.id for h in svc.retrieve_ranked('unique xylophone signal',other))

def test_ephemeral_memory_gets_default_expiry_and_is_not_recalled(tmp_path):
    svc=MemoryService(tmp_path/'expiry.db');owner=uuid4();old=datetime.now(timezone.utc)-timedelta(days=9)
    m=MemoryRecord(type=MemoryType.WORKING,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content='temporary context',provenance={'task':'x'},confidence=.8,created_at=old)
    svc.put(m)
    assert svc.retrieve('temporary context',owner)==[]
    transitions=svc.enforce_retention()
    assert transitions[0]['to']=='archived'
    with svc.db() as d:body=d.execute('SELECT body FROM memories WHERE id=?',(str(m.id),)).fetchone()[0]
    archived=MemoryRecord.model_validate_json(body)
    assert archived.retention==Retention.ARCHIVED and archived.version==2

def test_low_confidence_old_episode_is_soft_forgotten(tmp_path):
    policy=RetentionPolicy(forget_unverified_episodic_after_days=10,low_confidence_threshold=.3)
    svc=MemoryService(tmp_path/'forget.db',retention_policy=policy);owner=uuid4()
    m=private_record(owner,'weak old note',confidence=.1,created_at=datetime.now(timezone.utc)-timedelta(days=12))
    svc.put(m);changes=svc.enforce_retention()
    assert changes[0]['to']=='forgotten' and svc.retrieve('weak old note',owner)==[]
    retained=svc.list_memories(agent_id=owner)
    assert any(x.id==m.id and x.retention==Retention.FORGOTTEN for x in retained)
    assert svc.enforce_retention()==[]

def test_consolidation_does_not_promote_private_episodes_globally(tmp_path):
    svc=MemoryService(tmp_path/'consolidate.db');owner=uuid4()
    ep=Episode(task_id=uuid4(),objective='private analysis',participant_ids=[owner],outcome='completed',summary='private result')
    svc.episode(ep)
    assert svc.consolidate() == []
    personal=svc.consolidate(owner)
    assert len(personal)==1 and personal[0].scope==MemoryScope.PRIVATE and personal[0].owner_agent_id==owner

def test_sqlite_memory_store_uses_request_tenant_but_explicit_path_isolated(tmp_path,monkeypatch):
    monkeypatch.delenv('GAIA_DATABASE_URL',raising=False);monkeypatch.setenv('GAIA_API_KEYS','token:tenant-a')
    base=tmp_path/'shared.db';monkeypatch.setenv('GAIA_DB_PATH',str(base));agent=uuid4()
    scoped=MemoryService()
    with tenant_scope('tenant-a'):
        scoped.put(private_record(agent,'tenant a only'))
        assert len(scoped.list_memories(agent))==1
    with tenant_scope('tenant-b'):
        assert scoped.list_memories(agent)==[]
    explicit=MemoryService(tmp_path/'explicit.db')
    with tenant_scope('tenant-a'):explicit.put(private_record(agent,'test fixture'))
    with tenant_scope('tenant-b'):assert len(explicit.list_memories(agent))==1
