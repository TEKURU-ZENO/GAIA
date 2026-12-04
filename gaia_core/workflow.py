from typing import TypedDict, Any
from langgraph.graph import StateGraph, START, END
class WorkflowState(TypedDict): task: Any; result: Any; error: str | None

def build_workflow(runtime):
    def execute(state):
        try:return {"result":runtime.run(state["task"],state.get("cancel")),"error":None}
        except Exception as exc:return {"result":None,"error":str(exc)}
    graph=StateGraph(WorkflowState); graph.add_node("execute",execute); graph.add_edge(START,"execute"); graph.add_edge("execute",END)
    return graph.compile()
