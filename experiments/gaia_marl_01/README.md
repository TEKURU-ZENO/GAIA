# GAIA-MARL-01

This experiment evaluates six controls on the external MPE2 `simple_spread_v3`
cooperative particle task. The frozen protocol is
[`research/preregistrations/gaia_marl_01.yaml`](../../research/preregistrations/gaia_marl_01.yaml).
It separates five training seeds, ten validation seeds and twenty held-out
test seeds. The primary outcome is team return when the population changes
from three training agents to four test agents.

| Group | Policy | Capability ablation |
|---|---|---|
| A | Independent uniform random actions | No memory, social information, learning or evolution |
| B | Greedy landmark policy with sticky episode-local target | Memory mechanism only |
| C | Greedy distinct-target assignment with sticky targets | Memory plus centralized social-state assignment |
| D | Shared-parameter IPPO | Learned independent policy; teammate state masked |
| E | Shared-parameter MAPPO | Centralized critic, teammate observations and one-step actor observation memory |
| F | MAPPO plus governed hyperparameter search | Validation-selected learning-rate/entropy mutations across three generations |

Groups B and C are explicit mechanism baselines. They do not call GAIA's
production memory service or establish emergent social intelligence. Group F
is hyperparameter evolution, not open-ended policy-genome evolution. All groups
run in the same scenario and on the same held-out episode seeds.

## Reproduction

Use Python 3.12 or newer, install the pinned MPE2 benchmark and PyTorch CPU
support, then execute from the repository root:

```powershell
python -m pip install -e ".[marl-training]"
python experiments/gaia_marl_01/run_study.py --code-revision <git-commit-sha>
```

The default run trains 135 episodes per seed for IPPO and MAPPO, and 3 × 3 × 15
episodes per seed for the evolutionary arm. It evaluates 1,200 paired episodes.
The registry manifest is created before training. Raw episode rows and failure
records go to `evaluation/results/gaia_marl_01.json`; final checkpoints are
stored beside it in `gaia_marl_01_checkpoints/`. The append-only ledger lives
under `.gaia/`. A smoke run may reduce evaluation seeds, but it is a different
manifest and cannot replace the full preregistered result.

The primary analysis uses a hierarchical paired bootstrap (training seed, then
test seed), percentile 95% intervals, and Holm-adjusted sign-flip tests across
the six predeclared N=4 comparisons. N=3 comparisons are secondary. Failed
runs stay in the raw artifact and registry with the failure reason; an
incomplete pairing receives no inferential estimate.

This study examines population-size generalization within one cooperative
benchmark scenario. It does not test unfamiliar game mechanics, language
communication, partner adaptation, external factuality, or broad autonomous
intelligence. It is independent of GAIA's synthetic civilization simulator.
