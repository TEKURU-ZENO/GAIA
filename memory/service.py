from .contracts import *
import sqlite3, os, json
from threading import RLock
from pathlib import Path
from datetime import datetime,timezone
from uuid import UUID
from .retriever import HybridMemoryRetriever
from .retention import RetentionPolicy
from security.tenant_storage import configure_postgres_connection,sqlite_tenant_path,current_tenant

_SCHEMA=(
 'CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY,owner TEXT,scope TEXT,type TEXT,body TEXT)',
 'CREATE INDEX IF NOT EXISTS mem_owner_scope ON memories(owner,scope)',
 'CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY,task_id TEXT UNIQUE,body TEXT)',
 'CREATE TABLE IF NOT EXISTS facts(id TEXT PRIMARY KEY,subject TEXT,predicate TEXT,object TEXT,body TEXT)',
 'CREATE TABLE IF NOT EXISTS procedures(id TEXT PRIMARY KEY,owner TEXT,category TEXT,body TEXT)',
 'CREATE TABLE IF NOT EXISTS procedure_versions(id TEXT,version INTEGER,body TEXT,PRIMARY KEY(id,version))',
 'CREATE TABLE IF NOT EXISTS memory_versions(id TEXT,version INTEGER,body TEXT,PRIMARY KEY(id,version))',
 'CREATE TABLE IF NOT EXISTS social_events(id TEXT PRIMARY KEY,kind TEXT,body TEXT)',
 'CREATE TABLE IF NOT EXISTS relationships(source TEXT,target TEXT,interactions INTEGER DEFAULT 0,successes INTEGER DEFAULT 0,PRIMARY KEY(source,target))',
 'CREATE TABLE IF NOT EXISTS trust_evidence(id TEXT PRIMARY KEY,agent TEXT,category TEXT,success INTEGER,body TEXT)',
 'CREATE TABLE IF NOT EXISTS strategies(id TEXT PRIMARY KEY,kind TEXT,body TEXT)',
 'CREATE TABLE IF NOT EXISTS coalitions(id TEXT PRIMARY KEY,members TEXT,status TEXT)',
 'CREATE TABLE IF NOT EXISTS social_sessions(id TEXT PRIMARY KEY,kind TEXT,body TEXT)')
_SCHEMA_READY=set();_SCHEMA_LOCK=RLock()

class _Database:
 def __init__(self,path,url=None,explicit=False):self.path=path;self.url=url;self.explicit=explicit;self.conn=None;self.pg=False
 def __enter__(self):
  if self.url:
   import psycopg
   self.conn=configure_postgres_connection(psycopg.connect(self.url));self.pg=True
  else:
   path=sqlite_tenant_path(self.path,explicit=self.explicit);path.parent.mkdir(parents=True,exist_ok=True);self.conn=sqlite3.connect(path)
  key=('postgres',self.url,current_tenant()) if self.url else ('sqlite',str(path))
  with _SCHEMA_LOCK:
   if key not in _SCHEMA_READY:
    for statement in _SCHEMA:self.conn.execute(statement)
    _SCHEMA_READY.add(key)
  return self
 def __exit__(self,typ,value,tb):
  try:
   if typ is None:self.conn.commit()
   else:self.conn.rollback()
  finally:self.conn.close()
 def execute(self,sql,args=()):return self.conn.execute(sql.replace('?','%s') if self.pg else sql,args)
 def executescript(self,script):
  for stmt in script.split(';'):
   if stmt.strip():self.execute(stmt)

class MemoryService:
 def __init__(self,path=None,retriever=None,retention_policy=None):
  self.explicit_path=path is not None;self.url=None if self.explicit_path else os.getenv('GAIA_DATABASE_URL');self.path=Path(path or os.getenv("GAIA_DB_PATH",".gaia/gaia.db"));
  self.retriever=retriever or HybridMemoryRetriever();self.retention_policy=retention_policy or RetentionPolicy()
  if not self.url:self.path.parent.mkdir(parents=True,exist_ok=True)
  with self.db():pass
 def db(self):return _Database(self.path,self.url,self.explicit_path)
 def put(self,m:MemoryRecord):
  if not m.provenance:raise ValueError('Persistent memories require provenance')
  if m.expires_at is None:
   expiry=self.retention_policy.expiry_for(m)
   if expiry:m=m.model_copy(update={'expires_at':expiry})
  with self.db() as d:
   old=d.execute('SELECT body FROM memories WHERE id=?',(str(m.id),)).fetchone()
   if old:
    previous=MemoryRecord.model_validate_json(old[0])
    if m.model_dump_json()==previous.model_dump_json():return previous
    if m.version!=previous.version+1:raise ValueError('Memory updates must increment the version exactly once')
    d.execute('INSERT INTO memory_versions VALUES(?,?,?) ON CONFLICT(id,version) DO NOTHING',(str(m.id),previous.version,old[0]))
   d.execute('INSERT INTO memories VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET owner=excluded.owner,scope=excluded.scope,type=excluded.type,body=excluded.body',(str(m.id),str(m.owner_agent_id or ''),m.scope.value,m.type.value,m.model_dump_json()))
  return m
 def can_read(self,m,agent_id,task_id=None):
  return m.retention==Retention.ACTIVE and not(m.expires_at and m.expires_at<=datetime.now(timezone.utc)) and (m.scope in (MemoryScope.TEAM,MemoryScope.ECOSYSTEM) or (m.scope==MemoryScope.PRIVATE and str(m.owner_agent_id)==str(agent_id)) or (m.scope==MemoryScope.TASK and str(m.task_id)==str(task_id)))
 def retrieve(self,query,agent_id,task_id=None,limit=8):
  return [hit.memory for hit in self.retrieve_ranked(query,agent_id,task_id,limit)]
 def retrieve_ranked(self,query,agent_id,task_id=None,limit=8):
  with self.db() as d:rows=d.execute('SELECT body FROM memories').fetchall()
  # Authorize before ranking so private records cannot affect shared scores or leak via rank changes.
  eligible=[MemoryRecord.model_validate_json(raw) for (raw,) in rows]
  eligible=[m for m in eligible if self.can_read(m,agent_id,task_id)]
  hits=self.retriever.rank(query,eligible,limit)
  now=datetime.now(timezone.utc)
  for hit in hits:
   touched=hit.memory.model_copy(update={'last_accessed_at':now});hit.memory=touched
   with self.db() as d:d.execute('UPDATE memories SET body=? WHERE id=?',(touched.model_dump_json(),str(touched.id)))
  return hits
 def list_memories(self,agent_id=None,kind=None,scope=None,limit=100):
  with self.db() as d:rows=d.execute('SELECT body FROM memories').fetchall()
  vals=[MemoryRecord.model_validate_json(x[0]) for x in rows]
  vals=[m for m in vals if ((m.scope in (MemoryScope.TEAM,MemoryScope.ECOSYSTEM)) if agent_id is None else (str(m.owner_agent_id)==str(agent_id) or m.scope in (MemoryScope.TEAM,MemoryScope.ECOSYSTEM))) and (kind is None or m.type==kind) and (scope is None or m.scope==scope)]
  return vals[-limit:]
 def episode(self,e:Episode):
  with self.db() as d:d.execute('INSERT INTO episodes VALUES(?,?,?) ON CONFLICT(task_id) DO NOTHING',(str(e.id),str(e.task_id),e.model_dump_json()))
  return e
 def episodes(self,agent_id=None,limit=100):
  with self.db() as d:rows=d.execute('SELECT body FROM episodes').fetchall()
  vals=[Episode.model_validate_json(x[0]) for x in rows]
  return [e for e in vals if agent_id is None or agent_id in e.participant_ids][:limit]
 def add_fact(self,f:KnowledgeFact):
  with self.db() as d:
   existing=d.execute('SELECT body FROM facts WHERE id=?',(str(f.id),)).fetchone()
   if existing:
    previous=KnowledgeFact.model_validate_json(existing[0])
    if previous.model_dump_json()==f.model_dump_json():return previous,[]
    raise ValueError('Knowledge facts are immutable; submit a new fact version with a new id')
   source=d.execute('SELECT body FROM memories WHERE id=?',(str(f.source_memory_id),)).fetchone()
   if not source:raise ValueError('Fact source memory does not exist')
   source_memory=MemoryRecord.model_validate_json(source[0])
   if f.scope==MemoryScope.PRIVATE and (source_memory.scope!=MemoryScope.PRIVATE or source_memory.owner_agent_id!=f.owner_agent_id):raise ValueError('Private facts must remain with their source owner')
   if f.scope in (MemoryScope.TEAM,MemoryScope.ECOSYSTEM) and source_memory.scope in (MemoryScope.PRIVATE,MemoryScope.TASK):raise ValueError('Private or task memory cannot be promoted to shared knowledge without review')
   if f.verification==Verification.VERIFIED and source_memory.verification!=Verification.VERIFIED:raise ValueError('An unverified source cannot produce a verified fact')
   conflicts=[KnowledgeFact.model_validate_json(x[0]) for x in d.execute('SELECT body FROM facts WHERE subject=? AND predicate=? AND object<>?',(f.subject,f.predicate,f.object)).fetchall()]
   if conflicts: f.verification=Verification.DISPUTED
   d.execute('INSERT INTO facts VALUES(?,?,?,?,?)',(str(f.id),f.subject,f.predicate,f.object,f.model_dump_json()))
  return f,conflicts
 def facts(self,q=None,agent_id=None):
  with self.db() as d:rows=d.execute('SELECT body FROM facts').fetchall()
  fs=[KnowledgeFact.model_validate_json(x[0]) for x in rows]
  fs=[f for f in fs if f.scope in (MemoryScope.TEAM,MemoryScope.ECOSYSTEM) or (f.scope==MemoryScope.PRIVATE and agent_id is not None and f.owner_agent_id==agent_id)]
  fs=[f for f in fs if f.valid_until is None or f.valid_until>=datetime.now(timezone.utc)]
  if q: fs=[f for f in fs if q.lower() in (f.subject+f.predicate+f.object).lower()]
  return fs
 def add_procedure(self,p:Procedure):
  with self.db() as d:
   old=d.execute('SELECT body FROM procedures WHERE id=?',(str(p.id),)).fetchone()
   if old:
    prior=Procedure.model_validate_json(old[0])
    if p.model_dump_json()==prior.model_dump_json():return prior
    if p.version!=prior.version+1:raise ValueError('Procedure updates must increment the version exactly once')
   d.execute('INSERT INTO procedures VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET owner=excluded.owner,category=excluded.category,body=excluded.body',(str(p.id),str(p.owner_agent_id),p.task_category,p.model_dump_json()))
   d.execute('INSERT INTO procedure_versions VALUES(?,?,?) ON CONFLICT(id,version) DO NOTHING',(str(p.id),p.version,p.model_dump_json()))
  return p
 def procedures(self,category=None):
  with self.db() as d:rows=d.execute('SELECT body FROM procedures').fetchall()
  ps=[Procedure.model_validate_json(x[0]) for x in rows]
  return [p for p in ps if category is None or category.lower() in p.task_category.lower()]
 def consolidate(self,agent_id=None):
  now=datetime.now(timezone.utc);retention_changes=self.enforce_retention(now);episodes=self.episodes(agent_id,100) if agent_id is not None else [];made=[]
  for e in episodes:
   text=f"Task {e.objective}; outcome {e.outcome}"
   existing=self.list_memories(agent_id=agent_id)
   if not any(m.source_execution_id==e.task_id for m in existing):
    made.append(self.put(MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=agent_id,scope=MemoryScope.PRIVATE if agent_id else MemoryScope.TEAM,content=text,source_execution_id=e.task_id,provenance={"episode_id":str(e.id)},confidence=.8,verification=Verification.UNVERIFIED)))
  self.record_social('memory.consolidation',{'agent_id':str(agent_id) if agent_id else None,'created_memory_ids':[str(m.id) for m in made],'episode_count':len(episodes),'retention_transitions':retention_changes,'shared_episode_promotion_skipped':agent_id is None})
  return made
 def enforce_retention(self,now=None,limit=1000):
  now=now or datetime.now(timezone.utc)
  with self.db() as d:rows=d.execute('SELECT body FROM memories').fetchall()
  changed=[]
  for raw, in rows:
   m=MemoryRecord.model_validate_json(raw);target=self.retention_policy.transition(m,now)
   if target and len(changed)<limit:
    updated=m.model_copy(update={'retention':target,'version':m.version+1})
    self.put(updated);changed.append({'memory_id':str(m.id),'from':m.retention.value,'to':target.value,'version':updated.version})
  return changed
 def invalidate(self,mid):
  with self.db() as d:r=d.execute('SELECT body FROM memories WHERE id=?',(str(mid),)).fetchone()
  if not r:return None
  m=MemoryRecord.model_validate_json(r[0]);m.retention=Retention.INVALIDATED;m.version+=1;return self.put(m)
 def record_social(self,kind,payload):
  with self.db() as d:d.execute('INSERT INTO social_events VALUES(?,?,?)',(str(uuid4()),kind,json.dumps(payload,default=str)))
 def interact(self,a,b,success,kind='collaboration',payload=None):
  data={"source":str(a),"target":str(b),"success":success,**(payload or {})}
  with self.db() as d:
   d.execute('INSERT INTO relationships(source,target,interactions,successes) VALUES(?,?,1,?) ON CONFLICT(source,target) DO UPDATE SET interactions=interactions+1,successes=successes+excluded.successes',(str(a),str(b),int(success)))
   d.execute('INSERT INTO trust_evidence VALUES(?,?,?,?,?)',(str(uuid4()),str(a),kind,int(success),json.dumps(payload or {})))
   d.execute('INSERT INTO social_events VALUES(?,?,?)',(str(uuid4()),kind,json.dumps(data,default=str)))
 def relationships(self):
  with self.db() as d:return [{"source":a,"target":b,"interactions":n,"successes":s,"reliability_mean":(s+1)/(n+2),"uncertainty":"high" if n<5 else "moderate" if n<20 else "lower"} for a,b,n,s in d.execute('SELECT source,target,interactions,successes FROM relationships')]
 def social_log(self):
  with self.db() as d:return [{"kind":k,**json.loads(b)} for k,b in d.execute('SELECT kind,body FROM social_events')]
 def protocol(self,kind,payload):
  if kind in ('debate','negotiation') and int(payload.get('round',1))>3:raise ValueError('Interaction rounds are bounded to three')
  if kind=='debate':
   arguments=payload.get('arguments',[])
   participants=set(map(str,payload.get('participants',[])))
   if len(arguments)<2 or len(participants)<2:raise ValueError('Debate requires at least two arguments and participants')
   if any(str(a.get('agent_id')) not in participants or not a.get('claim') or not a.get('evidence') for a in arguments):raise ValueError('Each debate argument needs participant authorship, a claim, and evidence')
   payload['dissent_preserved']=True;payload['round_limit']=3
   self._advance_session('debate',payload,participants,arguments)
   payload['unresolved_claims']=[a['claim'] for a in payload['session_history']]
  if kind=='negotiation':
   participants=set(payload.get('participants',[])); accepted=set(payload.get('accepted_by',[]))
   if not participants or not accepted.issubset(participants):raise ValueError('Negotiation participants and valid acceptances are required')
   required=payload.get('required_permissions',{})
   for agent,permission in required.items():
    if agent not in participants or permission not in payload.get('permissions',{}).get(agent,[]):raise ValueError('Negotiated action exceeds a participant permission')
   payload['agreement_reached']=participants.issubset(accepted)
   if payload['agreement_reached'] and not payload.get('terms'):raise ValueError('An agreement requires explicit terms')
   self._advance_session('negotiation',payload,participants,payload.get('proposals',[]))
  if kind=='coalition':
   if payload.get('action') not in ('form','dissolve') or len(payload.get('members',[]))<2:raise ValueError('Coalition needs form/dissolve action and at least two members')
   coalition_id=str(payload.get('coalition_id') or uuid4());members=sorted(set(map(str,payload['members'])))
   if payload['action']=='form':
    if payload.get('purpose') is None:raise ValueError('Coalition purpose is required')
    with self.db() as d:d.execute('INSERT INTO coalitions VALUES(?,?,?) ON CONFLICT(id) DO NOTHING',(coalition_id,json.dumps(members),'active'))
    with self.db() as d:
     row=d.execute('SELECT members,status FROM coalitions WHERE id=?',(coalition_id,)).fetchone()
     if not row or row[1]!='active' or sorted(json.loads(row[0]))!=members:raise ValueError('Coalition id is already used by a different or retired coalition')
   else:
    actor=str(payload.get('actor_id',''))
    with self.db() as d:row=d.execute('SELECT members,status FROM coalitions WHERE id=?',(coalition_id,)).fetchone()
    if not row or row[1]!='active':raise ValueError('Only an active coalition can be dissolved')
    if actor not in json.loads(row[0]):raise ValueError('Only coalition members can request dissolution')
    with self.db() as d:d.execute('UPDATE coalitions SET status=? WHERE id=?',('dissolved',coalition_id))
   payload.update({'coalition_id':coalition_id,'members':members,'status':'active' if payload['action']=='form' else 'dissolved'})
  record_id=str(uuid4());self.record_social(kind,{**payload,'interaction_id':record_id});return {"id":record_id,"kind":kind,"recorded":True,"payload":payload}
 def _advance_session(self,kind,payload,participants,items):
  participants=sorted(participants);round_no=int(payload.get('round',1));sid=str(payload.get('session_id') or uuid4())
  with self.db() as d:
   old=d.execute('SELECT body FROM social_sessions WHERE id=?',(sid,)).fetchone()
   state=json.loads(old[0]) if old else {"kind":kind,"participants":participants,"round":0,"history":[],"status":"open"}
   if state['kind']!=kind or state['participants']!=participants or state['status']!='open':raise ValueError('Session is closed or participant set changed')
   if round_no!=state['round']+1:raise ValueError('Interaction rounds must advance sequentially')
   if kind=='debate':state['history'].extend(items)
   else:state['history'].append({"round":round_no,"proposals":items,"accepted_by":payload.get('accepted_by',[]),"terms":payload.get('terms')})
   state['round']=round_no;state['status']='closed' if payload.get('close') or round_no==3 or (kind=='negotiation' and payload.get('agreement_reached')) else 'open'
   d.execute('INSERT INTO social_sessions VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',(sid,kind,json.dumps(state,default=str)))
  payload['session_id']=sid;payload['session_round']=round_no;payload['session_status']=state['status'];payload['session_history']=state['history']
 def vote(self,options,votes):
  if len(set(options))!=len(options) or not options:raise ValueError('Voting options must be non-empty and unique')
  tally={x:0 for x in options}; abstain=0
  voters=set()
  for v in votes:
   voter=v.get('agent_id')
   if voter is not None and voter in voters:raise ValueError('An agent may cast only one vote')
   if voter is not None:voters.add(voter)
   choice=v.get('choice')
   if choice is None:abstain+=1
   elif choice in tally:tally[choice]+=1
   else:raise ValueError('Vote references an unknown option')
  high=max(tally.values(),default=0); winners=[k for k,v in tally.items() if v==high and high>0]
  return {"tally":tally,"abstentions":abstain,"winner":winners[0] if len(winners)==1 else None,"tie":len(winners)>1}


