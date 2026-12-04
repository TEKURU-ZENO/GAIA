from simulation.engine import WorldEngine
from simulation.contracts import *

def test_seeded_population_is_reproducible(tmp_path):
    e=WorldEngine(tmp_path/'w.db')
    d1,s1=e.create(WorldDefinition(name='a',seed=12,population_size=4))
    d2,s2=e.create(WorldDefinition(name='b',seed=12,population_size=4))
    assert [(p.agent_id,p.x,p.y,p.occupation,p.goals,p.needs,p.traits) for p in s1.profiles]==[(p.agent_id,p.x,p.y,p.occupation,p.goals,p.needs,p.traits) for p in s2.profiles]

def test_rule_changes_require_majority_and_affect_resolution(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,s=e.create(WorldDefinition(name='gov',population_size=3,rules={'resource_capacity':100,'gather_per_action':1,'consumption_per_tick':{'food':0}}));e.lifecycle(d.id,'running')
    proposer=s.profiles[0]
    action=WorldAction(world_id=d.id,agent_id=proposer.agent_id,tick=0,kind='propose_rule',rule_name='gather_per_action',rule_value=.25)
    e.propose(action);e.propose(action)
    e.tick(d.id)
    assert len(e.proposals(d.id))==1
    proposal=e.proposals(d.id)[0]
    votes=[WorldAction(world_id=d.id,agent_id=p.agent_id,tick=1,kind='vote',target=str(proposal.id),amount=1) for p in s.profiles]
    e.tick(d.id,votes)
    assert e.proposals(d.id)[0].status=='adopted'
    _,state=e.get(d.id);p=state.profiles[0];before=p.resources['food']
    e.tick(d.id,[WorldAction(world_id=d.id,agent_id=p.agent_id,tick=2,kind='gather',resource='food',amount=1)])
    _,after=e.get(d.id)
    assert round(after.profiles[0].resources['food']-before,2)==.25

def test_agent_lifecycle_and_community_migration_are_audited(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,s=e.create(WorldDefinition(name='population',population_size=2));agent=s.profiles[0]
    community=e.create_community(CommunityDefinition(world_id=d.id,name='North'))
    e.migrate_community(d.id,agent.agent_id,community.id)
    assert e.get(d.id)[1].profiles[0].community_id==community.id
    e.retire_agent(d.id,agent.agent_id,'experiment complete')
    assert not e.get(d.id)[1].profiles[0].active
    kinds=[x.kind for x in e.events(d.id)]
    assert 'agent.migrated' in kinds and 'agent.retired' in kinds

def test_proposal_persistence_is_idempotent(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,s=e.create(WorldDefinition(name='idem',population_size=1));e.lifecycle(d.id,'running');p=s.profiles[0]
    a=WorldAction(world_id=d.id,agent_id=p.agent_id,tick=0,kind='gather',resource='food',amount=1,idempotency_key='once')
    e.propose(a);e.propose(a)
    assert len([x for x in e.events(d.id) if x.kind=='action.proposed'])==1

from concurrent.futures import ThreadPoolExecutor
from simulation.engine import WorldEngine
from simulation.contracts import WorldDefinition

def test_tick_retry_returns_committed_result_without_advancing(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,_=e.create(WorldDefinition(name='idempotent',population_size=3));e.lifecycle(d.id,'running')
    first=e.tick(d.id,expected_tick=0,idempotency_key='request-0')
    replay=e.tick(d.id,expected_tick=0,idempotency_key='request-0')
    assert first==replay
    assert e.get(d.id)[1].tick==1
    with e.db() as db:assert db.execute('SELECT COUNT(*) FROM world_tick_resolutions WHERE world_id=?',(str(d.id),)).fetchone()[0]==1

def test_concurrent_tick_retries_resolve_once(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,_=e.create(WorldDefinition(name='race',population_size=5));e.lifecycle(d.id,'running')
    def tick():return e.tick(d.id,expected_tick=0,idempotency_key='race-0')
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(lambda _:tick(),range(8)))
    assert all(value==results[0] for value in results)
    assert e.get(d.id)[1].tick==1
    with e.db() as db:assert db.execute('SELECT COUNT(*) FROM world_tick_resolutions WHERE world_id=? AND status=?',(str(d.id),'completed')).fetchone()[0]==1

def test_different_retry_key_cannot_advance_same_expected_tick(tmp_path):
    e=WorldEngine(tmp_path/'w.db');d,_=e.create(WorldDefinition(name='stale',population_size=2));e.lifecycle(d.id,'running')
    original=e.tick(d.id,expected_tick=0,idempotency_key='first')
    duplicate=e.tick(d.id,expected_tick=0,idempotency_key='second')
    assert original==duplicate and e.get(d.id)[1].tick==1

def test_seeded_agent_policy_uses_needs_goals_traits_and_reports_metrics(tmp_path):
    definition=WorldDefinition(name='policy',seed=91,population_size=1,width=20,height=20,rules={'resource_capacity':100,'gather_per_action':0.4,'consumption_per_tick':{'food':0}})
    engine=WorldEngine(tmp_path/'policy.db');d,state=engine.create(definition);profile=state.profiles[0]
    profile.resources['food']=0;profile.needs={'food':1};profile.goals=['secure food'];profile.traits={'resourcefulness':1}
    state.status='running';engine.save(d,state)
    next_state,_,metrics=engine.tick(d.id,expected_tick=0,idempotency_key='policy-tick')
    selected=next(e.payload for e in engine.events(d.id) if e.kind=='agent.action_selected')
    assert selected['action']=='gather' and selected['reason']=='unmet resource need'
    assert selected['need']=='food' and selected['goal']=='secure food'
    resolved=next(e.payload for e in engine.events(d.id) if e.kind=='action.resolved')
    assert resolved['amount']<=0.4
    assert metrics['autonomous_action_count']==1
    assert metrics['goal_aligned_action_count']==1
    assert metrics['action_counts']=={'gather':1}
    assert metrics['mean_need_satisfaction']>0
    assert next_state.tick==1

def test_policy_is_seeded_and_respects_movement_institution(tmp_path):
    definition=WorldDefinition(name='movement policy',seed=17,population_size=1,width=100,height=100,rules={'resource_capacity':100,'gather_per_action':1,'consumption_per_tick':{}})
    chosen=[]
    for index in range(2):
        engine=WorldEngine(tmp_path/f'policy-{index}.db');d,state=engine.create(definition);profile=state.profiles[0]
        profile.goals=['explore the world'];profile.needs={};profile.traits={'curiosity':1,'risk_tolerance':1}
        state.status='running';engine.save(d,state)
        engine.adopt_institution(InstitutionDefinition(world_id=d.id,name='no movement',rule='movement_allowed=false'))
        engine.tick(d.id,expected_tick=0,idempotency_key='policy-tick')
        chosen.append(next(e.payload['action'] for e in engine.events(d.id) if e.kind=='agent.action_selected'))
    assert chosen==['rest','rest']
