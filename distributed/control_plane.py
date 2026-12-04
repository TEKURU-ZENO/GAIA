from .contracts import *
import sqlite3,os,json,math
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import UUID
from contextlib import contextmanager
from security.tenant_storage import configure_postgres_connection,sqlite_tenant_path

class _Database:
 def __init__(self,path,url=None,explicit=False):self.path=path;self.url=url;self.explicit=explicit;self.conn=None;self.pg=False
 def __enter__(self):
  if self.url:
   import psycopg
   self.conn=configure_postgres_connection(psycopg.connect(self.url));self.pg=True
  else:
   path=sqlite_tenant_path(self.path,explicit=self.explicit);path.parent.mkdir(parents=True,exist_ok=True)
   self.conn=sqlite3.connect(path,timeout=30)
  return self
 def __exit__(self,typ,value,tb):
  try:self.conn.commit() if typ is None else self.conn.rollback()
  finally:self.conn.close()
 def execute(self,sql,args=()):return self.conn.execute(sql.replace('?','%s') if self.pg else sql,args)
 def executescript(self,script):
  for stmt in script.split(';'):
   if stmt.strip():self.execute(stmt)
from contextlib import contextmanager

class ControlPlane:
 def __init__(self,path=None):
  self.explicit_path=path is not None;self.url=None if path is not None else os.getenv('GAIA_DATABASE_URL');self.path=Path(path or os.getenv('GAIA_DB_PATH','.gaia/gaia.db'))
  if not self.url:self.path.parent.mkdir(parents=True,exist_ok=True)
  seq='BIGSERIAL PRIMARY KEY' if self.url else 'INTEGER PRIMARY KEY AUTOINCREMENT'
  with self.db() as d:d.executescript(f'''CREATE TABLE IF NOT EXISTS workers(id TEXT PRIMARY KEY,tenant TEXT,body TEXT);CREATE TABLE IF NOT EXISTS workloads(id TEXT PRIMARY KEY,tenant TEXT,owner TEXT,state TEXT,priority INTEGER,attempt INTEGER,body TEXT,idempotency_key TEXT,created TEXT,UNIQUE(tenant,idempotency_key));CREATE TABLE IF NOT EXISTS leases(workload TEXT PRIMARY KEY,worker TEXT,token TEXT,expires TEXT,body TEXT);CREATE TABLE IF NOT EXISTS distributed_events(seq {seq},id TEXT UNIQUE,tenant TEXT,workload TEXT,kind TEXT,body TEXT,created TEXT);CREATE TABLE IF NOT EXISTS resource_allocations(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS tenant_quotas(tenant TEXT PRIMARY KEY,limits TEXT);CREATE TABLE IF NOT EXISTS workload_results(workload TEXT PRIMARY KEY,result TEXT);''')
 def db(self):return _Database(self.path,self.url,self.explicit_path)
 def register(self,w):
  with self.db() as d:
   existing=d.execute('SELECT tenant FROM workers WHERE id=?',(str(w.id),)).fetchone()
   if existing and existing[0]!=w.tenant_id:raise ValueError('Worker identity is already owned by another tenant')
   d.execute('INSERT INTO workers VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',(str(w.id),w.tenant_id,w.model_dump_json()))
   self.emit_tx(d,w.tenant_id,None,'worker.registered',{'worker_id':str(w.id),'capabilities':w.capabilities})
  return w
 def heartbeat(self,wid):
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   r=d.execute('SELECT body FROM workers WHERE id=?'+(' FOR UPDATE' if self.url else ''),(str(wid),)).fetchone()
   if not r:raise ValueError('Unknown worker')
   w=WorkerIdentity.model_validate_json(r[0]);w.last_heartbeat=datetime.now(timezone.utc)
   d.execute('UPDATE workers SET body=? WHERE id=?',(w.model_dump_json(),str(wid)))
  return w
 def workers(self,tenant):
  with self.db() as d:rows=d.execute('SELECT body FROM workers WHERE tenant=?',(tenant,)).fetchall()
  now=datetime.now(timezone.utc);out=[]
  for r in rows:
   w=WorkerIdentity.model_validate_json(r[0]);out.append((w,w.active and (now-w.last_heartbeat).total_seconds()<30))
  return out
 def submit(self,x):
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   # A durable row gives submissions and quota changes one per-tenant mutex,
   # including the first request before an explicit quota has been configured.
   d.execute("INSERT INTO tenant_quotas(tenant,limits) VALUES(?, '{}') ON CONFLICT(tenant) DO NOTHING",(x.tenant_id,))
   quota=d.execute('SELECT limits FROM tenant_quotas WHERE tenant=?'+(' FOR UPDATE' if self.url else ''),(x.tenant_id,)).fetchone()
   r=d.execute('SELECT body FROM workloads WHERE tenant=? AND idempotency_key=?',(x.tenant_id,x.idempotency_key)).fetchone()
   if r:
    existing=WorkloadDefinition.model_validate_json(r[0])
    same=all(getattr(existing,key)==getattr(x,key) for key in ('tenant_id','owner','kind','payload','requirements','resources','priority','max_attempts','idempotency_key'))
    if not same:raise ValueError('Idempotency key was already used for a different workload')
    return existing
   limits=json.loads(quota[0]) if quota else {}
   active=d.execute("SELECT body FROM workloads WHERE tenant=? AND state IN ('queued','leased')",(x.tenant_id,)).fetchall()
   used={}
   for row in active:
    j=WorkloadDefinition.model_validate_json(row[0])
    for k,v in j.resources.items():used[k]=used.get(k,0)+float(v)
   if any(used.get(k,0)+float(v)>float(limits.get(k,float('inf'))) for k,v in x.resources.items()):raise ValueError('Tenant resource quota exceeded')
   inserted=d.execute('INSERT INTO workloads VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant,idempotency_key) DO NOTHING',(str(x.id),x.tenant_id,x.owner,'queued',x.priority,0,x.model_dump_json(),x.idempotency_key,datetime.now(timezone.utc).isoformat()))
   existing=d.execute('SELECT id,body FROM workloads WHERE tenant=? AND idempotency_key=?',(x.tenant_id,x.idempotency_key)).fetchone()
   actual_id=UUID(existing[0]);actual=WorkloadDefinition.model_validate_json(existing[1])
   if inserted.rowcount:self.emit_tx(d,x.tenant_id,x.id,'workload.queued',{'kind':x.kind})
  return actual
 def claim(self,worker_id,lease_seconds=30):
  if not math.isfinite(float(lease_seconds)) or not 1<=float(lease_seconds)<=86400:raise ValueError('Lease duration must be between 1 and 86400 seconds')
  assignment=None
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   worker=d.execute('SELECT body FROM workers WHERE id=?'+(' FOR UPDATE' if self.url else ''),(str(worker_id),)).fetchone()
   if not worker:raise ValueError('Worker unavailable')
   w=WorkerIdentity.model_validate_json(worker[0])
   if not w.active or (datetime.now(timezone.utc)-w.last_heartbeat).total_seconds()>=30:raise ValueError('Worker unavailable')
   skipped=[]
   while True:
    exclusion=(' AND id NOT IN ('+','.join('?' for _ in skipped)+')') if skipped else ''
    query="SELECT id,body,attempt FROM workloads WHERE tenant=? AND state='queued'"+exclusion+" ORDER BY priority ASC,created ASC LIMIT 1"+(' FOR UPDATE SKIP LOCKED' if self.url else '')
    candidate=d.execute(query,(w.tenant_id,*skipped)).fetchone()
    if not candidate:break
    workload_id,raw,attempt=candidate
    job=WorkloadDefinition.model_validate_json(raw)
    if not set(job.requirements).issubset(w.capabilities):
     skipped.append(workload_id);continue
    reserved={}
    # Capacity leases are tracked in assignment records below; admission respects current lease counts.
    active=d.execute("SELECT workload FROM leases WHERE worker=? AND expires>?",(str(w.id),datetime.now(timezone.utc).isoformat())).fetchall()
    for (leased_id,) in active:
     raw_job=d.execute('SELECT body FROM workloads WHERE id=?',(leased_id,)).fetchone()
     if raw_job:
      leased_job=WorkloadDefinition.model_validate_json(raw_job[0])
      for key,value in leased_job.resources.items():reserved[key]=reserved.get(key,0)+float(value)
    if any(reserved.get(k,0)+float(job.resources.get(k,0))>float(w.capacity.get(k,0)) for k in job.resources):
     skipped.append(workload_id);continue
    attempt+=1;lease=ExecutionLease(workload_id=job.id,worker_id=w.id,expires_at=datetime.now(timezone.utc)+timedelta(seconds=lease_seconds),attempt=attempt)
    updated=d.execute("UPDATE workloads SET state='leased',attempt=? WHERE id=? AND state='queued'",(attempt,workload_id))
    if updated.rowcount!=1:
     skipped.append(workload_id);continue
    d.execute('INSERT INTO leases VALUES(?,?,?,?,?) ON CONFLICT(workload) DO UPDATE SET worker=excluded.worker,token=excluded.token,expires=excluded.expires,body=excluded.body',(str(job.id),str(w.id),str(lease.token),lease.expires_at.isoformat(),lease.model_dump_json()))
    assignment=WorkloadAssignment(workload_id=job.id,worker_id=w.id,workload=job,lease=lease)
    break
   if assignment:self.emit_tx(d,w.tenant_id,job.id,'workload.leased',{'worker_id':str(w.id),'attempt':attempt})
  if assignment:return assignment
  return None
 def workers_for_id(self,wid):
  with self.db() as d:r=d.execute('SELECT body FROM workers WHERE id=?',(str(wid),)).fetchone()
  if not r:return None
  w=WorkerIdentity.model_validate_json(r[0]);return (w,w.active and (datetime.now(timezone.utc)-w.last_heartbeat).total_seconds()<30)
 def complete(self,workload_id,token,result):
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   r=d.execute('SELECT l.token,w.tenant,l.expires FROM leases l JOIN workloads w ON w.id=l.workload WHERE l.workload=?'+(' FOR UPDATE' if self.url else ''),(str(workload_id),)).fetchone()
   if not r or r[0]!=str(token):raise ValueError('Invalid lease token')
   if datetime.fromisoformat(r[2])<datetime.now(timezone.utc):raise ValueError('Lease expired')
   d.execute("UPDATE workloads SET state='completed' WHERE id=?",(str(workload_id),));d.execute('INSERT INTO workload_results VALUES(?,?) ON CONFLICT(workload) DO UPDATE SET result=excluded.result',(str(workload_id),json.dumps(result)));d.execute('DELETE FROM leases WHERE workload=?',(str(workload_id),))
   self.emit_tx(d,r[1],workload_id,'workload.completed',{'result':result})
  return {'workload_id':str(workload_id),'state':'completed'}
 def fail(self,workload_id,token,reason):
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   r=d.execute('SELECT l.token,w.tenant,w.attempt,w.body,l.expires FROM leases l JOIN workloads w ON w.id=l.workload WHERE l.workload=?'+(' FOR UPDATE' if self.url else ''),(str(workload_id),)).fetchone()
   if not r or r[0]!=str(token):raise ValueError('Invalid lease token')
   if datetime.fromisoformat(r[4])<datetime.now(timezone.utc):raise ValueError('Lease expired')
   job=WorkloadDefinition.model_validate_json(r[3]);state='queued' if r[2]<job.max_attempts else 'failed'
   d.execute('UPDATE workloads SET state=? WHERE id=?',(state,str(workload_id)));d.execute('DELETE FROM leases WHERE workload=?',(str(workload_id),))
   self.emit_tx(d,r[1],workload_id,'workload.failed' if state=='failed' else 'workload.retrying',{'reason':reason,'state':state})
  return {'state':state,'attempt':r[2]}
 def reap_expired(self):
  now=datetime.now(timezone.utc).isoformat()
  with self.db() as d:rows=d.execute('SELECT workload,body FROM leases WHERE expires<?',(now,)).fetchall()
  reaped=0
  for wid,raw in rows:
   with self.db() as d:
    if not self.url:d.execute('BEGIN IMMEDIATE')
    row=d.execute('SELECT l.body,l.expires,w.tenant,w.attempt,w.body FROM leases l JOIN workloads w ON w.id=l.workload WHERE l.workload=?'+(' FOR UPDATE OF l,w' if self.url else ''),(wid,)).fetchone()
    if not row or datetime.fromisoformat(row[1])>=datetime.now(timezone.utc):continue
    lease=ExecutionLease.model_validate_json(row[0]);job=WorkloadDefinition.model_validate_json(row[4]);state='queued' if row[3]<job.max_attempts else 'failed'
    d.execute("UPDATE workloads SET state=? WHERE id=? AND state='leased'",(state,wid));d.execute('DELETE FROM leases WHERE workload=?',(wid,))
    self.emit_tx(d,row[2],UUID(wid),'lease.expired',{'worker_id':str(lease.worker_id),'state':state});reaped+=1
  return reaped
 def workload(self,wid,tenant):
  with self.db() as d:
   r=d.execute('SELECT id,tenant,owner,state,attempt,body FROM workloads WHERE id=? AND tenant=?',(str(wid),tenant)).fetchone()
   result=d.execute('SELECT result FROM workload_results WHERE workload=?',(str(wid),)).fetchone()
  return {'id':r[0],'tenant':r[1],'owner':r[2],'state':r[3],'attempt':r[4],'payload':json.loads(r[5]),'result':json.loads(result[0]) if result else None} if r else None
 def emit(self,tenant,wid,kind,payload):
  with self.db() as d:self.emit_tx(d,tenant,wid,kind,payload)
 def emit_tx(self,d,tenant,wid,kind,payload):
  e=DistributedEvent(tenant_id=tenant,workload_id=wid,kind=kind,payload=payload)
  d.execute('INSERT INTO distributed_events(id,tenant,workload,kind,body,created) VALUES(?,?,?,?,?,?)',(str(e.id),tenant,str(wid) if wid else None,kind,e.model_dump_json(),e.created_at.isoformat()))
 def events(self,tenant,after=0,limit=500):
  with self.db() as d:rows=d.execute('SELECT seq,body FROM distributed_events WHERE tenant=? AND seq>? ORDER BY seq LIMIT ?',(tenant,after,limit)).fetchall()
  return [{"sequence":s,**DistributedEvent.model_validate_json(b).model_dump(mode='json')} for s,b in rows]
 def set_quota(self,tenant,limits):
  try:normalized={str(k):float(v) for k,v in limits.items()}
  except (AttributeError,TypeError,ValueError):raise ValueError('Quota limits must be a resource-to-number mapping')
  if any(not math.isfinite(v) or v<0 for v in normalized.values()):raise ValueError('Quota limits must be finite and non-negative')
  with self.db() as d:
   if not self.url:d.execute('BEGIN IMMEDIATE')
   d.execute("INSERT INTO tenant_quotas(tenant,limits) VALUES(?, '{}') ON CONFLICT(tenant) DO NOTHING",(tenant,))
   d.execute('SELECT tenant FROM tenant_quotas WHERE tenant=?'+(' FOR UPDATE' if self.url else ''),(tenant,)).fetchone()
   rows=d.execute("SELECT body FROM workloads WHERE tenant=? AND state IN ('queued','leased')",(tenant,)).fetchall()
   used={}
   for raw, in rows:
    job=WorkloadDefinition.model_validate_json(raw)
    for key,value in job.resources.items():used[key]=used.get(key,0)+float(value)
   if any(value>normalized.get(key,float('inf')) for key,value in used.items()):raise ValueError('Quota cannot be lowered below currently reserved tenant resources')
   d.execute('UPDATE tenant_quotas SET limits=? WHERE tenant=?',(json.dumps(normalized),tenant))
   self.emit_tx(d,tenant,None,'tenant.quota.updated',normalized)
  return normalized
 def overview(self,tenant):
  with self.db() as d:rows=d.execute('SELECT state,COUNT(*) FROM workloads WHERE tenant=? GROUP BY state',(tenant,)).fetchall()
  with self.db() as d:expired=d.execute('SELECT COUNT(*) FROM leases l JOIN workloads w ON w.id=l.workload WHERE w.tenant=? AND l.expires<?',(tenant,datetime.now(timezone.utc).isoformat())).fetchone()[0]
  ws=self.workers(tenant)
  return {"tenant":tenant,"workers":len(ws),"healthy_workers":sum(ok for _,ok in ws),"workloads":dict(rows),"expired_leases_pending":expired}
