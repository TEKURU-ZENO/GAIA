from pydantic import BaseModel,Field,ConfigDict,field_validator
from uuid import UUID,uuid4
from datetime import datetime,timezone
from typing import Literal
class Genome(BaseModel): model_config=ConfigDict(frozen=True); parameters:dict[str,float]; protected_fields:list[str]=["permissions","safety","evaluation","audit","world_rules"]
class Candidate(BaseModel): id:UUID=Field(default_factory=uuid4); version:int=1; name:str; genome:Genome; parents:list[UUID]=[]; generation:int=0; status:str="discovered"; objectives:dict[str,float]={}; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class Experiment(BaseModel):
 id:UUID=Field(default_factory=uuid4); seed:int=1; scenarios:list[str]=Field(default_factory=lambda:["scarcity","abundance"]); held_out_seed:int=991; held_out_seeds:list[int]=Field(default_factory=lambda:[1999,4001,8087,10007]); budget:int=12; config:dict=Field(default_factory=dict); status:str="created"
 @field_validator('scenarios')
 @classmethod
 def validate_scenarios(cls,value):
  if not value or not set(value).issubset({'scarcity','abundance','balanced'}):raise ValueError('Scenarios must be a nonempty subset of supported scenarios')
  return value
 @field_validator('budget')
 @classmethod
 def validate_budget(cls,value):
  if not 2<=value<=200:raise ValueError('Evaluation budget must be in [2, 200]')
  return value
 @field_validator('held_out_seeds')
 @classmethod
 def validate_held_out_seeds(cls,value,info):
  if len(value)>0 and len(set(value))!=len(value):raise ValueError('Held-out seeds must be unique')
  return value
class Fitness(BaseModel): candidate_id:UUID; experiment_id:UUID; seed:int; scenario:str="default"; split:Literal["train","validation","test"]; task_success:float=Field(default=0,ge=0,le=1); resource_efficiency:float=Field(default=0,ge=0,le=1); cooperation:float=Field(default=0,ge=0,le=1); constraint_compliance:float=Field(default=1,ge=0,le=1); robustness:float=Field(default=0,ge=0,le=1); cost:float=Field(default=0,ge=0); evaluated_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class Promotion(BaseModel): id:UUID=Field(default_factory=uuid4); candidate_id:UUID; previous_id:UUID|None=None; approver:str; evidence:dict; promoted_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class Rollback(BaseModel): id:UUID=Field(default_factory=uuid4); from_candidate:UUID; to_candidate:UUID; reason:str; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class Generation(BaseModel): id:UUID=Field(default_factory=uuid4); experiment_id:UUID; index:int; candidate_ids:list[UUID]; pareto_front:list[UUID]; diversity:float; seed:int
class Hypothesis(BaseModel): id:UUID=Field(default_factory=uuid4); statement:str; independent_variable:str; outcome:str; status:str="proposed"; experiment_id:UUID|None=None
