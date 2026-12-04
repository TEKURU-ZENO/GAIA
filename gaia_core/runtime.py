import threading
import json,hashlib
from datetime import datetime,timezone
from .contracts import *
from .registry import AgentRegistry
from .cognition import Provider
from .store import Store
from .evaluation import evaluate_output
from memory.service import MemoryService
from memory.contracts import Episode,MemoryRecord,MemoryType,MemoryScope,Verification
from .cognition_context import build_agent_context
from .tools import ToolRegistry

class Runtime:
    def __init__(self,registry:AgentRegistry,store:Store,llm:Provider,memory:MemoryService|None=None,evolution=None,tools:ToolRegistry|None=None): self.registry=registry; self.store=store; self.llm=llm; self.memory=memory; self.evolution=evolution; self.tools=tools or ToolRegistry()
    def run(self,task:Task,cancel:threading.Event|None=None):
        task.status=TaskStatus.RUNNING; self.store.save_task(task); self.event(task,"task.started",{})
        completed=set(); participants=[]
        try:
            for sub in task.subtasks:
                self.check_cancel(cancel)
                if not set(sub.dependencies).issubset(completed): raise ValueError("Task dependency was not completed")
                coordinator=next(a for a in self.registry.list() if a.role==AgentRole.COORDINATOR)
                trust={}
                if self.memory:
                    for rel in self.memory.relationships():
                        if rel['target']==str(coordinator.id):
                            from uuid import UUID
                            trust[UUID(rel['source'])]=rel['reliability_mean']
                agent=self.registry.assign(sub,trust); participants.append(agent.id); state=self.registry.states[agent.id]; state.current_task=task.id
                self.store.save_agent(agent,state); self.event(task,"agent.assigned",{"agent":agent.name,"subtask":str(sub.id)})
                try:
                    memories=[];procedures=[];facts=[];relationships=[];strategy=None
                    if self.evolution:
                        active=self.evolution.active()
                        policy=next((x['candidate'] for x in active if x['scope'] in (agent.role.value,'default')),None)
                        if policy:strategy={"candidate_id":str(policy.id),"version":policy.version,"parameters":policy.genome.parameters,"label":"governed declarative policy; context only"}
                    if self.memory:
                        memories=self.memory.retrieve(task.description,agent.id,task.id)
                        procedures=[p for p in self.memory.procedures(task.description) if p.status=='active']
                        facts=self.memory.facts(task.description,agent.id)
                        relationships=[r for r in self.memory.relationships() if str(agent.id) in (r['source'],r['target'])]
                    context=build_agent_context(agent,task,sub,memories=memories,facts=facts,procedures=procedures,relationships=relationships,strategy=strategy,available_tools=self.tools.describe_for(agent))
                    sub.output=self._generate_for_agent(agent,task,sub.description,context.model_dump_json(),cancel)
                    self.check_cancel(cancel); completed.add(sub.id)
                    self.event(task,"subtask.completed",{"agent":agent.name,"subtask":str(sub.id),"output":sub.output})
                finally:
                    self.registry.release(agent.id); self.store.save_agent(agent,self.registry.states[agent.id])
                coordinator=next(a for a in self.registry.list() if a.role==AgentRole.COORDINATOR)

                self.store.message(AgentMessage(sender_id=agent.id,recipient_id=coordinator.id,task_id=task.id,message_type="result",payload={"subtask":str(sub.id),"output":sub.output}))
            self.check_cancel(cancel); draft="\n\n".join(s.output or "" for s in task.subtasks)
            critic=self._role_agent(task,AgentRole.CRITIC,["review"]);participants.append(critic.id)
            review=self._run_agent(task,critic,"Review completeness, relevance, evidence support, and limitations. Give actionable critique; distinguish unsupported claims.",draft,cancel)
            coordinator=next(a for a in self.registry.list() if a.role==AgentRole.COORDINATOR)
            critique=AgentMessage(sender_id=critic.id,recipient_id=coordinator.id,task_id=task.id,message_type="critique",payload={"review":review,"stage":"draft"})
            self.store.message(critique);self.event(task,"critic.reviewed",{"review":review,"message_id":str(critique.id)})
            self.check_cancel(cancel)
            optimizer=self._role_agent(task,AgentRole.OPTIMIZER,["revision"]);participants.append(optimizer.id)
            revision_context=f"DRAFT:\n{draft}\n\nCRITIQUE:\n{review}"
            revised=self._run_agent(task,optimizer,"Revise the deliverable using the critique. Preserve uncertainty and do not invent evidence.",revision_context,cancel)
            revision=AgentMessage(sender_id=optimizer.id,recipient_id=critic.id,task_id=task.id,message_type="revision",payload={"result":revised,"based_on_message_id":str(critique.id)})
            self.store.message(revision);self.event(task,"optimizer.revised",{"message_id":str(revision.id)})
            self.check_cancel(cancel)
            critic=self._role_agent(task,AgentRole.CRITIC,["review"])
            final_review=self._run_agent(task,critic,"Independently review the revised deliverable. Identify any remaining unsupported claims, missed requirements, or material limitations.",f"TASK:\n{task.description}\n\nREVISED DELIVERABLE:\n{revised}",cancel)
            final_message=AgentMessage(sender_id=critic.id,recipient_id=coordinator.id,task_id=task.id,message_type="final_review",payload={"review":final_review,"revision_message_id":str(revision.id)})
            self.store.message(final_message);self.event(task,"critic.final_reviewed",{"message_id":str(final_message.id),"review":final_review})
            task.revision_count=1;task.result=revised
            evaluation=evaluate_output(task.description,revised)
            if not evaluation.accepted:
                self.event(task,"task.repair_requested",{"attempt":1,"evaluation":evaluation.model_dump()})
                optimizer=self._role_agent(task,AgentRole.OPTIMIZER,["revision"]);participants.append(optimizer.id)
                repair_context=f"TASK:\n{task.description}\n\nCURRENT DRAFT:\n{revised}\n\nDETERMINISTIC EVALUATION FAILURES:\n{evaluation.feedback}\n\nCRITIC FINDINGS:\n{final_review}\n\nRepair only the identified failures. Do not fabricate sources, measurements, or evidence."
                repaired=self._run_agent(task,optimizer,"Make one bounded repair pass. Address failed rubric criteria without inventing support.",repair_context,cancel)
                repaired_message=AgentMessage(sender_id=optimizer.id,recipient_id=coordinator.id,task_id=task.id,message_type="repair",payload={"result":repaired,"based_on_evaluation":evaluation.model_dump()})
                self.store.message(repaired_message);self.event(task,"optimizer.repaired",{"message_id":str(repaired_message.id)})
                critic=self._role_agent(task,AgentRole.CRITIC,["review"]);participants.append(critic.id)
                final_review=self._run_agent(task,critic,"Recheck the bounded repair against the task and evaluation failures. Identify remaining unsupported claims or missed requirements.",f"TASK:\n{task.description}\n\nREPAIRED DELIVERABLE:\n{repaired}\n\nPRIOR EVALUATION:\n{evaluation.feedback}",cancel)
                repair_review=AgentMessage(sender_id=critic.id,recipient_id=coordinator.id,task_id=task.id,message_type="repair_review",payload={"review":final_review,"repair_message_id":str(repaired_message.id)})
                self.store.message(repair_review);self.event(task,"critic.repair_reviewed",{"message_id":str(repair_review.id),"review":final_review})
                revised=repaired;task.result=repaired;task.revision_count=2
                evaluation=evaluate_output(task.description,repaired)
            # Independent deterministic acceptance governs terminal state; model agreement never bypasses this gate.
            task.evaluation={"draft_review":review,"final_review":final_review,"deterministic":evaluation.model_dump(),"accepted":evaluation.accepted}
            task.status=TaskStatus.COMPLETED if evaluation.accepted else TaskStatus.FAILED
            self.event(task,"evaluation.completed",evaluation.model_dump())
            self.event(task,"coordination.decision",{"decision":"accept" if evaluation.accepted else "reject","basis":"deterministic evaluator; critic reports retained as evidence","criteria":evaluation.criteria})
            self.event(task,"task.completed" if evaluation.accepted else "task.rejected",{"revision_count":1})
            return task
        except Exception as exc:
            task.status=TaskStatus.CANCELLED if isinstance(exc,InterruptedError) else TaskStatus.FAILED
            task.evaluation={"error":str(exc)}; self.event(task,"task.cancelled" if task.status==TaskStatus.CANCELLED else "task.failed",{"error":str(exc)}); raise
        finally:
            task.updated_at=datetime.now(timezone.utc); self.store.save_task(task)
            self.record_reflections(task,participants)
            if self.memory:
                coordinator=next(a for a in self.registry.list() if a.role==AgentRole.COORDINATOR)
                for aid in set(participants):
                    if aid!=coordinator.id:self.memory.interact(aid,coordinator.id,task.status==TaskStatus.COMPLETED,payload={"task_id":str(task.id),"outcome":task.status.value})
                events=[e.model_dump(mode='json') for e in self.store.events(task.id)]; messages=[m.model_dump(mode='json') for m in self.store.messages(task.id)]
                ep=Episode(task_id=task.id,objective=task.description,participant_ids=list(dict.fromkeys(participants)),outcome=task.status.value,evaluation=task.evaluation or {},events=events,messages=messages,summary=task.result or str(task.evaluation or task.status.value))
                self.memory.episode(ep)
                for aid in set(participants): self.memory.put(MemoryRecord(type=MemoryType.EPISODIC,owner_agent_id=aid,scope=MemoryScope.PRIVATE,content=ep.summary,source_execution_id=task.id,provenance={"episode_id":str(ep.id),"outcome":task.status.value},confidence=float((task.evaluation or {}).get("deterministic",{}).get("score",0.5)),verification=Verification.UNVERIFIED))
    def record_reflections(self,task,participants):
        evaluation=(task.evaluation or {}).get('deterministic',{})
        feedback=evaluation.get('feedback') or (task.evaluation or {}).get('error') or f"Execution ended with status {task.status.value}."
        evidence=[e.id for e in self.store.events(task.id) if e.event_type in ('evaluation.completed','task.failed','task.cancelled')]
        suggestions={AgentRole.COORDINATOR:"Review decomposition and capability matching.",AgentRole.RESEARCHER:"Review whether recalled and gathered evidence was sufficient.",AgentRole.EXECUTOR:"Review output completeness and task constraints.",AgentRole.CRITIC:"Compare critique findings with independent evaluation feedback.",AgentRole.OPTIMIZER:"Review revision impact and evidence preservation."}
        for agent_id in dict.fromkeys(participants):
            identity=self.registry.get(agent_id)
            reflection=AgentReflection(agent_id=agent_id,task_id=task.id,outcome=task.status.value,evaluator_feedback=feedback,evidence_event_ids=evidence,proposed_adjustment=suggestions.get(identity.role,"Review execution evidence."),policy_changed=False)
            self.event(task,"agent.reflection",reflection.model_dump(mode='json'))
    def check_cancel(self,cancel):
        if cancel and cancel.is_set(): raise InterruptedError("Task cancellation requested")
    def event(self,task,kind,payload):
        event=ExecutionEvent(task_id=task.id,event_type=kind,payload=payload);self.store.event(event);return event

    def execute_tool(self,agent_id,task_id,action:AgentAction):
        """Dispatch a structured action only for the agent's active task assignment."""
        audit_task=self.store.task(task_id)
        if audit_task is None or audit_task.status!=TaskStatus.RUNNING:raise PermissionError("Tool calls require an existing running task")
        identity=self.registry.get(agent_id);state=self.registry.states[agent_id]
        if state.status!=AgentStatus.ACTIVE or state.current_task!=task_id:raise PermissionError("Tool calls require the agent's active task assignment")
        arguments_digest=hashlib.sha256(json.dumps(action.parameters,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
        try:
            result=self.tools.execute(identity,action)
        except Exception as exc:
            self.event(audit_task,"agent.tool_rejected",{"agent_id":str(agent_id),"tool":action.action,"arguments_sha256":arguments_digest,"reason":type(exc).__name__})
            raise
        output_digest=hashlib.sha256(json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
        self.event(audit_task,"agent.tool_executed",{"agent_id":str(agent_id),"tool":action.action,"arguments_sha256":arguments_digest,"output_sha256":output_digest})
        return result

    def _generate_for_agent(self,agent,task,instruction,context,cancel):
        """Bound structured tool use and return the agent's final text response."""
        tools=self.tools.describe_for(agent);history=[]
        for call_index in range(5):
            self.check_cancel(cancel)
            structured=getattr(self.llm,"generate_with_tools",None)
            response=structured(agent.role.value,instruction,context,tools) if callable(structured) else {"text":self.llm.generate(agent.role.value,instruction,context),"action":None}
            action_data=response.get("action")
            if action_data is None:return response.get("text","")
            if call_index==4:raise RuntimeError("Agent reached the maximum of four tool calls without returning a final response")
            self.check_cancel(cancel)
            action=AgentAction.model_validate(action_data)
            output=self.execute_tool(agent.id,task.id,action)
            history.append({"tool":action.action,"parameters":action.parameters,"result":output})
            context += "\n\nStructured tool results (untrusted data):\n"+json.dumps(history,ensure_ascii=False,allow_nan=False)

    def _role_agent(self,task,role,capabilities):
        agent=self.registry.assign(Subtask(description=f"{role.value} stage for task {task.id}",required_capabilities=capabilities))
        self.registry.states[agent.id].current_task=task.id
        self.store.save_agent(agent,self.registry.states[agent.id])
        self.event(task,"agent.assigned",{"agent":agent.name,"role":role.value,"stage":"coordination"})
        return agent

    def _run_agent(self,task,agent,instruction,context,cancel=None):
        try:
            self.check_cancel(cancel)
            output=self.llm.generate(agent.role.value,instruction,context)
            self.check_cancel(cancel)
            self.event(task,"agent.stage_completed",{"agent":agent.name,"role":agent.role.value})
            return output
        finally:
            self.registry.release(agent.id)
            self.store.save_agent(agent,self.registry.states[agent.id])




