import asyncio, threading, time, os, hmac, json
from datetime import datetime,timezone
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from uuid import UUID,uuid5,NAMESPACE_URL
from gaia_core.contracts import *
from gaia_core.registry import AgentRegistry, initial_population
from gaia_core.planner import plan_task
from gaia_core.store import Store
from gaia_core.cognition import provider
from gaia_core.runtime import Runtime
from gaia_core.workflow import build_workflow
from memory.service import MemoryService
from memory.contracts import *
from simulation.engine import WorldEngine
from simulation.contracts import WorldDefinition,WorldAction,CommunityDefinition,OrganizationDefinition,InstitutionDefinition
from evolution.service import EvolutionService
from evolution.contracts import Candidate,Genome,Experiment,Hypothesis
from distributed.control_plane import ControlPlane
from distributed.contracts import WorkerIdentity,WorkloadDefinition
from security.tenancy import tenant_context
from fastapi import Depends, Header
from fastapi.responses import PlainTextResponse
from observability.metrics import Metrics
from security.tenant_storage import tenant_scope,current_tenant,tenant_isolation_enabled

class TenantBoundaryMiddleware:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        path=scope.get('path','')
        if scope['type']!='http' or not path.startswith('/api/v1/') or path=='/api/v1/health':
            await self.app(scope,receive,send);return
        headers={k.decode().lower():v.decode() for k,v in scope.get('headers',[])}
        configured=os.getenv('GAIA_API_KEYS','').strip();requested=headers.get('x-gaia-tenant')
        tenant=requested or 'development';detail=None;status=403
        if not configured:
            if tenant!='development':detail='Only development tenant is enabled'
        else:
            pairs=dict(item.split(':',1) for item in configured.split(',') if ':' in item)
            authorization=headers.get('authorization','')
            token=authorization[7:] if authorization.lower().startswith('bearer ') else ''
            resolved=next((tenant_id for key,tenant_id in pairs.items() if hmac.compare_digest(key,token)),None)
            if not resolved:detail='Tenant authorization failed';status=401
            elif requested and requested!=resolved:detail='Tenant authorization failed'
            else:tenant=resolved
        if detail:
            body=json.dumps({'detail':detail}).encode()
            await send({'type':'http.response.start','status':status,'headers':[(b'content-type',b'application/json'),(b'content-length',str(len(body)).encode())]})
            await send({'type':'http.response.body','body':body});return
        with tenant_scope(tenant):
            if configured:
                try:prepare_tenant_storage(tenant)
                except Exception as exc:
                    body=json.dumps({'detail':'Tenant storage initialization failed','error':type(exc).__name__}).encode()
                    await send({'type':'http.response.start','status':503,'headers':[(b'content-type',b'application/json'),(b'content-length',str(len(body)).encode())]})
                    await send({'type':'http.response.body','body':body});return
            await self.app(scope,receive,send)

@asynccontextmanager
async def app_lifespan(_app):
    global lease_reaper
    lease_reaper=asyncio.create_task(lease_reaper_loop())
    try:yield
    finally:
        if lease_reaper:
            lease_reaper.cancel()
            try:await lease_reaper
            except asyncio.CancelledError:pass

app=FastAPI(title="GAIA Civilization Foundation",version="0.1.0",lifespan=app_lifespan)
app.add_middleware(TenantBoundaryMiddleware)
def require_governance(authorization:str|None):
    secret=os.getenv("GAIA_GOVERNANCE_TOKEN")
    if not secret:raise HTTPException(503,"Set GAIA_GOVERNANCE_TOKEN before enabling governed operations")
    token=(authorization or "")
    if token.lower().startswith("bearer "):token=token[7:]
    if not hmac.compare_digest(token,secret):raise HTTPException(403,"Governance approval token required")
class TenantRegistry:
    def __init__(self):self._registries={};self._lock=threading.RLock()
    def install(self,tenant,registry):
        with self._lock:self._registries[tenant]=registry
    def _current(self):
        tenant=current_tenant()
        with self._lock:
            if tenant in self._registries:return self._registries[tenant]
            if not tenant_isolation_enabled() and 'development' in self._registries:return self._registries['development']
        raise RuntimeError(f'Tenant runtime is not initialized: {tenant}')
    def __getattr__(self,name):return getattr(self._current(),name)

_tenant_initialized=set();_tenant_initialization_lock=threading.RLock()
def prepare_tenant_storage(tenant):
    with _tenant_initialization_lock:
        if tenant in _tenant_initialized:return
        with tenant_scope(tenant):
            # Constructors provision each service's DDL within this tenant's PostgreSQL schema
            # or SQLite file before the first data request reaches a handler.
            Store().migrate();MemoryService();WorldEngine();EvolutionService();ControlPlane()
            tenant_store=Store();tenant_registry=AgentRegistry()
            with tenant_store.connect() as db:
                if tenant_store.pg:tenant_store.execute(db,'SELECT pg_advisory_xact_lock(hashtext(?))',(tenant,))
                else:db.execute('BEGIN IMMEDIATE')
                existing=tenant_store.execute(db,'SELECT id FROM agents LIMIT 1').fetchone()
                if not existing:
                    for identity in initial_population():
                        identity=identity.model_copy(update={'id':uuid5(NAMESPACE_URL,f'gaia:{tenant}:role:{identity.role.value}')})
                        state=AgentState(agent_id=identity.id)
                        tenant_store.execute(db,'INSERT INTO agents VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET identity=excluded.identity,state=excluded.state',(str(identity.id),identity.model_dump_json(),state.model_dump_json()))
            for identity,state in tenant_store.agents():
                tenant_registry.identities[identity.id]=identity;tenant_registry.states[identity.id]=state
            for stale in tenant_store.tasks():
                if stale.status==TaskStatus.RUNNING:stale.status=TaskStatus.QUEUED;tenant_store.save_task(stale)
            registry.install(tenant,tenant_registry)
        _tenant_initialized.add(tenant)

store=Store();registry=TenantRegistry();running:dict[UUID,asyncio.Task]={};cancellations:dict[UUID,threading.Event]={}
lease_reaper:asyncio.Task|None=None
async def lease_reaper_loop():
    while True:
        with _tenant_initialization_lock:tenants=list(_tenant_initialized) or ['development']
        for tenant in tenants:
            with tenant_scope(tenant):await asyncio.to_thread(control.reap_expired)
        await asyncio.sleep(5)
control=ControlPlane();worlds=WorldEngine();evolution=EvolutionService();memory=MemoryService()
prepare_tenant_storage('development')
runtime=Runtime(registry,store,provider(),memory,evolution);workflow=build_workflow(runtime)
class TaskRequest(BaseModel): description:str=Field(min_length=5,max_length=20000)
@app.get("/",response_class=HTMLResponse)
def dashboard():
    return '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GAIA Observatory</title><style>body{font:16px system-ui;max-width:1180px;margin:28px auto;padding:0 16px;background:#101820;color:#e6edf3}textarea,input,button{padding:10px;border-radius:8px}textarea{width:98%;height:80px}input{max-width:260px}button{background:#54d2a0;border:0;cursor:pointer;margin:4px}section{margin:14px 0;padding:16px;border:1px solid #344553;border-radius:12px}.cols{display:grid;grid-template-columns:1fr 2fr;gap:16px}pre{white-space:pre-wrap;background:#1c2833;padding:14px;max-height:48vh;overflow:auto}.auth{display:flex;gap:10px;flex-wrap:wrap;align-items:center}@media(max-width:760px){.cols{display:block}}</style></head><body><h1>🌍 GAIA Observatory</h1><section class="auth"><label>Tenant <input id="tenant"></label><label>API token <input id="token" type="password" autocomplete="off"></label><button id="connect">Connect</button><span id="status">Local development</span></section><div class="cols"><section><h2>Command Center</h2><textarea id="q">Analyze the feasibility of building an AI-powered research platform for drug discovery. Produce an architecture proposal and evaluate its limitations.</textarea><p><button id="run">Run agents</button></p><h2>Agent Observatory</h2><pre id="agents"></pre><h2>Task history</h2><pre id="history"></pre></section><section><h2>Execution Graph and Communication</h2><pre id="out">Submit a task to begin.</pre><h2>Inspector · Final result</h2><pre id="result"></pre></section></div><section><h2>Civilization Observatory</h2><button id="createWorld">Create world</button><button id="advanceWorld">Advance tick</button><pre id="worlds"></pre></section><section><h2>Memory Explorer and Social Network</h2><button id="loadMemory">Load memory and relationships</button><pre id="memory"></pre></section><script>\nconst el=id=>document.getElementById(id);el(\'tenant\').value=sessionStorage.gaiaTenant||\'development\';el(\'token\').value=sessionStorage.gaiaToken||\'\';let activeWorld=sessionStorage.gaiaWorld||null;const out=el(\'out\'),result=el(\'result\');function saveAuth(){sessionStorage.gaiaTenant=el(\'tenant\').value.trim()||\'development\';sessionStorage.gaiaToken=el(\'token\').value.trim()}async function api(url,options={}){saveAuth();const headers={...(options.headers||{}),\'X-GAIA-Tenant\':el(\'tenant\').value.trim()||\'development\'};if(el(\'token\').value.trim())headers.Authorization=\'Bearer \'+el(\'token\').value.trim();if(options.body&&!headers[\'Content-Type\'])headers[\'Content-Type\']=\'application/json\';const r=await fetch(url,{...options,headers});if(!r.ok)throw Error(\'API \'+r.status+\': \'+await r.text());return r.status===204?null:r.json()}async function refresh(){try{const [a,t]=await Promise.all([api(\'/api/v1/agents\'),api(\'/api/v1/tasks\')]);el(\'agents\').textContent=JSON.stringify(a,null,2);el(\'history\').textContent=JSON.stringify(t,null,2);el(\'status\').textContent=\'Connected · \'+(el(\'tenant\').value||\'development\')}catch(e){el(\'status\').textContent=e.message}}async function run(){try{out.textContent=\'Queued…\';result.textContent=\'\';const t=await api(\'/api/v1/tasks\',{method:\'POST\',body:JSON.stringify({description:el(\'q\').value})});out.textContent=\'Task \'+t.id+\'\\n\';let seen=0,current=t;while(current.status===\'queued\'||current.status===\'running\'){const x=await api(\'/api/v1/executions/\'+t.id);for(const ev of x.events.slice(seen)){out.textContent+=ev.event_type+\' \'+JSON.stringify(ev.payload)+\'\\n\';seen++}current=x.task;if(![\'queued\',\'running\'].includes(current.status))break;await new Promise(resolve=>setTimeout(resolve,700))}const final=await api(\'/api/v1/tasks/\'+t.id);result.textContent=final.result||JSON.stringify(final.evaluation,null,2);await refresh()}catch(e){result.textContent=e.message}}async function loadWorld(){el(\'worlds\').textContent=JSON.stringify(await api(\'/api/v1/worlds\'),null,2)}async function createWorld(){try{const agents=await api(\'/api/v1/agents\');const x=await api(\'/api/v1/worlds\',{method:\'POST\',body:JSON.stringify({name:\'GAIA experiment\',population_size:agents.length,agent_ids:agents.map(a=>a.identity.id)})});activeWorld=x.definition.id;sessionStorage.gaiaWorld=activeWorld;await api(\'/api/v1/worlds/\'+activeWorld+\'/lifecycle/running\',{method:\'POST\'});await loadWorld()}catch(e){el(\'status\').textContent=e.message}}async function advanceWorld(){try{if(!activeWorld){await createWorld();return}await api(\'/api/v1/worlds/\'+activeWorld+\'/tick\',{method:\'POST\',body:JSON.stringify({expected_tick:(await api(\'/api/v1/worlds/\'+activeWorld)).state.tick})});await loadWorld()}catch(e){el(\'status\').textContent=e.message}}async function loadMemory(){try{const [m,r]=await Promise.all([api(\'/api/v1/memory\'),api(\'/api/v1/social/relationships\')]);el(\'memory\').textContent=JSON.stringify({memories:m,relationships:r},null,2)}catch(e){el(\'memory\').textContent=e.message}}el(\'connect\').onclick=()=>{refresh();loadWorld()};el(\'run\').onclick=run;el(\'createWorld\').onclick=createWorld;el(\'advanceWorld\').onclick=advanceWorld;el(\'loadMemory\').onclick=loadMemory;refresh();loadWorld()\n</script></body></html>'
@app.get("/api/v1/health")
def health(): return {"status":"ok","agents":len(registry.list()),"storage":"postgresql" if store.pg else "sqlite","provider":type(runtime.llm).__name__}
@app.get("/api/v1/agents")
def agents(): return [{"identity":a,"state":registry.states[a.id]} for a in registry.list()]
@app.get("/api/v1/agents/{agent_id}")
def agent(agent_id:UUID):
    try:return {"identity":registry.get(agent_id),"state":registry.states[agent_id]}
    except KeyError:raise HTTPException(404,"Agent not found")
@app.get("/api/v1/agents/{agent_id}/messages")
def agent_messages(agent_id:UUID):
    if agent_id not in registry.identities: raise HTTPException(404,"Agent not found")
    return [m for t in store.tasks() for m in store.messages(t.id) if m.sender_id==agent_id or m.recipient_id==agent_id]
async def execute(task,cancel):
    try: await asyncio.to_thread(workflow.invoke,{"task":task,"result":None,"error":None,"cancel":cancel})
    finally: running.pop(task.id,None); cancellations.pop(task.id,None)
@app.post("/api/v1/tasks",status_code=202)
async def submit(request:TaskRequest):
    task=Task(description=request.description,subtasks=plan_task(request.description)); store.save_task(task)
    cancel=threading.Event(); cancellations[task.id]=cancel; running[task.id]=asyncio.create_task(execute(task,cancel)); return task
@app.get("/api/v1/tasks")
def tasks(): return store.tasks()
@app.get("/api/v1/tasks/{task_id}")
def get_task(task_id:UUID):
    task=store.task(task_id)
    if not task: raise HTTPException(404,"Task not found")
    return task
@app.post("/api/v1/tasks/{task_id}/cancel")
def cancel(task_id:UUID):
    task=store.task(task_id)
    if not task: raise HTTPException(404,"Task not found")
    if task.status in (TaskStatus.COMPLETED,TaskStatus.FAILED,TaskStatus.CANCELLED): raise HTTPException(409,"Task is already terminal")
    if task_id in cancellations: cancellations[task_id].set()
    else: task.status=TaskStatus.CANCELLED; store.save_task(task)
    return {"id":task.id,"status":"cancellation_requested"}
@app.post("/api/v1/tasks/{task_id}/resume",status_code=202)
async def resume(task_id:UUID):
    task=store.task(task_id)
    if not task: raise HTTPException(404,"Task not found")
    if task.status!=TaskStatus.QUEUED: raise HTTPException(409,"Only queued tasks can resume")
    cancel=threading.Event(); cancellations[task.id]=cancel; running[task.id]=asyncio.create_task(execute(task,cancel)); return task
@app.get("/api/v1/executions/{task_id}")
def execution(task_id:UUID):
    if not store.task(task_id): raise HTTPException(404,"Task not found")
    return {"task":store.task(task_id),"events":store.events(task_id),"messages":store.messages(task_id)}
@app.get("/api/v1/executions/{task_id}/stream")
def execution_stream(task_id:UUID):
    if not store.task(task_id): raise HTTPException(404,"Task not found")
    def stream():
        sent=0
        while True:
            events=store.events(task_id)
            for e in events[sent:]: yield f"id: {e.id}\nevent: {e.event_type}\ndata: {e.model_dump_json()}\n\n"; sent+=1
            current=store.task(task_id)
            if current.status in (TaskStatus.COMPLETED,TaskStatus.FAILED,TaskStatus.CANCELLED,TaskStatus.QUEUED) and sent>=len(events): break
            time.sleep(.35)
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.get("/api/v1/memory")
def memories(agent_id:UUID|None=None,kind:MemoryType|None=None,scope:MemoryScope|None=None):
    return memory.list_memories(agent_id,kind,scope)
@app.post("/api/v1/memory")
def create_memory(record:MemoryRecord):
    if record.scope==MemoryScope.PRIVATE and record.owner_agent_id not in registry.identities: raise HTTPException(400,"Private memory owner must be a registered agent")
    if not record.provenance: raise HTTPException(400,"Persistent memory requires provenance")
    return memory.put(record)
@app.post("/api/v1/memory/search")
def search_memory(payload:dict):
    aid=UUID(payload["agent_id"]); return memory.retrieve(payload["query"],aid,UUID(payload["task_id"]) if payload.get("task_id") else None,payload.get("limit",8))
@app.post("/api/v1/memory/{memory_id}/invalidate")
def invalidate_memory(memory_id:UUID):
    result=memory.invalidate(memory_id)
    if not result: raise HTTPException(404,"Memory not found")
    return result
@app.get("/api/v1/episodes")
def episodes(agent_id:UUID|None=None,limit:int=100):
    if agent_id is None:raise HTTPException(400,"Specify an agent_id to enforce episode access scope")
    return memory.episodes(agent_id,limit)
@app.post("/api/v1/memory/consolidate")
def consolidate(payload:dict={}):
    aid=UUID(payload["agent_id"]) if payload.get("agent_id") else None
    return memory.consolidate(aid)
@app.get("/api/v1/knowledge")
def knowledge(query:str|None=None,agent_id:UUID|None=None):
    if agent_id is not None and agent_id not in registry.identities:raise HTTPException(404,"Agent not found")
    return memory.facts(query,agent_id)
@app.post("/api/v1/knowledge")
def add_knowledge(fact:KnowledgeFact):
    result,conflicts=memory.add_fact(fact)
    return {"fact":result,"conflicts":conflicts}
@app.get("/api/v1/procedures")
def list_procedures(category:str|None=None): return memory.procedures(category)
@app.post("/api/v1/procedures")
def add_procedure(procedure:Procedure):
    if procedure.owner_agent_id not in registry.identities:raise HTTPException(400,"Procedure owner must be a registered agent")
    if procedure.status!="proposed":raise HTTPException(400,"New procedures must start in proposed state")
    return memory.add_procedure(procedure)
@app.post("/api/v1/procedures/{procedure_id}/status")
def procedure_status(procedure_id:UUID,payload:dict,authorization:str|None=Header(default=None)):
    allowed={"proposed","evaluated","approved","active","deprecated"}; target=payload.get("status")
    if target not in allowed: raise HTTPException(400,"Unknown procedure status")
    if target in {"approved","active","deprecated"}:require_governance(authorization)
    matches=[p for p in memory.procedures() if p.id==procedure_id]
    if not matches: raise HTTPException(404,"Procedure not found")
    item=matches[0]; transitions={"proposed":{"evaluated"},"evaluated":{"approved","proposed"},"approved":{"active","deprecated"},"active":{"deprecated"},"deprecated":set()}
    if target not in transitions[item.status]: raise HTTPException(409,"Invalid procedure lifecycle transition")
    item.status=target; item.version+=1; return memory.add_procedure(item)
@app.get("/api/v1/social/relationships")
def relationships(): return memory.relationships()
@app.get("/api/v1/social/interactions")
def social_history(): return memory.social_log()
@app.post("/api/v1/social/interactions/{kind}")
def social_protocol(kind:str,payload:dict):
    if kind not in {"debate","negotiation","coalition","knowledge_share","conflict_resolution"}: raise HTTPException(400,"Unsupported protocol")
    participants=payload.get('participants',payload.get('members',[]))
    if kind in {'debate','negotiation','coalition'}:
        try:ids={UUID(str(x)) for x in participants}
        except ValueError:raise HTTPException(400,"Interaction contains an invalid agent id")
        if not ids.issubset(registry.identities):raise HTTPException(403,"Interaction participants must be registered GAIA agents")
        payload['participants']=[str(x) for x in ids]
    if kind=='negotiation':
        for agent_id,permission in payload.get('required_permissions',{}).items():
            try:aid=UUID(str(agent_id))
            except ValueError:raise HTTPException(400,"Invalid permission principal")
            if aid not in registry.identities or permission not in registry.identities[aid].permissions:raise HTTPException(403,"Negotiated action exceeds registered agent permissions")
    if kind=='debate':
        for argument in payload.get('arguments',[]):
            try:aid=UUID(str(argument.get('agent_id')))
            except ValueError:raise HTTPException(400,"Debate argument has invalid author")
            if aid not in registry.identities:raise HTTPException(403,"Debate author is not a registered agent")
    try:return memory.protocol(kind,payload)
    except ValueError as exc: raise HTTPException(400,str(exc))
@app.post("/api/v1/social/vote")
def vote(payload:dict):
    options=payload.get("options",[]); votes=payload.get("votes",[])
    if not options: raise HTTPException(400,"Voting requires options")
    seen=set()
    for ballot in votes:
        if ballot.get('agent_id') is None:continue
        try:aid=UUID(str(ballot['agent_id']))
        except ValueError:raise HTTPException(400,"Invalid voter id")
        if aid not in registry.identities:raise HTTPException(403,"Voter is not a registered agent")
        if aid in seen:raise HTTPException(409,"Each agent may cast only one ballot")
        seen.add(aid)
    result=memory.vote(options,votes); memory.record_social("vote",{"options":options,"votes":votes,"result":result}); return result
@app.get("/api/v1/social/coalitions")
def coalitions(): return [x for x in memory.social_log() if x["kind"]=="coalition"]


@app.get("/api/v1/worlds")
def list_worlds(): return [{"definition":d,"state":s,"metrics":worlds.metrics(d.id)} for d,s in worlds.list()]
@app.post("/api/v1/worlds",status_code=201)
def create_world(definition:WorldDefinition):
    try:return {"definition":definition,"state":worlds.create(definition)[1]}
    except ValueError as e:raise HTTPException(400,str(e))
@app.get("/api/v1/worlds/{world_id}")
def get_world(world_id:UUID):
    result=worlds.get(world_id)
    if not result:raise HTTPException(404,"World not found")
    return {"definition":result[0],"state":result[1],"metrics":worlds.metrics(world_id)}
@app.post("/api/v1/worlds/{world_id}/lifecycle/{status}")
def world_lifecycle(world_id:UUID,status:str):
    try:return worlds.lifecycle(world_id,status)
    except ValueError as e:raise HTTPException(400,str(e))
@app.post("/api/v1/worlds/{world_id}/actions")
def world_action(world_id:UUID,action:WorldAction):
    if action.world_id!=world_id:raise HTTPException(400,"World id mismatch")
    try:return worlds.propose(action)
    except ValueError as e:raise HTTPException(400,str(e))
@app.post("/api/v1/worlds/{world_id}/tick")
def world_tick(world_id:UUID,payload:dict={},idempotency_key:str|None=Header(default=None,alias="Idempotency-Key")):
    try:
        actions=[WorldAction.model_validate(x) for x in payload.get("actions",[])]
        return worlds.tick(world_id,actions,expected_tick=payload.get("expected_tick"),idempotency_key=idempotency_key or payload.get("idempotency_key"))
    except (ValueError,KeyError) as e:raise HTTPException(409,str(e))
@app.get("/api/v1/worlds/{world_id}/events")
def world_events(world_id:UUID,after_tick:int=0):
    if not worlds.get(world_id):raise HTTPException(404,"World not found")
    return worlds.events(world_id,after_tick)
@app.get("/api/v1/worlds/{world_id}/snapshots/{tick}")
def world_snapshot(world_id:UUID,tick:int):
    try:return worlds.restore(world_id,tick)
    except ValueError as e:raise HTTPException(404,str(e))
@app.get("/api/v1/worlds/{world_id}/social")
def world_social(world_id:UUID):
    if not worlds.get(world_id):raise HTTPException(404,"World not found")
    return worlds.social_structures(world_id)
@app.post("/api/v1/worlds/{world_id}/communities")
def world_community(world_id:UUID,item:CommunityDefinition):
    if item.world_id!=world_id:raise HTTPException(400,"World id mismatch")
    try:return worlds.create_community(item)
    except ValueError as e:raise HTTPException(400,str(e))
@app.post("/api/v1/worlds/{world_id}/organizations")
def world_organization(world_id:UUID,item:OrganizationDefinition):
    if item.world_id!=world_id:raise HTTPException(400,"World id mismatch")
    try:return worlds.create_organization(item)
    except ValueError as e:raise HTTPException(400,str(e))
@app.post("/api/v1/worlds/{world_id}/institutions")
def world_institution(world_id:UUID,item:InstitutionDefinition):
    if item.world_id!=world_id:raise HTTPException(400,"World id mismatch")
    return worlds.adopt_institution(item)


@app.get("/api/v1/evolution/candidates")
def evolution_candidates():return evolution.candidates()
@app.post("/api/v1/evolution/candidates")
def evolution_candidate(candidate:Candidate):
    if candidate.genome.protected_fields!=Genome(parameters={}).protected_fields:raise HTTPException(400,"Protected evolutionary fields cannot be changed")
    for value in candidate.genome.parameters.values():
        if not 0<=value<=1:raise HTTPException(400,"Genome parameters must be normalized to [0,1]")
    return evolution.save_candidate(candidate)
@app.post("/api/v1/evolution/experiments")
def evolution_experiment(experiment:Experiment):return evolution.experiment(experiment)
@app.post("/api/v1/evolution/experiments/{experiment_id}/run")
def run_evolution(experiment_id:UUID,generations:int=3,population:int=8):
    from fastapi import HTTPException
    # Experiment record is immutable after run creation.
    import sqlite3,os
    with evolution.db() as db:r=db.execute('SELECT body FROM evolution_experiments WHERE id=?',(str(experiment_id),)).fetchone()
    if not r:raise HTTPException(404,"Experiment not found")
    exp=Experiment.model_validate_json(r[0])
    try:return evolution.evolve(exp,generations,population)
    except ValueError as e:raise HTTPException(400,str(e))
@app.get("/api/v1/evolution/fitness/{candidate_id}")
def candidate_fitness(candidate_id:UUID):return evolution.fitness(candidate_id)
@app.get("/api/v1/evolution/active")
def active_candidates():return evolution.active()
@app.post("/api/v1/evolution/promote/{candidate_id}")
def promote_candidate(candidate_id:UUID,payload:dict,authorization:str|None=Header(default=None)):
    require_governance(authorization)
    try:return evolution.propose_promotion(candidate_id,payload.get("scope","default"),"authorized-operator",payload.get("min_gain",.02))
    except ValueError as e:raise HTTPException(409,str(e))
@app.post("/api/v1/evolution/rollback")
def rollback_candidate(payload:dict,authorization:str|None=Header(default=None)):
    require_governance(authorization)
    try:return evolution.rollback(payload.get("scope","default"),payload["reason"])
    except (ValueError,KeyError) as e:raise HTTPException(409,str(e))
@app.post("/api/v1/evolution/hypotheses")
def add_hypothesis(hypothesis:Hypothesis):return evolution.hypothesis(hypothesis)
@app.get("/api/v1/evolution/hypotheses")
def hypotheses():return evolution.all_hypotheses()
@app.post("/api/v1/learning/bandit")
def bandit_update(payload:dict):return evolution.learn_bandit(UUID(payload["agent_id"]),payload["contexts"],payload["arms"],payload["rewards"])
@app.get("/api/v1/evolution/lineage/{candidate_id}")
def lineage(candidate_id:UUID):
    candidate=evolution.candidate(candidate_id)
    if not candidate:raise HTTPException(404,"Candidate not found")
    return {"candidate":candidate,"parents":[evolution.candidate(x) for x in candidate.parents],"children":[c for c in evolution.candidates() if candidate_id in c.parents],"fitness":evolution.fitness(candidate_id)}


@app.get("/api/v1/distributed/overview")
def distributed_overview(tenant:str=Depends(tenant_context)):return control.overview(tenant)
@app.get("/api/v1/distributed/observatory")
def distributed_observatory_data(tenant:str=Depends(tenant_context),limit:int=Query(default=50,ge=1,le=200)):
    with control.db() as db:
        rows=db.execute('SELECT id,owner,state,priority,attempt,body,created FROM workloads WHERE tenant=? ORDER BY created DESC LIMIT ?',(tenant,limit)).fetchall()
        state_rows=db.execute('SELECT state,COUNT(*) FROM workloads WHERE tenant=? GROUP BY state',(tenant,)).fetchall()
    workloads=[]
    for ident,owner,state,priority,attempt,body,created in rows:
        item=WorkloadDefinition.model_validate_json(body)
        workloads.append({"id":ident,"owner":owner,"state":state,"priority":priority,"attempt":attempt,"kind":item.kind,"requirements":item.requirements,"resources":item.resources,"created":created,"payload_summary":item.payload.get("operation",item.kind)})
    fleet=control.workers(tenant);workers=[{"identity":w,"healthy":healthy,"heartbeat_age_seconds":max(0,(datetime.now(timezone.utc)-w.last_heartbeat).total_seconds())} for w,healthy in fleet]
    return {"overview":{"tenant":tenant,"workers":len(fleet),"healthy_workers":sum(ok for _,ok in fleet),"workloads":dict(state_rows)},"workers":workers,"workloads":workloads,"events":control.events(tenant,limit=100)}
@app.get("/api/v1/distributed/workers")
def distributed_workers(tenant:str=Depends(tenant_context)):return [{"identity":w,"healthy":healthy} for w,healthy in control.workers(tenant)]
@app.post("/api/v1/distributed/workers")
def register_worker(worker:WorkerIdentity,tenant:str=Depends(tenant_context)):
    worker.tenant_id=tenant
    try:return control.register(worker)
    except ValueError as e:raise HTTPException(409,str(e))
@app.post("/api/v1/distributed/workers/{worker_id}/heartbeat")
def worker_heartbeat(worker_id:UUID,tenant:str=Depends(tenant_context)):
    if not any(w.id==worker_id for w,_ in control.workers(tenant)):raise HTTPException(404,"Worker not found")
    try:return control.heartbeat(worker_id)
    except ValueError as e:raise HTTPException(404,str(e))
@app.post("/api/v1/distributed/workloads",status_code=202)
def submit_workload(workload:WorkloadDefinition,tenant:str=Depends(tenant_context)):
    workload.tenant_id=tenant
    try:return control.submit(workload)
    except ValueError as e:raise HTTPException(429,str(e))
@app.put("/api/v1/distributed/quota")
def set_distributed_quota(payload:dict,tenant:str=Depends(tenant_context),authorization:str|None=Header(default=None)):
    require_governance(authorization)
    try:return control.set_quota(tenant,payload.get("limits",{}))
    except ValueError as e:raise HTTPException(400,str(e))
@app.post("/api/v1/distributed/workers/{worker_id}/claim")
def claim_workload(worker_id:UUID,tenant:str=Depends(tenant_context)):
    if not any(w.id==worker_id for w,_ in control.workers(tenant)):raise HTTPException(404,"Worker not found")
    try:return control.claim(worker_id)
    except ValueError as e:raise HTTPException(409,str(e))
@app.post("/api/v1/distributed/workloads/{workload_id}/complete")
def complete_workload(workload_id:UUID,payload:dict,tenant:str=Depends(tenant_context)):
    job=control.workload(workload_id,tenant)
    if not job:raise HTTPException(404,"Workload not found")
    try:return control.complete(workload_id,UUID(payload['lease_token']),payload.get('result'))
    except (ValueError,KeyError) as e:raise HTTPException(409,str(e))
@app.post("/api/v1/distributed/workloads/{workload_id}/fail")
def fail_workload(workload_id:UUID,payload:dict,tenant:str=Depends(tenant_context)):
    job=control.workload(workload_id,tenant)
    if not job:raise HTTPException(404,"Workload not found")
    try:return control.fail(workload_id,UUID(payload['lease_token']),payload.get('reason','worker failure'))
    except (ValueError,KeyError) as e:raise HTTPException(409,str(e))
@app.get("/api/v1/distributed/events")
def distributed_events(after:int=0,tenant:str=Depends(tenant_context)):return control.events(tenant,after)
@app.post("/api/v1/distributed/reap-expired")
def reap_expired(tenant:str=Depends(tenant_context),authorization:str|None=Header(default=None)):
    require_governance(authorization)
    return {"reaped":control.reap_expired()}

@app.get("/evolution",response_class=HTMLResponse)
def evolution_observatory():
    return '''<!doctype html><html><meta charset="utf-8"><title>GAIA Evolution Observatory</title><style>body{font:16px system-ui;background:#101820;color:#eef;margin:32px auto;max-width:1050px}button{padding:10px;background:#54d2a0;border:0;border-radius:8px}pre{background:#1c2833;padding:14px;white-space:pre-wrap}</style><h1>Evolution Observatory</h1><p>Bounded synthetic fixture experiments. Promotion is gated by held-out results. Connect with your tenant token at the main Observatory first.</p><button onclick="run()">Run baseline generation experiment</button><button onclick="refresh()">Refresh lineage and policies</button><pre id="state"></pre><script>const auth=()=>({'Authorization':'Bearer '+(sessionStorage.gaiaToken||''),'X-GAIA-Tenant':sessionStorage.gaiaTenant||'development'});async function refresh(){let [c,a]=await Promise.all([fetch('/api/v1/evolution/candidates',{headers:auth()}),fetch('/api/v1/evolution/active',{headers:auth()})]);document.querySelector('#state').textContent=JSON.stringify({candidates:await c.json(),active:await a.json()},null,2)}async function run(){let e=await(await fetch('/api/v1/evolution/experiments',{method:'POST',headers:{...auth(),'Content-Type':'application/json'},body:JSON.stringify({seed:12,budget:16,scenarios:['scarcity','abundance'],held_out_seed:991})})).json();let r=await fetch('/api/v1/evolution/experiments/'+e.id+'/run?generations=3&population=8',{method:'POST',headers:auth()});document.querySelector('#state').textContent=JSON.stringify(await r.json(),null,2);refresh()}refresh()</script>'''
@app.get("/control",response_class=HTMLResponse)
def distributed_observatory():
    return '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GAIA Global Observatory</title><style>
:root{color-scheme:dark;--bg:#0d151d;--panel:#15232e;--line:#2a3c49;--muted:#a8bac5;--green:#63dfad;--red:#ff8d8d;--yellow:#f3cf73}*{box-sizing:border-box}body{font:15px system-ui,sans-serif;background:var(--bg);color:#eaf2f6;max-width:1280px;margin:30px auto;padding:0 20px}header,.toolbar,.cards,.layout{display:flex;gap:14px;align-items:center}header{justify-content:space-between}.toolbar{flex-wrap:wrap;background:var(--panel);padding:14px;border:1px solid var(--line);border-radius:12px}.toolbar label{color:var(--muted)}input,select,button{background:#0d1922;color:#eaf2f6;border:1px solid var(--line);padding:9px;border-radius:7px}button{cursor:pointer;background:#144c3c;border-color:#24735a}button:hover{background:#1c634d}.cards{display:grid;grid-template-columns:repeat(5,1fr);margin:16px 0}.card,section{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}.card small,.muted{color:var(--muted)}.card strong{display:block;font-size:24px;margin-top:6px}.layout{align-items:stretch}.layout section{flex:1;min-width:0}.scroll{overflow:auto;max-height:420px}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:9px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);position:sticky;top:0;background:var(--panel)}.healthy{color:var(--green)}.stale{color:var(--red)}.queued{color:var(--yellow)}.status{padding:12px;color:var(--muted)}@media(max-width:850px){.cards{grid-template-columns:repeat(2,1fr)}.layout{display:block}.layout section{margin-bottom:12px}}
</style></head><body><header><div><h1>GAIA Global Observatory</h1><div class="muted">Control plane · Workers · Workload queue · Event stream</div></div><a href="/metrics">Prometheus metrics</a></header><div class="toolbar"><label>Tenant <input id="tenant" value="development" autocomplete="off"></label><label>API token <input id="token" type="password" placeholder="Optional for local dev" autocomplete="off"></label><button id="save">Connect and refresh</button><label>Workload state <select id="filter"><option value="all">All</option><option>queued</option><option>leased</option><option>completed</option><option>failed</option></select></label><span id="updated" class="muted">Not connected</span></div><div id="status" class="status">Enter the tenant and refresh to load control-plane state.</div><div class="cards"><div class="card"><small>Workers healthy</small><strong id="healthy">—</strong></div><div class="card"><small>Workloads queued</small><strong id="queuedCount">—</strong></div><div class="card"><small>Workloads leased</small><strong id="leasedCount">—</strong></div><div class="card"><small>Workloads failed</small><strong id="failedCount">—</strong></div><div class="card"><small>Workloads completed</small><strong id="completedCount">—</strong></div></div><div class="layout"><section><h2>Worker fleet</h2><div class="scroll"><table><thead><tr><th>Worker</th><th>Node</th><th>Capabilities</th><th>Capacity</th><th>Heartbeat</th><th>Status</th></tr></thead><tbody id="workers"></tbody></table></div></section><section><h2>Distributed workload queue</h2><div class="scroll"><table><thead><tr><th>Workload</th><th>Kind / operation</th><th>State</th><th>Priority</th><th>Attempt</th><th>Resources</th><th>Created</th></tr></thead><tbody id="workloads"></tbody></table></div></section></div><section><h2>Recent distributed events</h2><div class="scroll"><table><thead><tr><th>Time</th><th>Type</th><th>Workload</th><th>Details</th></tr></thead><tbody id="events"></tbody></table></div></section><script>
const el=id=>document.getElementById(id),tenant=el('tenant'),token=el('token');tenant.value=localStorage.gaiaTenant||'development';token.value=sessionStorage.gaiaToken||'';let snapshot=null;function cell(row,value,cls){let td=document.createElement('td');td.textContent=value??'—';if(cls)td.className=cls;row.appendChild(td)}function row(parent,values){let tr=document.createElement('tr');for(const v of values)cell(tr,v[0],v[1]);parent.appendChild(tr)}function headers(){let h={'X-GAIA-Tenant':tenant.value.trim()||'development'};if(token.value.trim())h.Authorization='Bearer '+token.value.trim();return h}async function refresh(){el('status').textContent='Refreshing…';try{localStorage.gaiaTenant=tenant.value.trim()||'development';sessionStorage.gaiaToken=token.value.trim();let r=await fetch('/api/v1/distributed/observatory',{headers:headers(),cache:'no-store'});if(!r.ok)throw Error('Control-plane request failed ('+r.status+'): '+(await r.text()));snapshot=await r.json();let o=snapshot.overview,w=snapshot.workloads.reduce((a,x)=>(a[x.state]=(a[x.state]||0)+1,a),{});el('healthy').textContent=o.healthy_workers+' / '+o.workers;for(const s of ['queued','leased','failed','completed'])el(s+'Count').textContent=w[s]||0;el('workers').replaceChildren();for(const x of snapshot.workers){let i=x.identity;row(el('workers'),[[i.name+' · '+i.id.slice(0,8)],[i.node],[i.capabilities.join(', ')],[JSON.stringify(i.capacity)],[Math.round(x.heartbeat_age_seconds)+'s ago'],[x.healthy?'Healthy':'Stale',x.healthy?'healthy':'stale']])}renderWorkloads();el('events').replaceChildren();for(const e of snapshot.events.slice().reverse())row(el('events'),[[new Date(e.created_at).toLocaleString()],[e.kind],[e.workload_id||'—'],[JSON.stringify(e.payload)]]);el('updated').textContent='Updated '+new Date().toLocaleTimeString();el('status').textContent='Connected · '+o.tenant+' · '+(snapshot.workloads.length)+' recent workloads'}catch(e){el('status').textContent=e.message+' · Check tenant/API token; refresh after service recovery.';el('status').className='status stale'}}function renderWorkloads(){el('workloads').replaceChildren();let f=el('filter').value;for(const x of snapshot.workloads){if(f!=='all'&&x.state!==f)continue;row(el('workloads'),[[x.id.slice(0,8)+' · '+x.owner],[x.kind+' / '+x.payload_summary],[x.state,x.state==='queued'?'queued':''],[x.priority],[x.attempt],[JSON.stringify(x.resources)],[new Date(x.created).toLocaleString()]])}}el('save').onclick=refresh;el('filter').onchange=renderWorkloads;refresh();setInterval(refresh,5000)
</script></body></html>'''
@app.get("/metrics",response_class=PlainTextResponse)
def prometheus_metrics(authorization:str|None=Header(default=None),x_gaia_tenant:str|None=Header(default=None)):
    secret=os.getenv("GAIA_METRICS_TOKEN")
    if os.getenv("GAIA_API_KEYS","").strip() and not secret:raise HTTPException(503,"Set GAIA_METRICS_TOKEN when tenant authentication is enabled")
    if secret:
        token=(authorization or "")
        if token.lower().startswith("bearer "):token=token[7:]
        if not hmac.compare_digest(token,secret):raise HTTPException(401,"Metrics bearer token required")
    tenant=x_gaia_tenant or 'development'
    if tenant_isolation_enabled():
        configured={item.split(':',1)[1] for item in os.getenv('GAIA_API_KEYS','').split(',') if ':' in item}
        if tenant not in configured:raise HTTPException(404,"Tenant metrics not found")
    with tenant_scope(tenant):
        if tenant_isolation_enabled():prepare_tenant_storage(tenant)
        return Metrics().render()


@app.get("/api/v1/evolution/quality-diversity/{experiment_id}")
def evolution_archive(experiment_id:UUID):
    candidates=evolution.candidates()
    return evolution.quality_diversity(experiment_id,candidates)
@app.post("/api/v1/evolution/transfer")
def transfer_strategy(payload:dict):
    try:return evolution.transfer_candidate(UUID(payload["source_candidate_id"]),payload.get("name","transferred-strategy"))
    except (ValueError,KeyError) as e:raise HTTPException(400,str(e))
@app.post("/api/v1/evolution/adapt")
def few_shot_adaptation(payload:dict):
    try:return evolution.adapt_few_shot(UUID(payload["base_candidate_id"]),payload["observations"])
    except (ValueError,KeyError) as e:raise HTTPException(400,str(e))
@app.post("/api/v1/evolution/continual-retention")
def continual_retention(payload:dict):
    try:return evolution.continual_retention(UUID(payload["before_candidate_id"]),UUID(payload["after_candidate_id"]),UUID(payload["experiment_id"]),payload.get("tolerance",.05))
    except (ValueError,KeyError) as e:raise HTTPException(400,str(e))
@app.get("/api/v1/evolution/observatory")
def evolution_summary():
    candidates=evolution.candidates()
    return {"candidate_count":len(candidates),"status_counts":{s:sum(c.status==s for c in candidates) for s in {c.status for c in candidates}},"active":evolution.active(),"hypotheses":evolution.all_hypotheses()}


