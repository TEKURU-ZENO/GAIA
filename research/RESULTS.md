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

No cloud region pair, credentials, or managed database target were configured. Therefore no real multi-region replication, failover/failback, regional RPO/RTO, disaster scenario, or cloud IAM drill is claimed. The original PostgreSQL race/tenant CI run [47403776132](https://github.com/TEKURU-ZENO/GAIA/actions/runs/47403776132) passed. The expanded CI run [47420083135](https://github.com/TEKURU-ZENO/GAIA/actions/runs/47420083135) also passed: hermetic tests, tenant schema smoke, cross-process tick race, worker-death plus database-restart lease recovery, populated PostgreSQL dump/restore into an isolated database, and an MPE2 adapter smoke. The CI run retained a JSON artifact containing both PostgreSQL drill reports. These validate the tested local service and restart paths, not regional failover.

## Reliability changes made alongside measurements

- World tick resolution events are buffered and committed with the corresponding world state and tick-resolution result.
- Simulation database connections close when their context exits, preventing leaked SQLite/PostgreSQL connections.
- CI now injects worker loss and a PostgreSQL restart while a short lease is active, checks takeover and completion fencing, and restores a populated dump into an isolated database.
- The experiment registry, pinned benchmark adapters and operating runbooks are included in the wheel package configuration.

## Preregistered external MARL study: GAIA-MARL-01

The protocol was committed before training and registered at `2026-12-04T20:35:42Z` under experiment ID `a9081a28-a630-4421-bbaa-eae5c88df68e`. The manifest digest is `66513251874a17aa09e23d9cf9ed1523e7757107664bcd93309425f3e04cf6a6`; protocol SHA-256 is `02016e4e4917c4d912347b52ac877292b6716fbe78d76dfda1b76a6a1b5c37ce`. Training code revision: `a2f899dd28d7ac85e3872482801fc2672b888b64`. The selected external target was MPE2 Simple Spread v1.1.1 (MIT), using the PettingZoo parallel API. PettingZoo documents that MPE moved to the maintained MPE2 package and that its API remains compatible ([migration documentation](https://pettingzoo.farama.org/environments/mpe/)). The run used MPE2 1.1.1, PettingZoo 1.28.0, Gymnasium 1.4.0 and NumPy 2.4.2.

Five training seeds produced 15 learned/evolved checkpoints. Held-out evaluation used 20 shared test seeds for both N=3 and N=4; all 1,200 held-out episodes and 450 validation episodes completed with zero failures. The run used 2,025 training episodes (135 per learned arm and seed), 1,650 total evaluation episodes and 126.7 seconds of CPU wall time. Raw rows are in `evaluation/results/gaia_marl_01.json`; checkpoint files and their SHA-256 values are in `evaluation/results/gaia_marl_01_checkpoints/`.

| Group | N=4 mean team return | N=3 mean team return |
|---|---:|---:|
| A — independent random | -56.521 | -52.088 |
| B — sticky-target memory control | -39.339 | -33.605 |
| C — social assignment control | -31.486 | -24.847 |
| D — IPPO | -61.571 | -49.915 |
| E — MAPPO with one-step actor memory | -83.570 | -72.013 |
| F — evolved MAPPO | -64.049 | -53.700 |

The paired N=4 point-estimate deltas (first group minus second) were B−A `+17.181` (95% hierarchical paired bootstrap interval `+14.828` to `+19.509`), C−B `+7.853` (`+5.304` to `+10.517`), D−A `−5.051` (`−11.391` to `+0.444`), E−D `−21.999` (`−41.073` to `−5.471`), E−C `−52.085` (`−67.959` to `−37.898`), and F−E `+19.522` (`+6.795` to `+34.224`). With only five independent training seeds, the preregistered cluster sign-flip/Holm procedure yielded adjusted p-values of `0.361` for all six comparisons. No confirmatory comparison passed the adjusted threshold.

This is a mixed and negative learning result: the two hand-coded memory/social controls had higher return point estimates than the random control, but IPPO did not beat random; this MAPPO setup underperformed both IPPO and the social control; and validation-selected hyperparameter evolution improved over MAPPO by point estimate but did not erase the gap to the fixed controls or meet the adjusted significance gate. These are mechanism baselines, not GAIA production memory integration. The experiment does not support a claim that GAIA has generalized multi-agent intelligence. It is limited to population-size transfer within one cooperative MPE2 scenario and did not evaluate unfamiliar game mechanics, partner adaptation, or language communication.

## Repeated local SQLite scale profile

`evaluation/results/local_scale_repeat_2026-12-05.json` records two fresh-world repeats per population, one tick each, with allocation tracing disabled. Median/p95 tick latency was `0.437/0.452 s` at 100 agents, `3.400/3.523 s` at 500, and `9.784/9.811 s` at 1,000. This reduces tracing overhead and adds a second sample, but two repetitions remain a small profile. It is still serial, single-process SQLite work; it does not establish concurrent-world or PostgreSQL throughput.

## Remaining evidence required

- Profile and optimize larger-world persistence; repeat measurements with more samples and concurrent worlds/tenants before setting operating limits.
- Run FEVER with independent evidence retrieval and official scoring; GAIA-generated claims still need a funded/approved provider, retrieved external evidence, and a blinded human-audited reference set.
- Improve PPO/MAPPO and test on additional mechanics/partners: the preregistered MPE2 run did not establish a learned-policy advantage.
- Provision a named active/standby regional database pair to test replication lag, writer fencing, failover and failback; this workspace has no cloud account or region credentials.
