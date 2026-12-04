from pydantic import BaseModel,Field
from uuid import UUID,uuid4
from datetime import datetime,timezone,timedelta
from typing import Annotated,Literal
NonNegativeResource=Annotated[float,Field(ge=0,allow_inf_nan=False)]
class WorkerIdentity(BaseModel): id:UUID=Field(default_factory=uuid4); name:str=Field(min_length=1,max_length=120); node:str=Field(min_length=1,max_length=120); tenant_id:str=Field(min_length=1,max_length=120); capabilities:list[str]=Field(min_length=1); capacity:dict[str,NonNegativeResource]; active:bool=True; registered_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc)); last_heartbeat:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class WorkloadDefinition(BaseModel): id:UUID=Field(default_factory=uuid4); tenant_id:str=Field(min_length=1,max_length=120); owner:str=Field(min_length=1,max_length=120); kind:Literal['agent','simulation','evolution','learning','memory']; payload:dict; requirements:list[str]=Field(default_factory=list); resources:dict[str,NonNegativeResource]=Field(default_factory=dict); priority:int=Field(default=5,ge=0,le=100); max_attempts:int=Field(default=3,ge=1,le=20); idempotency_key:str=Field(min_length=1,max_length=200)
class ExecutionLease(BaseModel): workload_id:UUID; worker_id:UUID; token:UUID=Field(default_factory=uuid4); expires_at:datetime; attempt:int=1
class WorkloadAssignment(BaseModel): id:UUID=Field(default_factory=uuid4); workload_id:UUID; worker_id:UUID; workload:WorkloadDefinition; lease:ExecutionLease; assigned_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class DistributedEvent(BaseModel): id:UUID=Field(default_factory=uuid4); tenant_id:str; workload_id:UUID|None=None; kind:str; payload:dict={}; sequence:int=0; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class NodeHealth(BaseModel): worker_id:UUID; healthy:bool; lag_seconds:float; observed_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class ResourceAllocation(BaseModel): worker_id:UUID; workload_id:UUID; allocated:dict[str,float]; decision:str
class FailureReport(BaseModel): workload_id:UUID; reason:str; attempt:int; recoverable:bool=True
