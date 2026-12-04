# GAIA Phase 4 — Evolution implementation and validation

## Delivered
- Versioned declarative genomes with a strict mutable parameter allowlist; protected permissions, safety, evaluation, audit and world rules cannot be mutated.
- Reproducible seed-based, bounded candidate populations and generations with deterministic synthetic fitness fixtures. Candidate comparisons use matched environment seeds so shared noise is controlled.
- Mutation, crossover, parent lineage, Pareto selection, diversity measurement and a quality-diversity archive.
- Separate held-out evaluation over configurable independent seeds and scenarios; report mean, dispersion, 95% descriptive intervals, and paired candidate-versus-fixed-baseline deltas. Held-out values are never used in Pareto selection.
- Contextual reward-selection baseline, few-shot parameter adaptation, explicit transfer candidates, continual-retention comparison and regression records.
- Evidence-threshold promotion and auditable rollback. Runtime reads only promoted declarative parameters as context; generated candidate code is never executed.
- Hypothesis records and Evolution Observatory at `/evolution`, plus candidate, experiment, fitness, lineage, active-policy, retention, transfer, adaptation and promotion APIs.

## Verification
Evolution records use `GAIA_DATABASE_URL` PostgreSQL when configured, matching the task, memory, simulation and distributed stores; SQLite remains the local fallback. Integrated compilation, tests and PostgreSQL schema initialization are recorded in [`../phase_05/validation.md`](../phase_05/validation.md).

## Research interpretation
The evaluator is an internal synthetic fixture. PPO/MAPPO training, external benchmark results and statistical claims are not asserted by these tests. Promotion is blocked unless a governance token is configured and held-out evidence clears the configured threshold. A tested software mechanism is not evidence of a general intelligence improvement.
