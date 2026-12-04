# Post Phase 5 research and operations results

These are implementation-stage measurements, not independent scientific claims. Artifacts preserve the task definition, seeds, pinned source revision or local harness details, and observed metrics. External datasets remain outside the repository.

## Learned multi-agent result

`evaluation/results/ipg_coordination_reference.json` records Independent Policy Gradient (REINFORCE) training for two agents in a repeated stationary common-payoff coordination matrix game. Five training seeds each used 20,000 episodes and were evaluated on 2,000 separate seeded episodes against a matched uniform-random policy.

| Metric | Observed |
|---|---:|
| Trained mean reward | 1.9988 (descriptive 95% interval 1.9974–2.0002) |
| Random mean reward | 0.7605 (0.7390–0.7820) |
| Paired mean reward improvement | 1.2383 (1.2162–1.2604) |
| Trained optimal-convention rate | 99.9% across runs |

This demonstrates learning on the declared toy matrix game only. It is not PPO/MAPPO, a PettingZoo benchmark, a civilization-engine integration, a held-out-environment transfer result, or evidence of broad multi-agent capability. The artifact was generated as an engineering baseline and was not preregistered before execution.

## External factuality benchmark

The HaluEval adapter ran all three official paired-response tasks at the pinned upstream commit `b7253db3cdaa0ab2c382f92b26b390109174f77e`. Each task contains 10,000 examples. The untrained baseline chooses the response with lower content-token overlap against the provided context; ties receive half credit. Bootstrap intervals are percentile intervals over examples using seed 2026.

| HaluEval task | Pairwise accuracy | 95% bootstrap interval | Ties |
|---|---:|---:|---:|
| QA | 82.41% | 81.81–82.99% | 2,045 |
| Dialogue | 50.88% | 49.97–51.76% | 1,298 |
| Summarization | 78.57% | 77.80–79.34% | 40 |

Per-task machine-readable results are in `evaluation/results/halueval_*_baseline.json`; the external data files are intentionally excluded. The dialogue result is near chance, while QA and summarization show that this lexical signal often separates the benchmark's constructed pairs. These scores assess recognition within paired published examples. They do not measure GAIA-generated answers, open-domain truth, calibration, citation correctness, or a general factuality capability. HaluEval is one benchmark family, not three independent datasets.

## Local scale measurements

`evaluation/results/local_scale_2026-12-05.json` measures one local SQLite world tick for populations from 10 to 1,000. Timing includes the normal serialized world state and event log writes while Python allocation tracing is enabled. One run per population is useful for operating-envelope discovery but is not a stable latency SLO estimate.

| Agents | Tick latency | Agent actions/second | Python traced heap peak |
|---:|---:|---:|---:|
| 10 | 0.051 s | 194.6 | 0.26 MB |
| 100 | 0.520 s | 192.4 | 1.74 MB |
| 500 | 6.103 s | 81.9 | 8.39 MB |
| 1,000 | 22.191 s | 45.1 | 16.78 MB |

During profiling, resolution events were changed to batch into the world-state/tick-resolution transaction. A comparable one-tick run improved from 11.507 s to 6.103 s at 500 agents, and from 33.014 s to 22.191 s at 1,000. The current local implementation remains write/serialization-bound at larger populations; 1,000 agents per world is not a real-time operating point. The results are single-process SQLite measurements, not multi-node throughput, PostgreSQL, concurrent tenants, or production load evidence. Traced Python heap excludes database page cache and native allocations.

## Disaster recovery and multi-region

`evaluation/results/local_recovery_drill.json` records a local SQLite backup/restore drill using a two-row fixture. The backup passed SQLite integrity validation and the restored SHA-256 matched the backup. Observed backup time was 5.6 ms; restore plus verification was 6.9 ms. The 7.4 ms RPO figure is only an observed-write-timestamp proxy, not an application transaction guarantee. The PG dump/restore wrappers and active/standby runbook are in `operations/`.

No cloud region pair, credentials, or managed database target were configured. Therefore no real multi-region replication, failover/failback, regional RPO/RTO, disaster scenario, or cloud IAM drill is claimed. CI run [47403776132](https://github.com/TEKURU-ZENO/GAIA/actions/runs/47403776132) passed on Python 3.12: 92 tests passed; PostgreSQL tenant schemas were isolated; and the two-process PostgreSQL tick drill completed exactly one tick-resolution row and one `tick.completed` event. One contender observed the active lease and was rejected; its retry replayed tick 1. This proves the tested PostgreSQL local race path, not multi-region failover.

## Reliability changes made alongside measurements

- World tick resolution events are buffered and committed with the corresponding world state and tick-resolution result.
- Simulation database connections close when their context exits, preventing leaked SQLite/PostgreSQL connections.
- A CI PostgreSQL cross-process race drill was added; thread-only tests do not substitute for it.
- The experiment registry, pinned benchmark adapters and operating runbooks are included in the wheel package configuration.

## Remaining evidence required

- Retain the linked CI run alongside future changes; add failure injection for database restart, lease takeover, and worker termination.
- Validate PostgreSQL backup/restore against a real isolated database and conduct failure-injected queue/worker recovery.
- Provision a named cloud region pair before claiming distributed failover, replication, IAM isolation or disaster RPO/RTO.
- Profile and optimize larger-world persistence; repeat measurements without tracing, across repeated runs, and with concurrent worlds/tenants before setting operating limits.
- Run independent benchmark suites (for example FEVER with evidence retrieval and official scoring) and evaluate GAIA-produced claims under blinded, human-audited datasets.
- Extend learning to a multi-agent benchmark with distinct held-out environment configurations, social/memory ablations, and a preregistered multi-seed protocol.
