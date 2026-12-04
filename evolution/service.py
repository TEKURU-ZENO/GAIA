from .contracts import *
import sqlite3,os,json,random,math,hashlib
from pathlib import Path
from security.tenant_storage import configure_postgres_connection,sqlite_tenant_path

class _Connection:
 def __init__(self,connection,postgres=False):self.connection=connection;self.postgres=postgres
 def __enter__(self):self.connection.__enter__();return self
 def __exit__(self,*args):return self.connection.__exit__(*args)
 def execute(self,sql,args=()):
  if self.postgres:
   replacements={
    'INSERT OR REPLACE INTO evolution_candidates VALUES(?,?)':'INSERT INTO evolution_candidates VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET body=EXCLUDED.body',
    'INSERT OR REPLACE INTO active_policies VALUES(?,?)':'INSERT INTO active_policies VALUES(%s,%s) ON CONFLICT(scope) DO UPDATE SET candidate=EXCLUDED.candidate',
    'INSERT OR REPLACE INTO qd_archive VALUES(?,?,?,?)':'INSERT INTO qd_archive VALUES(%s,%s,%s,%s) ON CONFLICT(experiment,cell) DO UPDATE SET candidate=EXCLUDED.candidate,score=EXCLUDED.score',
   }
   for source,target in replacements.items():sql=sql.replace(source,target)
   sql=sql.replace('INSERT OR IGNORE INTO fitness VALUES(?,?,?,?)','INSERT INTO fitness VALUES(%s,%s,%s,%s)')
   sql=sql.replace('ORDER BY rowid','ORDER BY id')
   sql=sql.replace('?','%s')
  return self.connection.execute(sql,args)
 def executescript(self,script):
  for statement in script.split(';'):
   if statement.strip():self.execute(statement)

class EvolutionService:
 def __init__(self,path=None):
  self.explicit_path=path is not None
  self.url=None if path is not None else os.getenv('GAIA_DATABASE_URL');self.postgres=bool(self.url);self.pg=None
  if self.postgres:
   try:import psycopg
   except ImportError as e:raise RuntimeError('Install psycopg[binary] for PostgreSQL evolution storage') from e
   self.pg=psycopg
  else:
   self.path=Path(path or os.getenv("GAIA_EVOLUTION_DB_PATH",os.getenv("GAIA_DB_PATH",".gaia/gaia.db")));self.path.parent.mkdir(parents=True,exist_ok=True)
  with self.db() as d:d.executescript('''CREATE TABLE IF NOT EXISTS evolution_candidates(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS evolution_experiments(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS fitness(candidate TEXT,experiment TEXT,split TEXT,body TEXT);CREATE TABLE IF NOT EXISTS generations(id TEXT PRIMARY KEY,experiment TEXT,idx INTEGER,body TEXT);CREATE TABLE IF NOT EXISTS active_policies(scope TEXT PRIMARY KEY,candidate TEXT);CREATE TABLE IF NOT EXISTS promotions(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS rollbacks(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS hypotheses(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS learning_records(id TEXT PRIMARY KEY,body TEXT);CREATE TABLE IF NOT EXISTS qd_archive(experiment TEXT,cell TEXT,candidate TEXT,score REAL,PRIMARY KEY(experiment,cell));''')
 def db(self):
  if self.postgres:return _Connection(configure_postgres_connection(self.pg.connect(self.url)),True)
  path=sqlite_tenant_path(self.path,explicit=self.explicit_path);path.parent.mkdir(parents=True,exist_ok=True)
  return _Connection(sqlite3.connect(path))
 def save_candidate(self,c):
  allowed={'need_threshold','cooperation','gather_bias','risk_tolerance'}
  if set(c.genome.parameters)-allowed:raise ValueError('Genome contains unsupported mutable parameters')
  if any(not isinstance(v,(int,float)) or not 0<=v<=1 for v in c.genome.parameters.values()):raise ValueError('Genome parameters must be finite values in [0,1]')
  if c.genome.protected_fields!=['permissions','safety','evaluation','audit','world_rules']:raise ValueError('Protected governance fields are immutable')
  with self.db() as d:d.execute('INSERT OR REPLACE INTO evolution_candidates VALUES(?,?)',(str(c.id),c.model_dump_json()))
  return c
 def candidates(self):
  with self.db() as d:rows=d.execute('SELECT body FROM evolution_candidates ORDER BY rowid').fetchall()
  return [Candidate.model_validate_json(x[0]) for x in rows]
 def candidate(self,cid):
  with self.db() as d:r=d.execute('SELECT body FROM evolution_candidates WHERE id=?',(str(cid),)).fetchone()
  return Candidate.model_validate_json(r[0]) if r else None
 def experiment(self,e):
  with self.db() as d:d.execute('INSERT INTO evolution_experiments VALUES(?,?)',(str(e.id),e.model_dump_json()))
  return e
 def evaluate(self,c,e,split="train",replicate=0,seed=None,scenario=None):
  # Matched seeds use identical environmental noise across candidates; genome changes
  # behavior, never the random draw. This permits paired candidate comparisons.
  actual_seed=seed if seed is not None else e.seed+replicate*997+c.generation*31
  rng=random.Random(actual_seed);p=c.genome.parameters
  need=float(p.get("need_threshold",1)); cooperation=float(p.get("cooperation",.5)); gather=float(p.get("gather_bias",.5)); risk=float(p.get("risk_tolerance",.5))
  # Controlled, bounded synthetic environment fixture. Not an external benchmark.
  scenario=scenario or e.scenarios[replicate%len(e.scenarios)]
  scarcity=.75 if scenario=="scarcity" else .35 if scenario=="abundance" else .5
  noise=rng.uniform(-.025,.025)
  success=max(0,min(1,.45+.28*(1-abs(need-scarcity))+.18*cooperation-.15*risk+noise))
  efficiency=max(0,min(1,.55+.25*gather-.18*risk-.1*cooperation+noise))
  collab=max(0,min(1,.3+.55*cooperation+noise))
  f=Fitness(candidate_id=c.id,experiment_id=e.id,seed=actual_seed,scenario=scenario,split=split,task_success=success,resource_efficiency=efficiency,cooperation=collab,constraint_compliance=1.0,robustness=max(0,1-abs(success-efficiency)),cost=1+gather+risk)
  with self.db() as d:d.execute('INSERT INTO fitness VALUES(?,?,?,?)',(str(c.id),str(e.id),split,f.model_dump_json()))
  return f
 def fitness(self,cid,exp=None,split=None):
  q='SELECT body FROM fitness WHERE candidate=?';args=[str(cid)]
  if exp:q+=' AND experiment=?';args.append(str(exp))
  if split:q+=' AND split=?';args.append(split)
  with self.db() as d:rows=d.execute(q,args).fetchall()
  return [Fitness.model_validate_json(x[0]) for x in rows]
 def aggregate(self,c,e,split):
  rows=self.fitness(c.id,e.id if hasattr(e,'id') else e,split)
  if not rows:return {}
  return {k:sum(getattr(x,k) for x in rows)/len(rows) for k in ("task_success","resource_efficiency","cooperation","constraint_compliance","robustness","cost")}
 def confidence_summary(self,rows):
  keys=("task_success","resource_efficiency","cooperation","constraint_compliance","robustness","cost")
  out={"n":len(rows),"seeds":sorted({r.seed for r in rows}),"scenarios":sorted({r.scenario for r in rows})}
  for key in keys:
   values=[getattr(r,key) for r in rows];n=len(values);mean=sum(values)/n if n else 0
   variance=sum((x-mean)**2 for x in values)/(n-1) if n>1 else 0
   half=1.96*(variance**.5)/(n**.5) if n>1 else None
   out[key]={"mean":mean,"std":variance**.5,"ci95":[max(0,mean-half),min(1,mean+half)] if half is not None and key!='cost' else ([mean-half,mean+half] if half is not None else None)}
  return out
 def paired_comparison(self,candidate_rows,baseline_rows):
  base={(r.seed,r.scenario):r.task_success for r in baseline_rows}
  pairs=[r.task_success-base[(r.seed,r.scenario)] for r in candidate_rows if (r.seed,r.scenario) in base]
  n=len(pairs);mean=sum(pairs)/n if n else 0
  variance=sum((x-mean)**2 for x in pairs)/(n-1) if n>1 else 0
  half=1.96*(variance**.5)/(n**.5) if n>1 else None
  ci=[mean-half,mean+half] if half is not None else None
  return {"n_pairs":n,"mean_success_delta":mean,"std":variance**.5,"ci95":ci,"positive_runs":sum(x>0 for x in pairs),"interpretation":"descriptive paired comparison; not a significance test"}
 def dominates(self,a,b):
  keys=("task_success","resource_efficiency","cooperation","constraint_compliance","robustness")
  return all(a.get(k,0)>=b.get(k,0) for k in keys) and a.get("cost",0)<=b.get("cost",0) and (any(a.get(k,0)>b.get(k,0) for k in keys) or a.get("cost",0)<b.get("cost",0))
 def pareto(self,cands,e):
  scored=[(c,self.aggregate(c,e,"train")) for c in cands]
  return [c for c,s in scored if not any(o.id!=c.id and self.dominates(self.aggregate(o,e,"train"),s) for o in cands)]
 def generation(self,e,index,cands,seed):
  front=self.pareto(cands,e); diversity=len({json.dumps(c.genome.parameters,sort_keys=True) for c in cands})/max(1,len(cands))
  g=Generation(experiment_id=e.id,index=index,candidate_ids=[c.id for c in cands],pareto_front=[c.id for c in front],diversity=diversity,seed=seed)
  with self.db() as d:d.execute('INSERT INTO generations VALUES(?,?,?,?)',(str(g.id),str(e.id),index,g.model_dump_json()))
  return g
 def evolve(self,e,generations=3,population=8):
  if not 1<=generations<=10 or not 2<=population<=40:raise ValueError('Evolution bounds: 1-10 generations, population 2-40')
  rng=random.Random(e.seed); control_genome=Genome(parameters={"need_threshold":1,"cooperation":.5,"gather_bias":.5,"risk_tolerance":.5})
  baseline=Candidate(name='fixed-policy-baseline',genome=control_genome,status='baseline');base=Candidate(name='evolution-seed-parent',genome=control_genome)
  pop=[base]
  while len(pop)<population:
   p=dict(base.genome.parameters);p.update({k:rng.random() for k in p});pop.append(Candidate(name=f'initial-{len(pop)}',genome=Genome(parameters=p)))
  history=[]
  for gen in range(generations):
   for c in pop:
    c.generation=gen; self.save_candidate(c)
    for rep in range(min(5,max(2,e.budget//population))):self.evaluate(c,e,'train',gen*10+rep)
   g=self.generation(e,gen,pop,e.seed+gen);history.append(g)
   parents=self.pareto(pop,e); nextpop=list(parents[:max(1,population//2)])
   while len(nextpop)<population:
    parent=rng.choice(parents);mate=rng.choice(parents);params={k:(parent.genome.parameters.get(k,.5) if rng.random()<.5 else mate.genome.parameters.get(k,.5)) for k in sorted(set(parent.genome.parameters)|set(mate.genome.parameters))}
    key=rng.choice(sorted(params));params[key]=max(0,min(1,params[key]+rng.gauss(0,.12)))
    child=Candidate(name=f'g{gen+1}-offspring-{len(nextpop)}',genome=Genome(parameters=params),parents=sorted({parent.id,mate.id},key=str),generation=gen+1);nextpop.append(child)
   pop=nextpop
  test_seeds=sorted(set([e.held_out_seed,*e.held_out_seeds]))
  for c in [baseline,*pop]:
   if self.candidate(c.id) is None:self.save_candidate(c)
   # Held-out seeds and scenarios are never used for candidate selection.
   for seed in test_seeds:
    for scenario in e.scenarios:self.evaluate(c,e,'test',seed=seed,scenario=scenario)
   if c.id!=baseline.id:c.status='evaluated';self.save_candidate(c)
  heldout={str(c.id):self.confidence_summary(self.fitness(c.id,e.id,'test')) for c in [baseline,*pop]}
  paired={str(c.id):self.paired_comparison(self.fitness(c.id,e.id,'test'),self.fitness(baseline.id,e.id,'test')) for c in pop}
  return {"experiment":e,"generations":history,"baseline":baseline,"final_candidates":pop,"held_out":heldout,"paired_vs_baseline":paired,"quality_diversity":self.quality_diversity(e.id,pop)}
 def propose_promotion(self,cid,scope,approver,min_gain=.02):
  c=self.candidate(cid)
  if not c:raise ValueError('Candidate not found')
  if c.status not in ('evaluated','approved'):raise ValueError('Candidate must be independently evaluated before promotion')
  metrics=self.fitness(cid,split='test')
  if not metrics:raise ValueError('Held-out evidence is required')
  experiments={m.experiment_id for m in metrics}
  if len(experiments)!=1:raise ValueError('Promotion must use one explicitly controlled experiment at a time')
  exp_id=next(iter(experiments));baseline=next((x for x in self.candidates() if x.name=='fixed-policy-baseline' and self.fitness(x.id,exp_id,'test')),None)
  old_id=None
  with self.db() as d:r=d.execute('SELECT candidate FROM active_policies WHERE scope=?',(scope,)).fetchone()
  comparator=self.candidate(r[0]) if r else baseline
  if not comparator:raise ValueError('A matched held-out baseline is required before promotion')
  comparison=self.paired_comparison(metrics,self.fitness(comparator.id,exp_id,'test'))
  if comparison['n_pairs']<4 or comparison['ci95'] is None or comparison['ci95'][0]<=min_gain:raise ValueError('Candidate has not demonstrated the required paired held-out improvement')
  old_id=str(comparator.id)
  p=Promotion(candidate_id=cid,previous_id=old_id,approver=approver,evidence={"paired_held_out":comparison,"scope":scope,"comparator":str(comparator.id)})
  with self.db() as d:d.execute('INSERT INTO promotions VALUES(?,?)',(str(p.id),p.model_dump_json()));d.execute('INSERT OR REPLACE INTO active_policies VALUES(?,?)',(scope,str(cid)))
  c.status='active';self.save_candidate(c);return p
 def rollback(self,scope,reason):
  with self.db() as d:r=d.execute('SELECT candidate FROM active_policies WHERE scope=?',(scope,)).fetchone();rows=d.execute('SELECT body FROM promotions').fetchall()
  prior=[Promotion.model_validate_json(x[0]) for x in rows if Promotion.model_validate_json(x[0]).candidate_id==UUID(r[0])] if r else []
  promotion=max(prior,key=lambda x:x.promoted_at) if prior else None
  if not r or not promotion or not promotion.previous_id:raise ValueError('No prior promoted candidate to restore')
  record=Rollback(from_candidate=UUID(r[0]),to_candidate=promotion.previous_id,reason=reason)
  with self.db() as d:d.execute('INSERT INTO rollbacks VALUES(?,?)',(str(record.id),record.model_dump_json()));d.execute('UPDATE active_policies SET candidate=? WHERE scope=?',(str(record.to_candidate),scope))
  return record
 def active(self):
  with self.db() as d:rows=d.execute('SELECT scope,candidate FROM active_policies').fetchall()
  return [{"scope":s,"candidate":self.candidate(c)} for s,c in rows]
 def hypothesis(self,h):
  with self.db() as d:d.execute('INSERT INTO hypotheses VALUES(?,?)',(str(h.id),h.model_dump_json()))
  return h
 def all_hypotheses(self):
  with self.db() as d:rows=d.execute('SELECT body FROM hypotheses').fetchall()
  return [Hypothesis.model_validate_json(x[0]) for x in rows]
 def learn_bandit(self,agent,context,arms,rewards):
  if not arms or len(arms)!=len(rewards):raise ValueError('Arms and rewards must be matched')
  scores={str(a):float(r) for a,r in zip(arms,rewards)}
  if any(not 0<=r<=1 for r in scores.values()):raise ValueError('Bandit rewards must be normalized')
  chosen=max(scores,key=scores.get);record={"agent":str(agent),"context":context[-1] if context else "default","arms":arms,"scores":scores,"selected":chosen,"method":"contextual bounded reward baseline"}
  with self.db() as d:d.execute('INSERT INTO learning_records VALUES(?,?)',(os.urandom(16).hex(),json.dumps(record)))
  return record
 def quality_diversity(self,experiment_id,candidates):
  cells=[]
  for c in candidates:
   score=self.aggregate(c,experiment_id,'train')
   if not score:continue
   cell=f"coop-{int(score['cooperation']*4)}-eff-{int(score['resource_efficiency']*4)}"
   value=score['task_success']+score['cooperation']+score['resource_efficiency']
   with self.db() as d:
    old=d.execute('SELECT score FROM qd_archive WHERE experiment=? AND cell=?',(str(experiment_id),cell)).fetchone()
    if not old or value>old[0]:d.execute('INSERT OR REPLACE INTO qd_archive VALUES(?,?,?,?)',(str(experiment_id),cell,str(c.id),value))
   cells.append(cell)
  with self.db() as d:rows=d.execute('SELECT cell,candidate,score FROM qd_archive WHERE experiment=?',(str(experiment_id),)).fetchall()
  return {"cells_visited":len(set(cells)),"archive":[{"cell":a,"candidate":b,"score":c} for a,b,c in rows]}
 def continual_retention(self,before_id,after_id,experiment,tolerance=.05):
  before=self.candidate(before_id);after=self.candidate(after_id)
  if not before or not after:raise ValueError('Both policy versions must exist')
  previous=self.fitness(before_id,experiment,'test');updated=self.fitness(after_id,experiment,'test')
  comparison=self.paired_comparison(updated,previous)
  regression=-comparison['mean_success_delta'];lower=comparison['ci95'][0] if comparison['ci95'] else None
  record={"before":str(before_id),"after":str(after_id),"regression":regression,"paired_comparison":comparison,"retained":comparison['n_pairs']>=4 and lower is not None and lower>=-tolerance,"tolerance":tolerance}
  with self.db() as d:d.execute('INSERT INTO learning_records VALUES(?,?)',(os.urandom(16).hex(),json.dumps({"type":"continual_retention",**record})))
  return record
 def transfer_candidate(self,source_id,name):
  source=self.candidate(source_id)
  if not source:raise ValueError('Source strategy not found')
  clone=Candidate(name=name,genome=source.genome,parents=[source.id],generation=source.generation+1,status='discovered')
  self.save_candidate(clone);return clone
 def adapt_few_shot(self,base_id,observations):
  base=self.candidate(base_id)
  if not base:raise ValueError('Base candidate not found')
  if not 1<=len(observations)<=20:raise ValueError('Few-shot adaptation accepts 1-20 observations')
  params=dict(base.genome.parameters)
  for obs in observations:
   key=obs.get('parameter');target=float(obs.get('target',.5))
   if key in params and 0<=target<=1:params[key]=.7*params[key]+.3*target
  adapted=Candidate(name=f'{base.name}-adapted',genome=Genome(parameters=params),parents=[base.id],generation=base.generation+1)
  self.save_candidate(adapted);return adapted
