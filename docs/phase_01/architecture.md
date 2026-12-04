# GAIA architecture

The backend separates identity and lifecycle (`AgentRegistry`), task decomposition (`planner`), model/provider behavior (`Provider`), permission-checked function dispatch (`ToolRegistry`), task execution (`Runtime`), graph invocation (`LangGraph`), and durable storage (`Store`). The Runtime retrieves scoped memory and governed strategy context, schedules capable agents, persists communication and lifecycle events, and gates completion on an independent deterministic evaluator.

```mermaid
flowchart LR
  UI[Observatory / API] --> Plan[Planner]
  Plan --> Graph[LangGraph workflow]
  Graph --> Runtime[Agent runtime]
  Runtime --> Registry[Identity and capability registry]
  Runtime --> Provider[Provider abstraction]
  Runtime --> Tools[Permission-checked tool registry]
  Runtime --> Memory[Memory and social services]
  Runtime --> Evolution[Governed strategy context]
  Runtime --> Eval[Independent evaluator]
  Runtime --> Store[(PostgreSQL or local SQLite)]
  Store --> Events[Events, messages and recovery]
```

Each model request receives typed context containing the assigned subtask and dependencies, role goals, permissions, prior completed outputs, source provenance and verification status. Retrieved content is labeled as context rather than authority. Available tool schemas are restricted to the agent's declared permissions. Every tool call is revalidated at dispatch and logged with argument and result digests.

Provider and storage contracts are extension seams; external side effects remain opt-in through application-registered tools. The current evaluator is a deterministic baseline rubric. It establishes repeatable software behavior, not domain truth or general intelligence.
