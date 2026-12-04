# Agent tool execution

`ToolRegistry` is the only execution path for agent-selected functions. The application explicitly registers each name, Pydantic input model, handler, and required permission. Agent context includes JSON schemas only for tools covered by that identity's permissions. OpenAI-compatible providers can return a structured function call; local/custom providers remain backward-compatible through the text-only `generate` interface.

Runtime executes at most four tool calls per agent subtask, checks the active task assignment and permission again at dispatch, validates the input and JSON-safe result, and checks cancellation before dispatch. It records tool name plus argument/result SHA-256 digests without persisting raw arguments or outputs. Unregistered tools, unauthorized calls, malformed parameters, and non-JSON results fail closed. No executable code is accepted from model output.

No external-effect tools are registered by default. Applications that register side-effecting tools own their handler's external authorization, timeout, idempotency and rate limits; GAIA's permission check is an internal agent capability boundary, not an end-user authorization system.
