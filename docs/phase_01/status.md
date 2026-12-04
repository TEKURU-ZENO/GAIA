# Phase 1 — Civilization Foundation

## Delivered

- Five identity-backed agent roles, goal-bearing identities, capability assignment and lifecycle controls.
- Dependency-aware task planning, asynchronous API execution, bounded review/revision workflow, cancellation, queued-task recovery, resume, structured messages and SSE event history.
- Provider abstraction with local deterministic mode and OpenAI-compatible text/function-call support.
- Permission-checked, schema-validated tool registry with bounded calls, cancellation checks and redacted execution audit events.
- Typed cognitive context with provenance-labelled memories, facts, active procedures, completed work and permitted tool schemas.
- Critic and Optimizer assigned through the registry; critique and revision messages persist in order; an independent final review is recorded; deterministic evaluation gates task acceptance.
- SQLite local storage and PostgreSQL configured storage, migration ownership, API routes and Observatory.

## Evidence and boundaries

The repository suite is run as part of the integrated closeout (see Phase 5 validation report). PostgreSQL schema initialization is separately exercised in CI. Provider-backed research quality still depends on the selected model and configured credentials; the local provider is a deterministic development fixture. The evaluator now uses the versioned offline rubric described in [evaluation.md](evaluation.md), with task coverage, reference presence, caveat and risky-claim signals. It does not validate source material or factual truth. Tool dispatch is implemented but no external-side-effect tool is registered by default. Formal voting/consensus among agents, learned metacognition and large-scale load evidence remain research/deployment work, not claims made by Phase 1.
