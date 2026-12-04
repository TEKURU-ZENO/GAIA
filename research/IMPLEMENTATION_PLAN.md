# GAIA Research and Validation Program

This program starts from the frozen Phase 1–5 repository baseline at commit `8d138cba9dee105c262da881104f7e206e635546` (2026-12-04). All work is developed on `research/post-phase5-validation`; changes to the baseline require a new version and a written rationale. The purpose is to establish measurable capabilities and operational evidence, not to extend the phase count.

## Principles

- Keep the existing cognitive runtime. Add learning as a governed action-policy layer, not as a replacement for goals, planning, memory, or permissions.
- Version code, provider/model, prompts, memory snapshot, environment, evolution policy, dataset, harness, seeds, and resource limits for every experiment.
- Separate training, tuning, validation, and held-out test data. A system under evaluation cannot change test labels or final scoring.
- Compare against fixed and trained baselines under matched compute budgets; report raw observations, uncertainty, effect sizes, latency, and cost.
- Treat deterministic local policies, synthetic fixtures, and software smoke tests as engineering baselines. Do not describe them as learned, emergent, factual, or production results.
- Gate expansion on reproducibility and reliability: first the architecture audit, then benchmark and learning infrastructure, then ablations/evolution, and finally ecosystem scale.

## Workstreams and exit gates

| Order | Workstream | Scope | Exit gate |
|---|---|---|---|
| 1 | GAIA-RA: reliability and architecture audit | PostgreSQL transaction/race audit; leases and recovery; tenant isolation and authorization; memory provenance; reproducibility contract; failure injection; frozen baseline | No known critical defect remains without a mitigation; all unresolved limits are explicit; baseline artifacts are immutable and replayable |
| 2 | GAIA-BE: independent benchmarking | External task adapters, fixed baselines, independent scoring, leakage controls, statistical protocol, raw result manifests | At least one external benchmark runs end to end with pinned data and code, an independent scorer, and a reproducible report |
| 3 | GAIA-AL: autonomous learning | Gymnasium/PettingZoo interfaces, PPO/IPPO then MAPPO, trajectories, checkpoints, reward attribution, held-out evaluation | A learned multi-agent policy beats a fixed baseline on a pre-registered held-out task across seeds; report uncertainty and compute |
| 4 | GAIA-SI: social and collective intelligence | Cooperation, trust, negotiation, institutions, collective knowledge, scarcity recovery, social ablations | Improvement is shown against controls and ablations; programmed policies are not called emergent behavior |
| 5 | GAIA-EV: evolutionary intelligence | Policy genomes, co-evolution, novelty/quality-diversity, transfer, regression and lineage studies | Optimization, generalization, adaptation, and evolution are measured separately over multiple generations |
| 6 | GAIA-EC: ecosystem validation | Multiple worlds, worker loss, tenant isolation, disaster recovery, multi-region failover, population and concurrency scaling | Published operating envelope includes throughput, tail latency, resource use, failure rate, recovery time, and known limits |

## Dependency-ordered implementation tasks

1. `RA-01` Audit package boundaries, runtime state, configuration and dependency risks.
2. `RA-02` Verify world tick atomicity across processes, task-store transactions, lease expiry/supersession, reservations and idempotency.
3. `RA-03` Test tenant separation across all durable stores and operator paths; record user-principal gaps.
4. `RA-04` Audit memory provenance, versioning, retrieval authorization and forgetting transitions.
5. `RA-05` Add immutable experiment configuration/result registry and deterministic replay manifests.
6. `RA-06` Add failure-injection, backup/restore and recovery-time drills.
7. `BE-01` Implement version-pinned benchmark adapters for claim verification/factuality and multi-agent tasks; keep private or restricted test data out of the repository.
8. `BE-02` Pre-register metric definitions, split boundaries, seeds, baselines, uncertainty intervals and compute limits.
9. `AL-01` Add a small cooperative environment and train/evaluate a learned baseline before larger environments.
10. `AL-02` Integrate learned policies behind existing governance and run memory/social ablations.
11. `EV-01` Connect learned-policy artifacts to versioned evolution and test multi-generation transfer/regression.
12. `EC-01` Exercise active/standby regions, restore from backups, inject worker/database failure and scale load progressively.

## Flagship experiment protocol

Question: Do memory-enabled, socially interacting, learning agents with governed evolution outperform independently acting and non-evolving agents on held-out multi-agent environments?

Groups: (1) independent/no persistent memory; (2) memory; (3) memory plus social interaction; (4) memory, social interaction and learning; (5) all prior capabilities plus governed evolution. Hold model/provider and total training/inference budget constant where the method allows. Use multiple predeclared seeds, training/validation/test environments, independent scoring, and component ablations. Report individual and population outcomes, confidence intervals/effect sizes, inference/compute budget, and all failed runs. No single aggregate score substitutes for the component results.

## Infrastructure validation sequence

- Reliability: concurrent tick/workload claims, lease expiry, duplicate completion, tenant-crossing attempts, database restart, worker termination and queue recovery.
- Disaster recovery: create data, snapshot/backup, restore to an isolated target, verify row counts and checksums, then resume work and measure RPO/RTO.
- Multi-region: document writer authority, replication lag, failover/failback and split-brain prevention; test active/standby using isolated local services before any cloud rollout.
- Scale: step through 10, 100, 500, 1,000 and larger agent populations only when earlier stages remain within configured memory, latency and error budgets.

Cloud deployment, external paid provider calls, and managed multi-region resources require actual credentials and an approved target. Until then, use reproducible local/CI drills and report them as simulations rather than production availability evidence.

## Decision log

- Frozen starting point: the Phase 1–5 `main` commit above and its passing Python 3.12 GitHub Actions run.
- Initial implementation order: architecture/concurrency/security audit and frozen baseline, then experiment registry, benchmark harness, learning baseline, and operational drills.
- Initial external factuality choices to evaluate: FEVER for claim verification against evidence and HaluEval for hallucination recognition. Dataset release, split, license and scoring protocol must be recorded per adapter; scores from one benchmark must not be generalized to factuality overall.
- GAIA-MARL-01 uses MPE2 Simple Spread v1.1.1 as the first external learning target because it is installable in the available Python 3.14 environment and retains the PettingZoo API. Overcooked-AI and Melting Pot remain subsequent targets; their separate dependency/data pipelines need to be validated before a frozen study.
