from threading import RLock
from .contracts import *
from .lifecycle import transition

class AgentRegistry:
    def __init__(self): self.identities={}; self.states={}; self.lock=RLock()
    def register(self,identity):
        with self.lock:
            if identity.id in self.identities: raise ValueError("Agent identity already registered")
            self.identities[identity.id]=identity; self.states[identity.id]=AgentState(agent_id=identity.id); return self.states[identity.id]
    def get(self,agent_id): return self.identities[agent_id]
    def list(self):
        with self.lock:return list(self.identities.values())
    def assign(self,subtask,reliability=None):
        with self.lock:
            candidates=[a for a in self.identities.values() if set(subtask.required_capabilities).issubset(a.capabilities) and self.states[a.id].status==AgentStatus.READY]
            if not candidates: raise ValueError(f"No ready agent supports {subtask.required_capabilities}")
            if reliability:candidates.sort(key=lambda a:reliability.get(a.id,.5),reverse=True)
            selected=candidates[0]; subtask.assigned_agent_id=selected.id; transition(self.states[selected.id],AgentStatus.ACTIVE); return selected
    def release(self,agent_id,failed=False):
        with self.lock:
            state=self.states[agent_id]
            if state.status==AgentStatus.ACTIVE: transition(state,AgentStatus.FAILED if failed else AgentStatus.READY)
            state.current_task=None

def initial_population():
    return [AgentIdentity(name=n,role=r,capabilities=c,permissions=p,goals=[AgentGoal(description=g)]) for n,r,c,p,g in [
        ("Coordinator",AgentRole.COORDINATOR,["planning","coordination"],["assign_tasks"],"Decompose work, match capabilities, and integrate evidence."),
        ("Researcher",AgentRole.RESEARCHER,["research","synthesis"],["research"],"Find relevant evidence and distinguish facts from assumptions."),
        ("Executor",AgentRole.EXECUTOR,["writing","analysis","architecture"],["execute_tasks"],"Produce the assigned deliverable within task constraints."),
        ("Critic",AgentRole.CRITIC,["review","evaluation"],["review_outputs"],"Independently assess completeness, evidence, and limitations."),
        ("Optimizer",AgentRole.OPTIMIZER,["revision","writing"],["revise_outputs"],"Improve the deliverable using critique without inventing support.")]]
