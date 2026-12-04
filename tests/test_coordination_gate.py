from gaia_core.contracts import Task,TaskStatus
from gaia_core.registry import AgentRegistry,initial_population
from gaia_core.runtime import Runtime
from gaia_core.store import Store
from gaia_core.planner import plan_task

class RoleProvider:
    def __init__(self,answer):self.answer=answer;self.calls=[]
    def generate(self,role,instruction,context):
        self.calls.append((role,instruction,context))
        if role in ('researcher','executor','optimizer'):return self.answer
        return f'{role} review: check limitations, evidence, and completeness.'

def make_runtime(tmp_path,answer):
    store=Store(tmp_path/'state.db');registry=AgentRegistry()
    for identity in initial_population():registry.register(identity)
    provider=RoleProvider(answer);return Runtime(registry,store,provider),registry,store,provider

def test_critic_optimizer_are_scheduled_and_coordination_messages_ordered(tmp_path):
    answer=('Architecture proposal with explicit limitations and risk controls. '+('Traceable evidence and assumptions. '*8))
    runtime,registry,store,provider=make_runtime(tmp_path,answer)
    task=Task(description='Create an architecture proposal with explicit limitations',subtasks=plan_task('Create an architecture proposal with explicit limitations'))
    result=runtime.run(task)
    assert result.status==TaskStatus.COMPLETED
    assert [m.message_type for m in store.messages(task.id) if m.message_type in {'critique','revision','final_review'}]==['critique','revision','final_review']
    assert sum(1 for role,_,_ in provider.calls if role=='critic')==2
    assert all(registry.states[a.id].status.value=='ready' for a in registry.list())
    events=[e.event_type for e in store.events(task.id)]
    assert events.index('critic.reviewed')<events.index('optimizer.revised')<events.index('critic.final_reviewed')<events.index('coordination.decision')<events.index('task.completed')

def test_failed_independent_evaluation_rejects_task(tmp_path):
    runtime,_,store,_=make_runtime(tmp_path,'short unrelated response')
    task=Task(description='Create an architecture proposal with explicit limitations',subtasks=plan_task('Create an architecture proposal with explicit limitations'))
    result=runtime.run(task)
    assert result.status==TaskStatus.FAILED
    assert result.evaluation['accepted'] is False
    assert any(e.event_type=='task.rejected' for e in store.events(task.id))

def test_one_evaluation_repair_can_recover_a_rejected_draft(tmp_path):
    good='Architecture proposal with explicit limitations and assumptions. '+('The evidence, dependencies, and risk controls are described. '*6)
    runtime,registry,store,_=make_runtime(tmp_path,good)
    class RepairProvider:
        def __init__(self):self.optimizer_calls=0
        def generate(self,role,instruction,context):
            if role=='optimizer':
                self.optimizer_calls+=1
                return 'Short incomplete draft' if self.optimizer_calls==1 else good
            if role=='critic':return 'Review: evidence, limitations, and assumptions are checked.'
            return good
    runtime.llm=RepairProvider()
    task=Task(description='Create an architecture proposal with explicit limitations',subtasks=plan_task('Create an architecture proposal with explicit limitations'))
    result=runtime.run(task)
    assert result.status==TaskStatus.COMPLETED and result.revision_count==2
    assert any(e.event_type=='task.repair_requested' for e in store.events(task.id))
    assert any(m.message_type=='repair' for m in store.messages(task.id))
    assert any(e.event_type=='task.completed' for e in store.events(task.id))
