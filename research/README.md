# GAIA research experiment registry

`ExperimentRegistry` records preregistered experiment manifests, immutable result rows, and append-only execution events. It is the reproducibility ledger proposed in GAIA's post-Phase-5 research plan; the existing evolutionary `Experiment` model remains specialized for candidate evaluation.

## Preregister before running

Every manifest pins versions for the agent, provider, prompt, memory, environment, evolution strategy, dataset, and evaluation harness. It also freezes exact dataset revisions, training and held-out seeds, a hard resource budget, parameters, metric definitions, comparison groups, and hypotheses. Canonical JSON serialization produces a SHA-256 digest for the full manifest. Changing a scientific setting requires a new experiment ID and digest.

```python
from research import ExperimentBudget, ExperimentManifest, ExperimentRegistry

registry = ExperimentRegistry(".gaia/research-fixture.db")
manifest = ExperimentManifest(
    title="Memory ablation on cooperative resource tasks",
    research_question="Does persistent memory improve held-out group reward?",
    component_versions={
        "agent": "git:abc123", "provider": "local-policy-v1", "prompt": "none-v1",
        "memory": "on-v1", "environment": "resource-world-v1", "evolution": "fixed-v1",
        "dataset": "resource-worlds-2026-12", "harness": "gaia-benchmark-v1",
    },
    dataset_revisions={"resource-worlds": "sha256:dataset-manifest-digest"},
    seeds=(1, 2, 3, 4),
    held_out_seeds=(101, 102),
    budget=ExperimentBudget(
        max_episodes=400, max_steps_per_episode=200, max_model_calls=0,
        wall_clock_seconds=1800, compute_budget_usd=0,
    ),
    parameters={"population": 8, "memory_enabled": True},
    metric_definitions={"group_reward": "mean total reward per episode across all agents"},
    comparison_groups=("independent", "memory_social"),
    preregistered_hypotheses=("memory_social improves held-out group_reward",),
)
registered = registry.create(manifest)
print(registered.config_digest)
```

Results must match the manifest digest, preregistered group, seed split, and metric names. A test result must use a held-out seed. Results and execution events are append-only and reject a reused identifier with changed content.

## Storage and isolation

Passing an explicit SQLite path creates an isolated registry, suitable for tests and self-contained research runs. Without a path, the registry uses `GAIA_RESEARCH_DB_PATH` (default `.gaia/research.db`) and GAIA's tenant-aware SQLite path mapping. It creates its schema automatically, enables WAL, and configures a bounded SQLite busy timeout.

This first registry implementation uses SQLite only. The records are tenant-scoped and append-only at the service boundary, but filesystem/database administrators can still alter rows directly. Production deployments should use access-controlled immutable backups, migrations, and externally retained signed result exports before treating it as an audit-grade ledger. Dataset files and model artifacts are referenced by immutable revisions/URIs; this registry does not copy or validate external artifacts.
