# GAIA autonomous learning starter

`learning.ipg` is a deterministic, dependency-free Independent Policy Gradient
(REINFORCE) baseline for two independently parameterized actors sharing a team
reward in a repeated common-payoff coordination game. It learns a convention
that maximizes the payoff of this simple environment. It is genuine policy
training, but it is not PPO/MAPPO, not an adapter to the civilization engine,
and not evidence of generalization outside this matrix game.

Run the reference experiment from the repository root:

```powershell
python -c "import json; from learning.ipg import run_coordination_experiment; print(json.dumps(run_coordination_experiment(), indent=2))"
```

Training and held-out evaluation use separate deterministic seed ranges. The
result includes independent training-seed runs, matched uniform-random
comparisons, per-episode descriptive intervals, and the paired reward delta.
The first generated reference result is stored in
`evaluation/results/ipg_coordination_reference.json`; regenerate it with the
same defaults to reproduce the measurements. This baseline is a smoke study,
not a confirmatory scientific result: the task is stationary and deliberately
small, held-out evaluation changes only the RNG seeds, and confidence intervals
are descriptive.

## Factuality benchmark harness

`evaluation.claim_verification` loads GAIA-normalized JSONL cases with explicit dataset
version, split, source URL, license and SHA-256 provenance. It reports normalized
label accuracy, macro-F1 and evidence-ID precision/recall. A FEVER v1 JSONL
adapter also preserves alternative evidence sets and computes the label-plus-
complete-evidence strict score. It does not fetch datasets or make model
predictions. Use the upstream scorer for leaderboard submissions; the generic
metrics are not official scoring rules for HaluEval or FActScore.

Useful external benchmark starting points are the original [FEVER paper](https://aclanthology.org/N18-1074/),
[HaluEval paper](https://aclanthology.org/2023.emnlp-main.397/) and
[FActScore paper](https://aclanthology.org/2023.emnlp-main.741/). FEVER has
documented annotation-only shortcut concerns; use evidence-aware official
scoring and complementary datasets, not claim-label accuracy alone. No external
benchmark dataset is bundled or scored by this starter.
