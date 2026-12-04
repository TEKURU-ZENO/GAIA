from memory.service import MemoryService
from memory.contracts import *
from uuid import uuid4

def test_private_memory_isolation(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); a,b=uuid4(),uuid4()
    item=MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=a,scope=MemoryScope.PRIVATE,content="alpha evidence",provenance={"source":"test"},confidence=.8)
    svc.put(item)
    retrieved=svc.retrieve("alpha evidence",a)
    assert len(retrieved)==1 and retrieved[0].id==item.id and retrieved[0].content==item.content
    assert retrieved[0].last_accessed_at is not None
    assert svc.retrieve("alpha evidence",b)==[]

def test_conflicting_facts_are_preserved(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); source=MemoryRecord(type=MemoryType.SEMANTIC,scope=MemoryScope.ECOSYSTEM,content="source",provenance={"url":"fixture"},confidence=.9)
    svc.put(source)
    a=KnowledgeFact(subject="X",predicate="state",object="A",source_memory_id=source.id,confidence=.7)
    b=KnowledgeFact(subject="X",predicate="state",object="B",source_memory_id=source.id,confidence=.6)
    svc.add_fact(a); marked,conflicts=svc.add_fact(b)
    assert marked.verification==Verification.DISPUTED and len(conflicts)==1

def test_vote_ties_and_abstention(tmp_path):
    svc=MemoryService(tmp_path/"mem.db")
    result=svc.vote(["A","B"],[{"choice":"A"},{"choice":"B"},{"choice":None}])
    assert result["tie"] and result["winner"] is None and result["abstentions"]==1

def test_interaction_reliability_has_uncertainty(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); a,b=uuid4(),uuid4(); svc.interact(a,b,True)
    rel=svc.relationships()[0]
    assert rel["interactions"]==1 and rel["uncertainty"]=="high"

def test_private_fact_cannot_be_published_without_review(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); owner=uuid4()
    source=MemoryRecord(type=MemoryType.SEMANTIC,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content="classified",provenance={"task":"t"},confidence=.8)
    svc.put(source)
    fact=KnowledgeFact(subject="X",predicate="secret",object="value",source_memory_id=source.id,confidence=.8,scope=MemoryScope.ECOSYSTEM)
    try:svc.add_fact(fact)
    except ValueError:pass
    else:assert False,"private source must not be promoted silently"

def test_private_fact_retrieval_is_owner_scoped(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); owner,other=uuid4(),uuid4()
    source=MemoryRecord(type=MemoryType.SEMANTIC,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content="private source",provenance={"task":"t"},confidence=.8)
    svc.put(source)
    fact=KnowledgeFact(subject="Secret",predicate="is",object="known",source_memory_id=source.id,owner_agent_id=owner,confidence=.8,scope=MemoryScope.PRIVATE)
    svc.add_fact(fact)
    assert svc.facts("Secret",owner)==[fact]
    assert svc.facts("Secret",other)==[] and svc.facts("Secret")==[]

def test_memory_invalidation_keeps_previous_version(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); owner=uuid4()
    source=MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content="old experience",provenance={"episode":"e"},confidence=.7)
    svc.put(source); updated=svc.invalidate(source.id)
    assert updated.retention==Retention.INVALIDATED and updated.version==2
    with svc.db() as d:assert d.execute('SELECT COUNT(*) FROM memory_versions WHERE id=?',(str(source.id),)).fetchone()[0]==1

def test_memory_version_cannot_be_silently_overwritten(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); owner=uuid4()
    source=MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=owner,scope=MemoryScope.PRIVATE,content="v1",provenance={"episode":"e"},confidence=.7)
    svc.put(source)
    from pydantic import ValidationError
    try:svc.put(source.model_copy(update={"content":"unversioned overwrite"}))
    except ValueError:pass
    else:assert False,"updates must increment version"

def test_social_protocols_bound_debate_and_track_coalition(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); a,b=str(uuid4()),str(uuid4())
    debate=svc.protocol('debate',{'round':1,'participants':[a,b],'arguments':[{'agent_id':a,'claim':'A','evidence':['source-1']},{'agent_id':b,'claim':'B','evidence':['source-2']}]})
    assert debate['payload']['dissent_preserved']
    formed=svc.protocol('coalition',{'action':'form','members':[a,b],'purpose':'research'})
    dissolved=svc.protocol('coalition',{'action':'dissolve','coalition_id':formed['payload']['coalition_id'],'members':[a,b],'actor_id':a})
    assert dissolved['payload']['status']=='dissolved'

def test_debate_session_requires_sequential_rounds_and_preserves_history(tmp_path):
    svc=MemoryService(tmp_path/"mem.db"); a,b=str(uuid4()),str(uuid4())
    first=svc.protocol('debate',{'round':1,'participants':[a,b],'arguments':[{'agent_id':a,'claim':'A','evidence':['s1']},{'agent_id':b,'claim':'B','evidence':['s2']}]})
    sid=first['payload']['session_id']
    try:svc.protocol('debate',{'round':3,'session_id':sid,'participants':[a,b],'arguments':[{'agent_id':a,'claim':'C','evidence':['s3']},{'agent_id':b,'claim':'D','evidence':['s4']}]})
    except ValueError:pass
    else:assert False,"debate rounds must be sequential"
    second=svc.protocol('debate',{'round':2,'session_id':sid,'participants':[a,b],'arguments':[{'agent_id':a,'claim':'C','evidence':['s3']},{'agent_id':b,'claim':'D','evidence':['s4']}]})
    assert len(second['payload']['session_history'])==4

def test_postgres_adapter_translates_placeholders():
    from memory.service import _Database
    class FakeConnection:
        def execute(self,sql,args):self.sql=sql;self.args=args;return self
    db=_Database('unused','postgresql://fake');db.conn=FakeConnection();db.pg=True
    db.execute('SELECT * FROM facts WHERE id=?',(1,))
    assert db.conn.sql=='SELECT * FROM facts WHERE id=%s' and db.conn.args==(1,)
