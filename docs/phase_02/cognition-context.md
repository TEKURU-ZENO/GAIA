# Cognitive context and reflection seam

Each agent identity now carries explicit role goals. Before each reasoning call, GAIA constructs a typed `AgentContext` containing identity, goals, permissions, task/subtask/dependency state, completed work, provenance-labeled memories and knowledge, active procedures, social evidence, and promoted declarative policy references. The context marks retrieved content as advisory and explicitly protects current instructions and permission boundaries from prompt injection through memory.

After execution, the runtime persists a structured `AgentReflection` event for each participating agent. Reflection includes evaluator feedback, source event IDs, an accountable role-specific review prompt, and `policy_changed=false`. Reflections do not modify agent policy or grant capabilities; learning still requires the separately governed evolution pipeline.

See `gaia_core/cognition_context.py`, `gaia_core/contracts.py`, and `gaia_core/runtime.py`.
