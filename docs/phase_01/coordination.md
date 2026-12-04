# Coordination and review flow

GAIA runs planned subtasks in dependency order, assigns each one through the capability registry, and returns completed assignments to the ready pool. Runtime retrieves relevant memory for the executing agent, including that agent's private facts; shared team and ecosystem facts continue to follow the memory scope rules.

After subtask results are collected, the Coordinator schedules a Critic with the `review` capability. The critique is persisted before the Optimizer is scheduled with `revision`. The Optimizer receives the draft and critique, and its revision is persisted with a reference to the critique message. A Critic then independently reviews the revised result. Each stage emits execution events and releases its agent assignment even if cancellation or provider errors occur.

The deterministic evaluator decides whether the task reaches `completed` or `failed`; its criteria and the Critic reports are retained on the task and in the event stream. The current baseline evaluator checks nonempty output, task keyword overlap, useful length, and whether limitations are stated. It is a reproducible acceptance gate, not a domain truth or safety validator.

## Current limits

- Critic and Optimizer outputs are model-generated review artifacts. Phase 2 exposes bounded debate, negotiation and voting protocols as services, but they are not yet part of the coordinator's task acceptance workflow and do not implement formal consensus guarantees.
- The evaluator's keyword and length rubric is intentionally simple and can accept incorrect content or reject concise valid work. Domain-specific evaluators and evidence verification are still needed.
- On evaluator rejection, the current flow records `failed` and `task.rejected`; it does not automatically reopen planning or request another revision.
