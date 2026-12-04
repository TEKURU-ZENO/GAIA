from .contracts import *
import builtins
import sqlite3,os,json,random,statistics
from threading import RLock,local
from uuid import uuid4
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
from security.tenant_storage import sqlite_tenant_path,configure_postgres_connection

class _Connection:
 def __init__(self,raw,postgres=False):self.raw=raw;self.postgres=postgres
 def __enter__(self):self.raw.__enter__();return self
 def __exit__(self,*args):
  try:return self.raw.__exit__(*args)
  finally:self.raw.close()
 def execute(self,sql,args=()):return self.raw.execute(sql.replace('?','%s') if self.postgres else sql,args)
 def executemany(self,sql,rows):
  if not self.postgres:return self.raw.executemany(sql,rows)
  cursor=self.raw.cursor()
  try:return cursor.executemany(sql.replace('?','%s'),rows)
  finally:cursor.close()
 def executescript(self,sql):
  for statement in sql.split(';'):
   if statement.strip():self.execute(statement)

class WorldEngine:
 def __init__(self,path=None):
  self._lock_guard=RLock();self._world_locks={};self._tick_local=local()
  self.url=os.getenv("GAIA_DATABASE_URL");self.postgres=False;self.explicit_path=path is not None
  if self.url and path is None:
   try:import psycopg
   except ImportError as e:raise RuntimeError("Install psycopg[binary] for PostgreSQL world storage") from e
   self.psycopg=psycopg;self.postgres=True;self.path=None
  else:self.path=Path(path or os.getenv("GAIA_WORLD_DB_PATH",os.getenv("GAIA_DB_PATH",".gaia/gaia.db")));self.path.parent.mkdir(parents=True,exist_ok=True)
  with self.db() as d:d.executescript('''CREATE TABLE IF NOT EXISTS worlds(id TEXT PRIMARY KEY,definition TEXT,state TEXT);CREATE TABLE IF NOT EXISTS world_events(id TEXT PRIMARY KEY,world_id TEXT,tick INTEGER,kind TEXT,body TEXT,UNIQUE(world_id,id));CREATE INDEX IF NOT EXISTS world_tick_idx ON world_events(world_id,tick);CREATE TABLE IF NOT EXISTS world_actions(id TEXT PRIMARY KEY,world_id TEXT,tick INTEGER,body TEXT,idempotency_key TEXT,UNIQUE(world_id,idempotency_key));CREATE TABLE IF NOT EXISTS world_snapshots(world_id TEXT,tick INTEGER,body TEXT,PRIMARY KEY(world_id,tick));CREATE TABLE IF NOT EXISTS communities(id TEXT PRIMARY KEY,world_id TEXT,body TEXT);CREATE TABLE IF NOT EXISTS organizations(id TEXT PRIMARY KEY,world_id TEXT,body TEXT);CREATE TABLE IF NOT EXISTS institutions(id TEXT PRIMARY KEY,world_id TEXT,body TEXT);CREATE TABLE IF NOT EXISTS governance_proposals(id TEXT PRIMARY KEY,world_id TEXT,body TEXT);CREATE TABLE IF NOT EXISTS resolved_actions(id TEXT PRIMARY KEY,world_id TEXT,tick INTEGER,result TEXT);CREATE TABLE IF NOT EXISTS world_tick_resolutions(world_id TEXT,tick INTEGER,request_key TEXT,token TEXT,status TEXT,result TEXT,started_at TEXT,PRIMARY KEY(world_id,tick),UNIQUE(world_id,request_key));''')
 def _lock_for(self,wid):
  with self._lock_guard:return self._world_locks.setdefault(str(wid),RLock())
 def db(self):
  if self.postgres:return _Connection(configure_postgres_connection(self.psycopg.connect(self.url)),True)
  path=sqlite_tenant_path(self.path,explicit=self.explicit_path);path.parent.mkdir(parents=True,exist_ok=True)
  return _Connection(sqlite3.connect(path),False)
 def create(self,definition:WorldDefinition):
  if definition.width<1 or definition.height<1 or definition.population_size<1 or definition.population_size>5000:raise ValueError("Invalid world dimensions or population size")
  rng=random.Random(definition.seed); profiles=[]
  if definition.agent_ids and len(definition.agent_ids)!=definition.population_size:raise ValueError("agent_ids count must match population_size")
  occupations=["farmer","researcher","builder","trader"]
  goals_by_occupation={"farmer":["maintain resources","secure food"],"researcher":["share knowledge","learn"],"builder":["maintain resources","develop community"],"trader":["trade fairly","maintain resources"]}
  consumption=definition.rules.get("consumption_per_tick",{})
  needs={name:max(float(amount),.1)*int(definition.rules.get("starvation_grace_ticks",3)) for name,amount in consumption.items() if name in definition.resources}
  if not needs and definition.resources:needs={next(iter(definition.resources)):1.0}
  for i in range(definition.population_size):
   occupation=occupations[i%len(occupations)]
   traits={name:round(rng.random(),6) for name in ("sociability","curiosity","risk_tolerance","resourcefulness")}
   profiles.append(AgentWorldProfile(agent_id=definition.agent_ids[i] if definition.agent_ids else uuid5(NAMESPACE_URL,f"gaia:{definition.seed}:agent:{i}"),world_id=definition.id,x=rng.randrange(definition.width),y=rng.randrange(definition.height),occupation=occupation,resources={k:2.0 for k in definition.resources},needs=needs.copy(),goals=goals_by_occupation[occupation].copy(),traits=traits))
  state=WorldState(world_id=definition.id,stock={k:float(definition.rules.get("resource_capacity",100))/2 for k in definition.resources},treasury={k:0.0 for k in definition.resources},profiles=profiles,rng_state=json.dumps(rng.getstate()))
  with self.db() as d:d.execute('INSERT INTO worlds VALUES(?,?,?)',(str(definition.id),definition.model_dump_json(),state.model_dump_json()))
  self.event(WorldEvent(world_id=definition.id,tick=0,kind="world.created",payload={"seed":definition.seed,"config_version":definition.config_version,"population":len(profiles)}));self.snapshot(definition.id)
  return definition,state
 def get(self,wid):
  with self.db() as d:r=d.execute('SELECT definition,state FROM worlds WHERE id=?',(str(wid),)).fetchone()
  return (WorldDefinition.model_validate_json(r[0]),WorldState.model_validate_json(r[1])) if r else None
 def list(self):
  with self.db() as d:rows=d.execute('SELECT definition,state FROM worlds ORDER BY id DESC').fetchall()
  return [(WorldDefinition.model_validate_json(a),WorldState.model_validate_json(b)) for a,b in rows]
 def save(self,definition,state):
  state.updated_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc)
  with self.db() as d:d.execute('UPDATE worlds SET state=? WHERE id=?',(state.model_dump_json(),str(state.world_id)))
 def event(self,e):
  pending=getattr(self._tick_local,'events',None)
  if pending is not None:
   pending.append((str(e.id),str(e.world_id),e.tick,e.kind,e.model_dump_json()))
   return
  with self.db() as d:d.execute('INSERT INTO world_events VALUES(?,?,?,?,?) ON CONFLICT(world_id,id) DO NOTHING',(str(e.id),str(e.world_id),e.tick,e.kind,e.model_dump_json()))
 def events(self,wid,after=0):
  with self.db() as d:rows=d.execute('SELECT body FROM world_events WHERE world_id=? AND tick>=? ORDER BY tick,id',(str(wid),after)).fetchall()
  return [WorldEvent.model_validate_json(r[0]) for r in rows]
 def propose(self,a:WorldAction):
  pair=self.get(a.world_id)
  if not pair:raise ValueError("Unknown world")
  definition,state=pair
  if state.status!="running" or a.tick!=state.tick:raise ValueError("World must be running and action tick must match")
  profile=next((p for p in state.profiles if p.agent_id==a.agent_id and p.active),None)
  if not profile:raise ValueError("Agent is not active in this world")
  self.validate_action(a,definition,state)
  inserted=self.persist_action(a)
  if inserted:self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{a.world_id}:{a.tick}:action-proposed:{a.id}"),world_id=a.world_id,tick=a.tick,kind="action.proposed",actor_id=a.agent_id,payload=a.model_dump(mode="json")))
  return a
 def persist_action(self,a):
  with self.db() as d:
   cur=d.execute('INSERT INTO world_actions(id,world_id,tick,body,idempotency_key) VALUES(?,?,?,?,?) ON CONFLICT(world_id,idempotency_key) DO NOTHING',(str(a.id),str(a.world_id),a.tick,a.model_dump_json(),a.idempotency_key or str(a.id)))
   return cur.rowcount>0
 def validate_action(self,a,definition,state):
  if a.kind in ("gather","trade") and a.resource not in definition.resources:raise ValueError("Unknown resource")
  if a.kind=="gather" and (a.amount<=0 or a.amount>float(definition.rules.get("gather_per_action",1))):raise ValueError("Gather amount exceeds per-action rule")
  if a.kind=="trade":
   if a.target_agent is None or a.amount<=0:raise ValueError("Trade requires target and positive amount")
   if not definition.resources[a.resource].transferable:raise ValueError("Resource is not transferable")
  if a.kind=="move":
   try:x,y=[int(v) for v in a.target.split(',')]
   except Exception:raise ValueError("Move target must be x,y")
   if not(0<=x<definition.width and 0<=y<definition.height):raise ValueError("Move target outside world")
  if a.kind=="propose_rule":
   if not a.rule_name or a.rule_name not in {"gather_per_action","resource_tax","movement_allowed","trade_allowed"} or a.rule_value is None:raise ValueError("Unsupported or incomplete governance rule proposal")
   if a.rule_name=="gather_per_action" and (not isinstance(a.rule_value,(int,float)) or not 0<=a.rule_value<=10):raise ValueError("Gather quota must be between 0 and 10")
   if a.rule_name=="resource_tax" and (not isinstance(a.rule_value,(int,float)) or not 0<=a.rule_value<=.5):raise ValueError("Resource tax must be between 0 and 0.5")
   if a.rule_name in {"movement_allowed","trade_allowed"} and a.rule_value not in ("true","false"):raise ValueError("Boolean institution values must be 'true' or 'false'")
  if a.kind=="vote" and (not a.target or a.amount not in (0,1)):raise ValueError("Vote requires proposal id and amount 1 (yes) or 0 (no)")
 def tick(self,wid,actions:builtins.list[WorldAction]|None=None,expected_tick:int|None=None,idempotency_key:str|None=None):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  inferred=actions[0].tick if actions else pair[1].tick
  tick_no=inferred if expected_tick is None else expected_tick
  request_key=idempotency_key or f"tick:{tick_no}"
  with self._lock_for(wid):
   prior,token=self._claim_tick(wid,tick_no,request_key)
   if token is None:return prior
   self._tick_local.events=[]
   try:return self._resolve_tick(wid,actions,tick_no,token)
   except Exception:
    self._abort_tick(wid,tick_no,token);raise
   finally:self._tick_local.events=None
 def _claim_tick(self,wid,tick_no,request_key):
  token=str(uuid4())
  with self.db() as d:
   old=d.execute('SELECT tick,status,result,started_at FROM world_tick_resolutions WHERE world_id=? AND request_key=?',(str(wid),request_key)).fetchone()
   if old and old[1]=='completed':return self._decode_tick_result(old[2]),None
   if old and old[1]=='running':
    age=(__import__('datetime').datetime.now(__import__('datetime').timezone.utc)-__import__('datetime').datetime.fromisoformat(old[3])).total_seconds()
    if age<float(os.getenv('GAIA_WORLD_TICK_LEASE_SECONDS','600')):raise ValueError('Tick request is already being resolved')
    d.execute("UPDATE world_tick_resolutions SET status='failed' WHERE world_id=? AND tick=?",(str(wid),old[0]));old=(old[0],'failed',None,old[3])
   if old and old[1]=='failed':
    d.execute("UPDATE world_tick_resolutions SET status='running',token=?,started_at=?,result=NULL WHERE world_id=? AND tick=?",(token,__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),str(wid),old[0]));return None,token
   inserted=d.execute("INSERT INTO world_tick_resolutions(world_id,tick,request_key,token,status,result,started_at) VALUES(?,?,?,?,'running',NULL,?) ON CONFLICT DO NOTHING",(str(wid),tick_no,request_key,token,__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()))
   if inserted.rowcount==0:
    row=d.execute('SELECT status,result FROM world_tick_resolutions WHERE world_id=? AND tick=?',(str(wid),tick_no)).fetchone()
    if row and row[0]=='completed':return self._decode_tick_result(row[1]),None
    if row and row[0]=='running':raise ValueError('Tick already resolved or in progress; use the original idempotency key')
    raise ValueError('Tick resolution record conflicts with an existing request')
  return None,token
 def _decode_tick_result(self,raw):
  data=json.loads(raw);return WorldState.model_validate(data['state']),data['results'],data['metrics']
 def _abort_tick(self,wid,tick_no,token):
  with self.db() as d:d.execute("UPDATE world_tick_resolutions SET status='failed' WHERE world_id=? AND tick=? AND token=? AND status='running'",(str(wid),tick_no,token))
 def _resolve_tick(self,wid,actions,expected_tick,token):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  definition,state=pair
  if state.status!="running":raise ValueError("World is not running")
  if state.tick!=expected_tick:raise ValueError(f"Stale tick request: expected {state.tick}, got {expected_tick}")
  current=actions if actions is not None else self.pending(wid,state.tick)
  policy_info={}
  if not current:
   current,policy_info=self._choose_actions(definition,state)
   for action in current:
    info=policy_info[action.id]
    self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{action.id}:selected"),world_id=wid,tick=state.tick,kind="agent.action_selected",actor_id=action.agent_id,payload={"action_id":str(action.id),"action":action.kind,"reason":info["reason"],"goal":info["goal"],"need":info["need"]}))
  results=[]; capacity=float(definition.rules.get("resource_capacity",100))
  for action in current:
   if action.tick==state.tick and action.world_id==wid:self.propose(action)
  # deterministic conflict order: submitted sequence then agent UUID; resource claims cannot overdraw.
  current=sorted(current,key=lambda a:(a.agent_id.hex,a.id.hex)); seen=set()
  for a in current:
   if a.tick!=state.tick or a.agent_id in seen:continue
   seen.add(a.agent_id); p=next((x for x in state.profiles if x.agent_id==a.agent_id and x.active),None)
   if p is None:continue
   ok=False; reason=""
   try:self.validate_action(a,definition,state)
   except ValueError as e:
    self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{a.id}:rejected"),world_id=wid,tick=state.tick,kind="action.rejected",actor_id=a.agent_id,payload={"action_id":str(a.id),"reason":str(e)}));results.append({"action_id":str(a.id),"success":False,"reason":str(e)});continue
   if a.kind=="gather":
    quota=float(definition.rules.get("gather_per_action",1));tax=float(definition.rules.get("resource_tax",0))
    for institution in self.institutions(wid):
     if institution.status=="active" and institution.rule.startswith("gather_per_action="):quota=min(quota,float(institution.rule.split("=",1)[1]))
     if institution.status=="active" and institution.rule.startswith("resource_tax="):tax=max(tax,min(.5,float(institution.rule.split("=",1)[1])))
    available=state.stock.get(a.resource or "",0); take=min(a.amount,available,quota)
    if take>0:state.stock[a.resource]-=take;p.resources[a.resource]=p.resources.get(a.resource,0)+take*(1-tax);state.treasury[a.resource]=state.treasury.get(a.resource,0)+take*tax;ok=True
    else:reason="resource depleted"
   elif a.kind=="trade":
    receiver=next((x for x in state.profiles if x.agent_id==a.target_agent and x.active),None)
    trade_allowed=not any(i.status=="active" and i.rule=="trade_allowed=false" for i in self.institutions(wid))
    if trade_allowed and receiver and receiver.agent_id!=p.agent_id and p.resources.get(a.resource or "",0)>=a.amount:p.resources[a.resource]-=a.amount;receiver.resources[a.resource]=receiver.resources.get(a.resource,0)+a.amount;ok=True
    else:reason="invalid receiver or insufficient balance"
   elif a.kind=="move":
    x,y=[int(v) for v in a.target.split(',')]
    movement_allowed=not any(i.status=="active" and i.rule=="movement_allowed=false" for i in self.institutions(wid))
    if movement_allowed and 0<=x<definition.width and 0<=y<definition.height:p.x=x;p.y=y;ok=True
    else:reason="outside world boundary"
   elif a.kind=="share_knowledge":ok=True
   elif a.kind=="propose_rule":
    proposal=GovernanceProposal(id=uuid5(NAMESPACE_URL,f"{a.id}:proposal"),world_id=wid,proposer_id=p.agent_id,tick=state.tick,rule_name=a.rule_name,rule_value=a.rule_value)
    with self.db() as db:db.execute('INSERT INTO governance_proposals VALUES(?,?,?) ON CONFLICT(id) DO NOTHING',(str(proposal.id),str(wid),proposal.model_dump_json()))
    self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{a.id}:governance-proposed"),world_id=wid,tick=state.tick,kind="governance.proposed",actor_id=p.agent_id,payload=proposal.model_dump(mode="json")));ok=True
   elif a.kind=="vote":
    with self.db() as db:record=db.execute('SELECT body FROM governance_proposals WHERE id=? AND world_id=?',(a.target,str(wid))).fetchone()
    if record:
     proposal=GovernanceProposal.model_validate_json(record[0]);proposal.votes[str(p.agent_id)]=bool(a.amount)
     with self.db() as db:db.execute('UPDATE governance_proposals SET body=? WHERE id=?',(proposal.model_dump_json(),str(proposal.id)))
     if proposal.status=="open" and len(proposal.votes)>=len([x for x in state.profiles if x.active])//2+1:
      yes=sum(proposal.votes.values())
      if yes>=len(proposal.votes)//2+1:
       rule=f"{proposal.rule_name}={proposal.rule_value}"
       self.adopt_institution(InstitutionDefinition(id=uuid5(NAMESPACE_URL,f"{proposal.id}:institution"),world_id=wid,name=f"Rule {proposal.rule_name}",rule=rule,adopted_tick=state.tick))
      proposal.status="adopted" if yes>=len(proposal.votes)//2+1 else "rejected"
      with self.db() as db:db.execute('UPDATE governance_proposals SET body=? WHERE id=?',(proposal.model_dump_json(),str(proposal.id)))
     ok=True
    else:reason="unknown proposal"
   elif a.kind=="retire":p.active=False;ok=True
   elif a.kind=="rest":ok=True
   self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{a.id}:resolved"),world_id=wid,tick=state.tick,kind="action.resolved",actor_id=a.agent_id,payload={"action":a.kind,"success":ok,"reason":reason,"resource":a.resource,"amount":a.amount}))
   state.action_counts[a.kind]=state.action_counts.get(a.kind,0)+1
   if a.id in policy_info:
    state.autonomous_action_count+=1
    if policy_info[a.id]["goal_aligned"]:state.goal_aligned_action_count+=1
   if ok and a.kind=="share_knowledge":p.resources["knowledge"]=p.resources.get("knowledge",0)+.1
   results.append({"action_id":str(a.id),"success":ok,"reason":reason})
  consumption=definition.rules.get("consumption_per_tick",{})
  for profile in state.profiles:
   if not profile.active:continue
   for resource,amount in consumption.items():
    if resource not in definition.resources:continue
    has=profile.resources.get(resource,0); used=min(has,float(amount));profile.resources[resource]=has-used
    if used<float(amount):
     profile.starvation_ticks+=1;profile.health=max(0,profile.health-.1)
    else:profile.starvation_ticks=0;profile.health=min(1,profile.health+.02)
   if profile.starvation_ticks>=int(definition.rules.get("starvation_grace_ticks",3)):
    profile.active=False;self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{wid}:{state.tick}:retirement:{profile.agent_id}"),world_id=wid,tick=state.tick,kind="agent.retired",actor_id=profile.agent_id,payload={"reason":"resource deprivation"}))
  for name,res in definition.resources.items():
   if res.renewable:state.stock[name]=min(capacity,state.stock.get(name,0)+res.regeneration_rate)
   if res.production_rate>0:
    produced=sum(1 for profile in state.profiles if profile.active and profile.occupation in res.producer_occupations)*res.production_rate
    state.stock[name]=min(capacity,state.stock.get(name,0)+produced)
  hazard=float(state.environment.get("hazard",0));state.environment["quality"]=max(0,min(1,state.environment.get("quality",1)-hazard*.01));state.tick+=1
  self.event(WorldEvent(id=uuid5(NAMESPACE_URL,f"{wid}:{state.tick}:tick-completed"),world_id=wid,tick=state.tick,kind="tick.completed",payload={"actions":len(results),"environment":state.environment}))
  metrics=self.metrics(wid,state_override=state)
  encoded=json.dumps({"state":json.loads(state.model_dump_json()),"results":results,"metrics":metrics},sort_keys=True)
  with self.db() as db:
   pending_events=self._tick_local.events or []
   if pending_events:db.executemany('INSERT INTO world_events VALUES(?,?,?,?,?) ON CONFLICT(world_id,id) DO NOTHING',pending_events)
   db.execute('UPDATE worlds SET state=? WHERE id=?',(state.model_dump_json(),str(wid)))
   cur=db.execute("UPDATE world_tick_resolutions SET status='completed',result=? WHERE world_id=? AND tick=? AND token=? AND status='running'",(encoded,str(wid),expected_tick,token))
   if cur.rowcount!=1:raise RuntimeError("Tick ownership lost before commit")
  self.snapshot(wid)
  return state,results,metrics
 def pending(self,wid,tick):
  with self.db() as d:rows=d.execute('SELECT body FROM world_actions WHERE world_id=? AND tick=?',(str(wid),tick)).fetchall()
  return [WorldAction.model_validate_json(x[0]) for x in rows]
 def lifecycle(self,wid,status):
  if status not in {"running","paused","stopped"}:raise ValueError("Invalid world lifecycle")
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  definition,state=pair
  if status=="running" and state.status not in ("paused","running"):raise ValueError("Stopped world cannot resume")
  state.status=status;self.save(definition,state);self.event(WorldEvent(world_id=wid,tick=state.tick,kind="world."+status));return state
 def snapshot(self,wid):
  pair=self.get(wid)
  if not pair:return None
  d,s=pair;snap=SimulationSnapshot(world_id=wid,tick=s.tick,state=s,metrics=self.metrics(wid))
  with self.db() as db:db.execute('INSERT INTO world_snapshots VALUES(?,?,?) ON CONFLICT(world_id,tick) DO UPDATE SET body=excluded.body',(str(wid),s.tick,snap.model_dump_json()))
  return snap
 def restore(self,wid,tick):
  with self.db() as d:r=d.execute('SELECT body FROM world_snapshots WHERE world_id=? AND tick=?',(str(wid),tick)).fetchone()
  if not r:raise ValueError("Snapshot not found")
  snap=SimulationSnapshot.model_validate_json(r[0]);pair=self.get(wid);self.save(pair[0],snap.state);self.event(WorldEvent(world_id=wid,tick=tick,kind="world.restored",payload={"snapshot_tick":tick}));return snap.state
 def replay(self,wid,from_tick=0,to_tick=None):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  end=pair[1].tick if to_tick is None else to_tick
  if from_tick<0 or end<from_tick or end>pair[1].tick:raise ValueError("Replay interval is outside persisted history")
  events=self.events(wid,from_tick)
  return [e for e in events if e.tick<=end]
 def metrics(self,wid,state_override=None):
  pair=self.get(wid)
  if not pair:return {}
  d,s=pair
  if state_override is not None:s=state_override
  wealth=[sum(p.resources.values()) for p in s.profiles]
  with self.db() as db:n=db.execute('SELECT COUNT(*) FROM world_events WHERE world_id=?',(str(wid),)).fetchone()[0]
  occupations={}
  for p in s.profiles:
   if p.active:occupations[p.occupation]=occupations.get(p.occupation,0)+1
  satisfaction=[]
  for p in s.profiles:
   if not p.active:continue
   satisfaction.extend(min(1.0,max(0.0,p.resources.get(name,0)/need)) for name,need in p.needs.items() if need>0)
  return {"tick":s.tick,"population":sum(p.active for p in s.profiles),"retired_population":sum(not p.active for p in s.profiles),"occupations":occupations,"resource_stock":s.stock,"treasury":s.treasury,"mean_agent_wealth":statistics.mean(wealth) if wealth else 0,"wealth_gini":self.gini(wealth),"mean_need_satisfaction":statistics.mean(satisfaction) if satisfaction else 1.0,"agents_with_unmet_needs":sum(1 for p in s.profiles if p.active and any(p.resources.get(name,0)<need for name,need in p.needs.items())),"action_counts":s.action_counts,"autonomous_action_count":s.autonomous_action_count,"goal_aligned_action_count":s.goal_aligned_action_count,"environment_quality":s.environment.get("quality"),"event_count":n}

 def _choose_actions(self,definition,state):
  """Choose one bounded, deterministic local-policy action per active profile."""
  active=sorted((p for p in state.profiles if p.active),key=lambda p:p.agent_id.hex)
  actions=[];details={};quota=max(0.0,float(definition.rules.get("gather_per_action",1)))
  institutions=self.institutions(definition.id)
  if any(i.status=="active" and i.rule.startswith("gather_per_action=") for i in institutions):
   quota=min(quota,min(float(i.rule.split("=",1)[1]) for i in institutions if i.status=="active" and i.rule.startswith("gather_per_action=")))
  trade_allowed=not any(i.status=="active" and i.rule=="trade_allowed=false" for i in institutions)
  movement_allowed=not any(i.status=="active" and i.rule=="movement_allowed=false" for i in institutions)
  for p in active:
   goals=[g.lower() for g in p.goals];options=[]
   # Survival needs outrank discretionary goals; profile needs are explicit target stocks.
   for resource,need in sorted(p.needs.items()):
    if resource not in definition.resources or need<=0:continue
    deficit=max(0.0,float(need)-p.resources.get(resource,0))
    if deficit and state.stock.get(resource,0)>0 and quota>0:
     score=4.0*min(1.0,deficit/need)+.15*p.traits.get("resourcefulness",0)
     options.append((score,"gather",resource,min(deficit,quota),"unmet resource need",resource,True))
   if "knowledge" in definition.resources and any(any(term in g for term in ("knowledge","learn","research","share")) for g in goals):
    score=1.0+p.traits.get("curiosity",0)
    options.append((score,"share_knowledge",None,0,"knowledge goal",None,True))
   if trade_allowed and any(any(term in g for term in ("trade","cooperat","share resource")) for g in goals):
    for resource,need in sorted(p.needs.items()):
     surplus=p.resources.get(resource,0)-need
     target=next((other for other in active if other.agent_id!=p.agent_id and other.resources.get(resource,0)<other.needs.get(resource,0)),None)
     if surplus>0 and target:
      deficit=target.needs.get(resource,0)-target.resources.get(resource,0)
      amount=min(surplus,deficit,quota if quota>0 else surplus)
      options.append((.8+p.traits.get("sociability",0),"trade",resource,amount,"cooperative trade goal",str(target.agent_id),True));break
   if movement_allowed and any(any(term in g for term in ("explor","expand","migrat")) for g in goals):
    # The seeded local RNG creates a stable destination per world/tick/agent.
    seed=definition.seed ^ state.tick ^ p.agent_id.int
    rng=random.Random(seed);x=rng.randrange(definition.width);y=rng.randrange(definition.height)
    if (x,y)!=(p.x,p.y):options.append((.5+p.traits.get("curiosity",0)+p.traits.get("risk_tolerance",0),"move",None,0,"exploration goal",f"{x},{y}",True))
   if options:
    # Stable tie-breaking keeps decisions reproducible across processes/platforms.
    selected=sorted(options,key=lambda item:(-item[0],item[1],item[2] or "",item[5] or ""))[0]
    _,kind,resource,amount,reason,target,aligned=selected
   else:kind,resource,amount,reason,target,aligned="rest",None,0,"no unmet need or actionable goal",None,False
   action=WorldAction(id=uuid5(NAMESPACE_URL,f"{definition.id}:{state.tick}:policy:{p.agent_id}"),world_id=definition.id,agent_id=p.agent_id,tick=state.tick,kind=kind,resource=resource,amount=amount,target_agent=UUID(target) if kind=="trade" and target else None,target=target if kind=="move" else None,idempotency_key=f"policy:{state.tick}:{p.agent_id}")
   if kind=="gather":goal=next((g for g in p.goals if "resource" in g.lower() or resource in g.lower()),None)
   elif kind=="trade":goal=next((g for g in p.goals if any(term in g.lower() for term in ("trade","cooperat","share resource"))),None)
   elif kind=="move":goal=next((g for g in p.goals if any(term in g.lower() for term in ("explor","expand","migrat"))),None)
   elif kind=="share_knowledge":goal=next((g for g in p.goals if any(term in g.lower() for term in ("knowledge","learn","research","share"))),None)
   else:goal=None
   actions.append(action);details[action.id]={"reason":reason,"goal":goal,"need":resource if kind=="gather" else None,"goal_aligned":aligned}
  return actions,details
 def gini(self,x):
  if not x or sum(x)==0:return 0
  a=sorted(x);n=len(a);return sum((2*i-n-1)*v for i,v in enumerate(a,1))/(n*sum(a))

 def create_community(self,c:CommunityDefinition):
  pair=self.get(c.world_id)
  if not pair:raise ValueError("Unknown world")
  active={p.agent_id for p in pair[1].profiles if p.active}
  if len(set(c.members))!=len(c.members) or not set(c.members).issubset(active):raise ValueError("Community members must be unique active world agents")
  with self.db() as d:d.execute('INSERT INTO communities VALUES(?,?,?)',(str(c.id),str(c.world_id),c.model_dump_json()))
  self.event(WorldEvent(world_id=c.world_id,tick=self.get(c.world_id)[1].tick,kind="community.created",payload=c.model_dump(mode="json")));return c
 def create_organization(self,o:OrganizationDefinition):
  pair=self.get(o.world_id)
  if not pair:raise ValueError("Unknown world")
  active={p.agent_id for p in pair[1].profiles if p.active}
  if len(set(o.members))!=len(o.members) or not set(o.members).issubset(active):raise ValueError("Organization members must be unique active world agents")
  with self.db() as d:d.execute('INSERT INTO organizations VALUES(?,?,?)',(str(o.id),str(o.world_id),o.model_dump_json()))
  self.event(WorldEvent(world_id=o.world_id,tick=self.get(o.world_id)[1].tick,kind="organization.created",payload=o.model_dump(mode="json")));return o
 def adopt_institution(self,i:InstitutionDefinition):
  if not self.get(i.world_id):raise ValueError("Unknown world")
  with self.db() as d:d.execute('INSERT INTO institutions VALUES(?,?,?)',(str(i.id),str(i.world_id),i.model_dump_json()))
  self.event(WorldEvent(world_id=i.world_id,tick=i.adopted_tick,kind="institution.adopted",payload=i.model_dump(mode="json")));return i
 def proposals(self,wid,open_only=False):
  with self.db() as d:rows=d.execute('SELECT body FROM governance_proposals WHERE world_id=?',(str(wid),)).fetchall()
  proposals=[GovernanceProposal.model_validate_json(r[0]) for r in rows]
  return [p for p in proposals if not open_only or p.status=="open"]
 def spawn_agent(self,wid,occupation="generalist",resources=None,goals=None,needs=None,traits=None):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  d,s=pair
  if len(s.profiles)>=int(d.rules.get("population_capacity",5000)):raise ValueError("World population capacity reached")
  agent_id=uuid4();rng=random.Random(d.seed^s.tick^agent_id.int)
  default_needs={name:max(float(amount),.1)*int(d.rules.get("starvation_grace_ticks",3)) for name,amount in d.rules.get("consumption_per_tick",{}).items() if name in d.resources}
  if not default_needs and d.resources:default_needs={next(iter(d.resources)):1.0}
  if needs is not None and (any(k not in d.resources for k in needs) or any(float(v)<0 for v in needs.values())):raise ValueError("Agent needs must use defined resources and non-negative amounts")
  initial_traits={name:round(rng.random(),6) for name in ("sociability","curiosity","risk_tolerance","resourcefulness")}
  if traits is not None:
   if any(not 0<=float(v)<=1 for v in traits.values()):raise ValueError("Agent traits must be between 0 and 1")
   initial_traits.update({k:float(v) for k,v in traits.items()})
  p=AgentWorldProfile(agent_id=agent_id,world_id=wid,x=0,y=0,occupation=occupation,resources=resources or {k:0.0 for k in d.resources},needs=needs if needs is not None else default_needs,goals=goals or ["maintain resources"],traits=initial_traits)
  s.profiles.append(p);self.save(d,s);self.event(WorldEvent(world_id=wid,tick=s.tick,kind="agent.created",actor_id=p.agent_id,payload={"occupation":occupation}));self.snapshot(wid);return p
 def retire_agent(self,wid,agent_id,reason="retired"):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  d,s=pair;p=next((x for x in s.profiles if x.agent_id==agent_id),None)
  if not p:raise ValueError("Agent not in this world")
  if not p.active:raise ValueError("Agent already inactive")
  p.active=False;self.save(d,s);self.event(WorldEvent(world_id=wid,tick=s.tick,kind="agent.retired",actor_id=agent_id,payload={"reason":reason}));self.snapshot(wid);return p
 def migrate_community(self,wid,agent_id,community_id):
  pair=self.get(wid)
  if not pair:raise ValueError("Unknown world")
  d,s=pair;p=next((x for x in s.profiles if x.agent_id==agent_id and x.active),None)
  with self.db() as db:r=db.execute('SELECT body FROM communities WHERE id=? AND world_id=?',(str(community_id),str(wid))).fetchone()
  if not p or not r:raise ValueError("Active agent and destination community are required")
  community=CommunityDefinition.model_validate_json(r[0]);old=p.community_id
  if old:
   with self.db() as db:oldrow=db.execute('SELECT body FROM communities WHERE id=?',(str(old),)).fetchone()
   if oldrow:
    previous=CommunityDefinition.model_validate_json(oldrow[0]);previous.members=[x for x in previous.members if x!=agent_id]
    with self.db() as db:db.execute('UPDATE communities SET body=? WHERE id=?',(previous.model_dump_json(),str(old)))
  if agent_id not in community.members:community.members.append(agent_id)
  p.community_id=community_id
  with self.db() as db:db.execute('UPDATE communities SET body=? WHERE id=?',(community.model_dump_json(),str(community_id)))
  self.save(d,s);self.event(WorldEvent(world_id=wid,tick=s.tick,kind="agent.migrated",actor_id=agent_id,payload={"from":str(old) if old else None,"to":str(community_id)}));return p
 def institutions(self,wid):
  with self.db() as d:rows=d.execute('SELECT body FROM institutions WHERE world_id=?',(str(wid),)).fetchall()
  return [InstitutionDefinition.model_validate_json(x[0]) for x in rows]
 def social_structures(self,wid):
  with self.db() as d:
   c=d.execute('SELECT body FROM communities WHERE world_id=?',(str(wid),)).fetchall();o=d.execute('SELECT body FROM organizations WHERE world_id=?',(str(wid),)).fetchall()
  return {"communities":[CommunityDefinition.model_validate_json(x[0]) for x in c],"organizations":[OrganizationDefinition.model_validate_json(x[0]) for x in o]}
