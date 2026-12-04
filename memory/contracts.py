from enum import StrEnum
from uuid import UUID, uuid4
from datetime import datetime, timezone
from pydantic import BaseModel, Field
class MemoryType(StrEnum): WORKING="working"; EPISODIC="episodic"; SEMANTIC="semantic"; PROCEDURAL="procedural"
class MemoryScope(StrEnum): PRIVATE="private"; TEAM="team"; ECOSYSTEM="ecosystem"; TASK="task"
class Verification(StrEnum): UNVERIFIED="unverified"; VERIFIED="verified"; DISPUTED="disputed"; INVALIDATED="invalidated"
class Retention(StrEnum): ACTIVE="active"; ARCHIVED="archived"; INVALIDATED="invalidated"; FORGOTTEN="forgotten"
class MemoryRecord(BaseModel):
    id:UUID=Field(default_factory=uuid4); type:MemoryType; owner_agent_id:UUID|None=None; scope:MemoryScope; task_id:UUID|None=None; content:str; source_execution_id:UUID|None=None; source_message_id:UUID|None=None; provenance:dict; confidence:float=Field(ge=0,le=1); verification:Verification=Verification.UNVERIFIED; retention:Retention=Retention.ACTIVE; version:int=1; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc)); last_accessed_at:datetime|None=None; expires_at:datetime|None=None
class KnowledgeFact(BaseModel):
    id:UUID=Field(default_factory=uuid4); subject:str; predicate:str; object:str; source_memory_id:UUID; source_execution_id:UUID|None=None; owner_agent_id:UUID|None=None; confidence:float=Field(ge=0,le=1); scope:MemoryScope=MemoryScope.ECOSYSTEM; verification:Verification=Verification.UNVERIFIED; valid_until:datetime|None=None
class Procedure(BaseModel):
    id:UUID=Field(default_factory=uuid4); owner_agent_id:UUID; task_category:str; description:str; steps:list[str]; preconditions:dict={}; expected_outcomes:dict={}; evidence_episode_ids:list[UUID]; evaluation_score:float|None=None; version:int=1; status:str="proposed"
class Episode(BaseModel):
    id:UUID=Field(default_factory=uuid4); task_id:UUID; objective:str; participant_ids:list[UUID]; outcome:str; evaluation:dict={}; events:list[dict]=[]; messages:list[dict]=[]; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc)); summary:str=""
