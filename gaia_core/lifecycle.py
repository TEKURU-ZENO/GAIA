from .contracts import AgentStatus, AgentState
from datetime import datetime, timezone
ALLOWED={AgentStatus.READY:{AgentStatus.ACTIVE,AgentStatus.PAUSED,AgentStatus.TERMINATED},AgentStatus.ACTIVE:{AgentStatus.READY,AgentStatus.WAITING,AgentStatus.COMPLETED,AgentStatus.FAILED,AgentStatus.PAUSED},AgentStatus.WAITING:{AgentStatus.ACTIVE,AgentStatus.FAILED,AgentStatus.PAUSED},AgentStatus.COMPLETED:{AgentStatus.READY,AgentStatus.TERMINATED},AgentStatus.FAILED:{AgentStatus.READY,AgentStatus.TERMINATED},AgentStatus.PAUSED:{AgentStatus.READY,AgentStatus.TERMINATED},AgentStatus.TERMINATED:set()}
def transition(state:AgentState,target:AgentStatus)->AgentState:
    if target not in ALLOWED[state.status]: raise ValueError(f"Invalid lifecycle transition: {state.status} -> {target}")
    state.status=target; state.updated_at=datetime.now(timezone.utc); return state
