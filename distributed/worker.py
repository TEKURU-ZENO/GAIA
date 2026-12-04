import os,time,json,urllib.request,urllib.error
BASE=os.getenv('GAIA_CONTROL_URL','http://localhost:8000').rstrip('/');TENANT=os.getenv('GAIA_WORKER_TENANT','development');TOKEN=os.getenv('GAIA_WORKER_TOKEN','');NAME=os.getenv('GAIA_WORKER_NAME','worker');NODE=os.getenv('GAIA_WORKER_NODE','local')
def request(path,body=None,method=None):
 data=json.dumps(body).encode() if body is not None else None;headers={'Content-Type':'application/json','X-GAIA-Tenant':TENANT}
 if TOKEN:headers['Authorization']='Bearer '+TOKEN
 req=urllib.request.Request(BASE+path,data=data,headers=headers,method=method)
 with urllib.request.urlopen(req,timeout=60) as r:return json.loads(r.read()) if r.status!=204 else None
def execute(work):
 p=work['payload'];op=p.get('operation')
 if op=='task.submit':return request('/api/v1/tasks',p['request'],'POST')
 if op=='world.tick':return request(f"/api/v1/worlds/{p['world_id']}/tick",p.get('request',{}),'POST')
 if op=='evolution.run':return request(f"/api/v1/evolution/experiments/{p['experiment_id']}/run?generations={p.get('generations',3)}&population={p.get('population',8)}",{},'POST')
 if op=='memory.consolidate':return request('/api/v1/memory/consolidate',p.get('request',{}),'POST')
 raise ValueError('Unsupported distributed workload operation')
def main():
 identity=request('/api/v1/distributed/workers',{'name':NAME,'node':NODE,'tenant_id':TENANT,'capabilities':['agent','simulation','evolution','learning','memory'],'capacity':{'cpu':4,'memory_gb':8,'gpu':0},'active':True},'POST');wid=identity['id'];print('registered distributed worker',wid)
 while True:
  try:
   request(f'/api/v1/distributed/workers/{wid}/heartbeat',{},'POST');assignment=request(f'/api/v1/distributed/workers/{wid}/claim',{},'POST')
   if not assignment:time.sleep(1);continue
   lease=assignment['lease'];work=assignment['workload_id']
   try:
    result=execute(assignment['workload']);request(f'/api/v1/distributed/workloads/{work}/complete',{'lease_token':lease['token'],'result':result},'POST')
   except Exception as exc:request(f'/api/v1/distributed/workloads/{work}/fail',{'lease_token':lease['token'],'reason':str(exc)},'POST')
  except Exception as exc:print('worker loop error:',exc);time.sleep(2)
if __name__=='__main__':main()
