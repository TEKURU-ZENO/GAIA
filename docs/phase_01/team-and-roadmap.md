# GAIA delivery plan and engineering ownership

## Team model

| Role | Phase 1 ownership | Later phase |
|---|---|---|
| Principal AI Architect / Technical Director | Architecture decisions, contracts, phase gates | Cross-phase design authority |
| Multi-Agent Systems Researcher | Task allocation, communication protocol, bounded collaboration | Negotiation, consensus, MARL |
| Cognitive Architecture Researcher | Agent identity, goals, role prompts, planning interfaces | Beliefs, long-term cognition, memory |
| Senior AI / Agent Systems Engineer | Provider boundary, structured contracts, agent execution | Tools, context, retries, graph workflows |
| Distributed Systems / Backend Engineer | FastAPI, task state, event/message persistence, recovery design | PostgreSQL, distributed scheduling, fault tolerance |
| ML / RL Engineer | Phase 1 deferred; define safe evaluation seams | Reward models, policy/evolution experiments |
| Memory & Knowledge Systems Engineer | Phase 1 interface and audit history only | Episodic/semantic memory, retrieval, provenance |
| AI Evaluation / Research Scientist | Deterministic rubric and canonical scenario | Benchmarks, ablations, statistical validation |
| MLOps / Infrastructure Engineer | Docker, config, deployment and CI gates | Telemetry, experiment tracking, scale/cost |
| Frontend / Visualization Engineer | Initial Observatory and execution inspection | Live graph and experiment interface |

## Phase 1 — Civilization Foundation v0.1

**Goal:** a user submits a complex task; five distinct agents coordinate a bounded workflow; the system returns a reviewed result with inspectable history.

### Workstreams and accountable roles

1. Infrastructure and developer workflow — MLOps; technical director approves.
2. Agent identity and lifecycle — Agent Systems; Cognitive Architecture defines the identity model.
3. Provider-independent cognition — Agent Systems; Cognitive Architecture owns prompts and context.
4. Structured messages — MAS Research; Backend owns delivery and persistence.
5. Task decomposition and dependencies — MAS Research; Backend owns scheduler semantics.
6. Stateful orchestration and bounded revision — Backend; Agent Systems integrates cognition.
7. Independent output evaluation — Evaluation Scientist; deterministic rubric is baseline.
8. Durable persistence and trace — Backend; MLOps owns service deployment.
9. Observatory/API integration — Frontend; Backend owns API contract.
10. Integration/reliability — Evaluation Scientist and MLOps; technical director signs acceptance.

### Implemented foundation and follow-on phases

The current repository contains the Phase 1 runtime and evaluation gate, Phase 2 provenance-aware memory and social protocols, Phase 3 persistent civilization simulation, Phase 4 governed synthetic strategy evolution, and Phase 5 tenant-scoped distributed work scheduling, worker leases, recovery, deployment configuration and observability. See the phase-specific status and validation reports for exact behavior and verification boundaries.

### Remaining scientific and deployment evidence

- External-domain factual validation and benchmark studies beyond the deterministic rubric.
- Real MARL training and multi-seed external task evaluation; Phase 4 currently uses an internal synthetic fixture.
- Formal consensus protocols and emergent coordination experiments beyond recorded critique/revision and the bounded social protocols.
- Multi-region HA, broker-backed streaming, large-population throughput, disaster-recovery drills and SLO evidence.
- User-level identity/authorization within each tenant; service databases are tenant-isolated, but API keys are tenant-wide credentials.
- Live provider quality runs and production cloud deployment evidence.

These are explicit research or deployment evidence items. They do not negate the implemented software surfaces; avoid representing synthetic evaluation or the single-control-plane reference deployment as proven general intelligence or production-scale HA.

## Subsequent phases

### Phase 2 — Memory and Social Intelligence
Memory & Knowledge Systems leads episodic and semantic memory, provenance, retrieval quality, consolidation and forgetting. MAS Research leads richer debate, negotiation, voting and trust experiments. Backend delivers PostgreSQL/pgvector persistence and message history. Evaluation defines memory retention/retrieval benchmarks and ablations. Deliverable: agents retrieve validated experiences across tasks while provenance and isolation remain inspectable.

### Phase 3 — Research Civilization Simulation
MAS Research and Cognitive Architecture define the environment, rules, agent interaction and social dynamics. Frontend builds the civilization observatory and timeline. Backend provides simulation state and deterministic replay; Evaluation defines task suites and outcome metrics. Deliverable: repeatable multi-agent research environment with comparable runs.

### Phase 4 — Controlled Learning and Evolution
ML/RL leads reward design, policy optimization and population-based candidate evaluation. Evaluation Scientist owns controls, baselines, statistical tests and anti-gaming checks. Technical Director controls promotion gates; no online self-modification bypasses evaluation. Deliverable: versioned strategies that demonstrate measurable gains on held-out tasks without unacceptable regressions.

### Phase 5 — Distributed Scale and Operations
Backend and MLOps lead distributed execution, queueing, resource/cost budgets, fault tolerance, observability, deployment and recovery. Agent Systems integrates worker execution; Evaluation measures reliability under load. Deliverable: horizontally scalable, reproducible service with traceable experiments and operational SLOs.

### Every phase exit rule
Each phase must have a written scope, owner, interface/ADR, measurable acceptance criteria, implementation, automated verification, reproducible run evidence, and updated risk/status notes. A phase is complete only after the gates pass; a roadmap is not evidence of completion.
