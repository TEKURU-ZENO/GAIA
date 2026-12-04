from pydantic import BaseModel,Field,ConfigDict,model_validator
from uuid import UUID,uuid4
from datetime import datetime,timezone
from typing import Literal
class ResourceDefinition(BaseModel): name:str; renewable:bool=False; regeneration_rate:float=0; transferable:bool=True; production_rate:float=0; producer_occupations:list[str]=Field(default_factory=list)
class WorldDefinition(BaseModel):
 model_config=ConfigDict(frozen=True)
 id:UUID=Field(default_factory=uuid4); name:str; config_version:str="1.0"; seed:int=1; width:int=8; height:int=8; population_size:int=5; agent_ids:list[UUID]=Field(default_factory=list)
 resources:dict[str,ResourceDefinition]=Field(default_factory=lambda:{"food":ResourceDefinition(name="food",renewable=True,regeneration_rate=.1),"knowledge":ResourceDefinition(name="knowledge",renewable=True,regeneration_rate=.05)})
 rules:dict=Field(default_factory=lambda:{"resource_capacity":100,"gather_per_action":1,"consumption_per_tick":{"food":0.1},"starvation_grace_ticks":3})
 @model_validator(mode="after")
 def validate_world(self):
  if not self.name.strip() or not self.config_version.strip():raise ValueError("World name and config version are required")
  if self.width<1 or self.height<1 or not 1<=self.population_size<=5000:raise ValueError("World dimensions and population size are invalid")
  if self.agent_ids and (len(self.agent_ids)!=self.population_size or len(set(self.agent_ids))!=len(self.agent_ids)):raise ValueError("Agent IDs must be unique and match population_size")
  if not self.resources or any(key!=res.name for key,res in self.resources.items()):raise ValueError("Resource keys must match non-empty resource definitions")
  if any(r.regeneration_rate<0 or r.production_rate<0 for r in self.resources.values()):raise ValueError("Resource production and regeneration cannot be negative")
  rules=self.rules;capacity=float(rules.get("resource_capacity",100));quota=float(rules.get("gather_per_action",1));grace=int(rules.get("starvation_grace_ticks",3))
  if capacity<=0 or quota<=0 or grace<1:raise ValueError("World resource capacity, gather quota and starvation grace must be positive")
  if int(rules.get("population_capacity",5000))<self.population_size:raise ValueError("Population capacity is below the initial population")
  if any(float(v)<0 for v in rules.get("consumption_per_tick",{}).values()):raise ValueError("Consumption rates cannot be negative")
  return self
class AgentWorldProfile(BaseModel): agent_id:UUID; world_id:UUID; x:int=0; y:int=0; community_id:UUID|None=None; organization_id:UUID|None=None; occupation:str="generalist"; resources:dict[str,float]=Field(default_factory=dict); needs:dict[str,float]=Field(default_factory=lambda:{"food":1}); goals:list[str]=Field(default_factory=list); traits:dict[str,float]=Field(default_factory=dict); active:bool=True; health:float=1.0; starvation_ticks:int=0
class WorldState(BaseModel): world_id:UUID; tick:int=0; status:str="paused"; environment:dict=Field(default_factory=lambda:{"quality":1.0,"hazard":0.0}); stock:dict[str,float]=Field(default_factory=dict); treasury:dict[str,float]=Field(default_factory=dict); profiles:list[AgentWorldProfile]=Field(default_factory=list); rng_state:str=""; action_counts:dict[str,int]=Field(default_factory=dict); autonomous_action_count:int=0; goal_aligned_action_count:int=0; updated_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class WorldAction(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; agent_id:UUID; tick:int; kind:Literal["gather","trade","move","share_knowledge","propose_rule","vote","rest","retire"]; resource:str|None=None; amount:float=0; target_agent:UUID|None=None; target:str|None=None; idempotency_key:str|None=None; rule_name:str|None=None; rule_value:float|str|None=None
class WorldEvent(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; tick:int; kind:str; actor_id:UUID|None=None; payload:dict=Field(default_factory=dict); created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class CommunityDefinition(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; name:str; members:list[UUID]=[]; purpose:str="mutual aid"
class OrganizationDefinition(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; name:str; members:list[UUID]=[]; purpose:str; rules:list[str]=[]
class InstitutionDefinition(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; name:str; rule:str; adopted_tick:int=0; status:str="active"
class SimulationSnapshot(BaseModel): world_id:UUID; tick:int; state:WorldState; metrics:dict={}; created_at:datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
class GovernanceProposal(BaseModel): id:UUID=Field(default_factory=uuid4); world_id:UUID; proposer_id:UUID; tick:int; rule_name:str; rule_value:float|str; votes:dict[str,bool]=Field(default_factory=dict); status:str="open"
