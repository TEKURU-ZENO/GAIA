from enum import StrEnum
from uuid import UUID, uuid4
from datetime import datetime, timezone
from pydantic import BaseModel, Field, ConfigDict

class AgentRole(StrEnum):
    COORDINATOR="coordinator"; RESEARCHER="researcher"; EXECUTOR="executor"; CRITIC="critic"; OPTIMIZER="optimizer"
class AgentStatus(StrEnum):
    READY="ready"; ACTIVE="active"; WAITING="waiting"; COMPLETED="completed"; FAILED="failed"; PAUSED="paused"; TERMINATED="terminated"
class TaskStatus(StrEnum):
    QUEUED="queued"; RUNNING="running"; COMPLETED="completed"; FAILED="failed"; CANCELLED="cancelled"
class AgentGoal(BaseModel): description:str; priority:int=1
class AgentIdentity(BaseModel):
    model_config=ConfigDict(frozen=True)
    id: UUID=Field(default_factory=uuid4); name:str; role:AgentRole; version:str="0.1.0"; capabilities:list[str]; permissions:list[str]=Field(default_factory=list); goals:list[AgentGoal]=Field(default_factory=list)
class AgentState(BaseModel):
    agent_id:UUID; status:AgentStatus=AgentStatus.READY; current_task:UUID|None=None; updated_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class AgentReflection(BaseModel):
    agent_id:UUID; task_id:UUID; outcome:str; evaluator_feedback:str; evidence_event_ids:list[UUID]=Field(default_factory=list); proposed_adjustment:str=""; policy_changed:bool=False; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class AgentMessage(BaseModel):
    id:UUID=Field(default_factory=uuid4); sender_id:UUID; recipient_id:UUID|None=None; task_id:UUID; message_type:str; payload:dict; correlation_id:UUID=Field(default_factory=uuid4); timestamp:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class Subtask(BaseModel):
    id:UUID=Field(default_factory=uuid4); description:str; required_capabilities:list[str]=Field(default_factory=list); dependencies:list[UUID]=Field(default_factory=list); assigned_agent_id:UUID|None=None; output:str|None=None
class Task(BaseModel):
    id:UUID=Field(default_factory=uuid4); description:str; status:TaskStatus=TaskStatus.QUEUED; subtasks:list[Subtask]=Field(default_factory=list); result:str|None=None; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc)); updated_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc)); revision_count:int=0; evaluation:dict|None=None
class AgentAction(BaseModel): action:str; parameters:dict=Field(default_factory=dict); rationale:str=""
class EvaluationResult(BaseModel):
    accepted:bool
    score:float=Field(ge=0,le=1)
    feedback:str
    criteria:dict[str,bool]=Field(default_factory=dict)
    rubric_version:str="phase1-rubric-v1"
    dimension_scores:dict[str,float]=Field(default_factory=dict)
    evidence_references:list[str]=Field(default_factory=list)
    risk_flags:list[str]=Field(default_factory=list)
class ExecutionEvent(BaseModel): id:UUID=Field(default_factory=uuid4); task_id:UUID; event_type:str; payload:dict=Field(default_factory=dict); timestamp:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
