from gaia_core.cognition_context import build_agent_context
from gaia_core.contracts import AgentIdentity,AgentRole,AgentGoal,Task,Subtask
from memory.contracts import MemoryRecord,MemoryType,MemoryScope,Verification,KnowledgeFact
from uuid import uuid4

def test_context_labels_history_provenance_and_constraints():
    agent=AgentIdentity(name='Researcher',role=AgentRole.RESEARCHER,capabilities=['research'],permissions=['research'],goals=[AgentGoal(description='Use evidence')])
    task=Task(description='Study the topic');sub=Subtask(description='Gather evidence',required_capabilities=['research'])
    memory=MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=agent.id,scope=MemoryScope.PRIVATE,content='Prior attempt failed',provenance={'episode':'e-1'},confidence=.6,verification=Verification.UNVERIFIED)
    fact=KnowledgeFact(subject='A',predicate='relates to',object='B',source_memory_id=uuid4(),confidence=.5,verification=Verification.DISPUTED)
    ctx=build_agent_context(agent,task,sub,memories=[memory],facts=[fact])
    serialized=ctx.model_dump_json()
    assert 'Use evidence' in serialized and 'research' in serialized
    assert 'unverified' in serialized and 'episode' in serialized and 'disputed' in serialized
    assert 'context only' in ctx.trust_boundary
