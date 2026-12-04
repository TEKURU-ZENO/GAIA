import pytest
from pydantic import BaseModel
from gaia_core.contracts import AgentAction,AgentRole,Subtask,Task,TaskStatus
from gaia_core.registry import AgentRegistry
from gaia_core.runtime import Runtime
from gaia_core.store import Store
from gaia_core.tools import ToolRegistry


class AddInput(BaseModel):
    left:int
    right:int


def make_runtime(tmp_path,permissions):
    registry=AgentRegistry()
    from gaia_core.contracts import AgentIdentity
    identity=AgentIdentity(name='Executor',role=AgentRole.EXECUTOR,capabilities=['math'],permissions=permissions)
    registry.register(identity)
    sub=Subtask(description='add',required_capabilities=['math'])
    selected=registry.assign(sub);registry.states[selected.id].current_task=None
    task=Task(description='Calculate a result',status=TaskStatus.RUNNING)
    store=Store(tmp_path/'runtime.db');store.save_task(task)
    tools=ToolRegistry();tools.register('math.add','math.add',AddInput,lambda x:{'value':x.left+x.right},'Add two numbers.')
    return Runtime(registry,store,None,tools=tools),selected,task,store


def test_tool_dispatch_validates_permissions_and_records_redacted_audit(tmp_path):
    runtime,agent,task,store=make_runtime(tmp_path,['math.add'])
    runtime.registry.states[agent.id].current_task=task.id
    result=runtime.execute_tool(agent.id,task.id,AgentAction(action='math.add',parameters={'left':2,'right':3}))
    assert result=={'value':5}
    event=store.events(task.id)[0]
    assert event.event_type=='agent.tool_executed'
    assert 'arguments_sha256' in event.payload and 'left' not in event.payload


def test_tool_dispatch_rejects_missing_permission_and_invalid_parameters(tmp_path):
    runtime,agent,task,store=make_runtime(tmp_path,[])
    runtime.registry.states[agent.id].current_task=task.id
    with pytest.raises(PermissionError):runtime.execute_tool(agent.id,task.id,AgentAction(action='math.add',parameters={'left':2,'right':3}))
    runtime.registry.states[agent.id].current_task=task.id
    runtime.registry.identities[agent.id]=runtime.registry.identities[agent.id].model_copy(update={'permissions':['math.add']})
    with pytest.raises(ValueError):runtime.execute_tool(agent.id,task.id,AgentAction(action='math.add',parameters={'left':'bad','right':3}))
    assert [e.event_type for e in store.events(task.id)]==['agent.tool_rejected','agent.tool_rejected']

def test_runtime_executes_structured_provider_action_then_returns_final_text(tmp_path):
    runtime,agent,task,store=make_runtime(tmp_path,['math.add'])
    runtime.registry.states[agent.id].current_task=task.id
    class Provider:
        def __init__(self):self.calls=[]
        def generate_with_tools(self,role,instruction,context,tools):
            self.calls.append((role,context,tools))
            if len(self.calls)==1:return {'action':{'action':'math.add','parameters':{'left':4,'right':5}}}
            return {'text':'The result is 9.','action':None}
    provider=Provider();runtime.llm=provider
    result=runtime._generate_for_agent(agent,task,'Calculate 4 + 5','{}',None)
    assert result=='The result is 9.'
    assert provider.calls[0][2][0]['name']=='math.add'
    assert '"value": 9' in provider.calls[1][1]
    assert [event.event_type for event in store.events(task.id)]==['agent.tool_executed']
