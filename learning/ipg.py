"""Independent policy-gradient baseline in a repeated cooperative MARL game.

This intentionally tiny environment is a training smoke benchmark, not a
replacement for PettingZoo, SMAC, or a civilization-scale experiment. Each
agent learns a separate stochastic policy from shared team reward using a
REINFORCE update and a moving reward baseline.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import random
import statistics
from typing import Iterable


@dataclass(frozen=True)
class CoordinationGame:
    """Two-player common-payoff matrix game.

    ``payoff_action_0`` is the reward for both agents selecting action 0,
    ``payoff_action_1`` is the reward for both selecting action 1, and
    ``payoff_mismatch`` is the reward when they disagree.
    """

    payoff_action_0: float = 1.0
    payoff_action_1: float = 2.0
    payoff_mismatch: float = 0.0

    def __post_init__(self) -> None:
        values = (self.payoff_action_0, self.payoff_action_1, self.payoff_mismatch)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Game payoffs must be finite")

    def reward(self, actions: tuple[int, int]) -> float:
        if len(actions) != 2 or any(action not in (0, 1) for action in actions):
            raise ValueError("CoordinationGame requires two binary actions")
        if actions == (0, 0):
            return self.payoff_action_0
        if actions == (1, 1):
            return self.payoff_action_1
        return self.payoff_mismatch


@dataclass
class IPGPolicy:
    """A tabular two-action stochastic actor represented by trainable logits."""

    logits: list[float]
    reward_baseline: float = 0.0

    @classmethod
    def seeded(cls, seed: int, init_scale: float = 0.05) -> "IPGPolicy":
        rng = random.Random(seed)
        return cls([rng.uniform(-init_scale, init_scale) for _ in range(2)])

    def probabilities(self) -> tuple[float, float]:
        peak = max(self.logits)
        weights = [math.exp(value - peak) for value in self.logits]
        total = sum(weights)
        return weights[0] / total, weights[1] / total

    def act(self, rng: random.Random) -> tuple[int, tuple[float, float]]:
        probs = self.probabilities()
        action = 0 if rng.random() < probs[0] else 1
        return action, probs

    def update(
        self,
        action: int,
        probs: tuple[float, float],
        reward: float,
        *,
        learning_rate: float,
        baseline_rate: float,
    ) -> None:
        advantage = reward - self.reward_baseline
        for index, probability in enumerate(probs):
            score = (1.0 if action == index else 0.0) - probability
            self.logits[index] += learning_rate * advantage * score
        self.reward_baseline += baseline_rate * advantage


@dataclass(frozen=True)
class EvaluationMetrics:
    episodes: int
    mean_reward: float
    standard_error: float
    ci95_low: float
    ci95_high: float
    coordination_rate: float
    optimal_convention_rate: float
    action_1_rate_agent_0: float
    action_1_rate_agent_1: float


@dataclass(frozen=True)
class TrainingResult:
    algorithm: str
    seed: int
    training_episodes: int
    policies: tuple[IPGPolicy, IPGPolicy]
    training_mean_reward_first_quarter: float
    training_mean_reward_last_quarter: float

    def policy_probabilities(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return self.policies[0].probabilities(), self.policies[1].probabilities()


def train_ipg(
    seed: int,
    *,
    training_episodes: int = 20_000,
    learning_rate: float = 0.03,
    baseline_rate: float = 0.02,
    game: CoordinationGame | None = None,
) -> TrainingResult:
    """Train two independent actors on a common-payoff matrix game."""

    if training_episodes < 4:
        raise ValueError("Training requires at least four episodes")
    if learning_rate <= 0 or not math.isfinite(learning_rate):
        raise ValueError("learning_rate must be finite and positive")
    if not 0 < baseline_rate <= 1:
        raise ValueError("baseline_rate must be in (0, 1]")
    game = game or CoordinationGame()
    policies = (IPGPolicy.seeded(seed + 1), IPGPolicy.seeded(seed + 2))
    rng = random.Random(seed ^ 0x5A17C9E3)
    rewards: list[float] = []

    for _ in range(training_episodes):
        sampled = tuple(policy.act(rng) for policy in policies)
        actions = (sampled[0][0], sampled[1][0])
        reward = game.reward(actions)
        rewards.append(reward)
        for index, policy in enumerate(policies):
            policy.update(
                actions[index],
                sampled[index][1],
                reward,
                learning_rate=learning_rate,
                baseline_rate=baseline_rate,
            )

    quarter = max(1, training_episodes // 4)
    return TrainingResult(
        algorithm="independent_policy_gradient_reinforce",
        seed=seed,
        training_episodes=training_episodes,
        policies=policies,
        training_mean_reward_first_quarter=statistics.fmean(rewards[:quarter]),
        training_mean_reward_last_quarter=statistics.fmean(rewards[-quarter:]),
    )


def evaluate_ipg(
    policies: tuple[IPGPolicy, IPGPolicy],
    episode_seeds: Iterable[int],
    *,
    game: CoordinationGame | None = None,
) -> EvaluationMetrics:
    """Evaluate frozen policies using only the supplied held-out episode seeds."""

    seeds = tuple(episode_seeds)
    if not seeds:
        raise ValueError("Evaluation requires at least one episode seed")
    if len(set(seeds)) != len(seeds):
        raise ValueError("Evaluation seeds must be unique")
    game = game or CoordinationGame()
    rewards: list[float] = []
    coordinated = 0
    optimal = 0
    action_1 = [0, 0]
    for seed in seeds:
        rng = random.Random(seed)
        actions = tuple(policy.act(rng)[0] for policy in policies)
        reward = game.reward(actions)
        rewards.append(reward)
        coordinated += int(actions[0] == actions[1])
        optimal += int(actions == (1, 1))
        action_1[0] += int(actions[0] == 1)
        action_1[1] += int(actions[1] == 1)

    mean = statistics.fmean(rewards)
    if len(rewards) > 1:
        standard_error = statistics.stdev(rewards) / math.sqrt(len(rewards))
    else:
        standard_error = 0.0
    margin = 1.96 * standard_error
    count = len(rewards)
    return EvaluationMetrics(
        episodes=count,
        mean_reward=mean,
        standard_error=standard_error,
        ci95_low=mean - margin,
        ci95_high=mean + margin,
        coordination_rate=coordinated / count,
        optimal_convention_rate=optimal / count,
        action_1_rate_agent_0=action_1[0] / count,
        action_1_rate_agent_1=action_1[1] / count,
    )


def _mean_ci(values: list[float]) -> dict[str, float]:
    mean = statistics.fmean(values)
    standard_error = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
    margin = 1.96 * standard_error
    return {"mean": mean, "standard_error": standard_error, "ci95_low": mean - margin, "ci95_high": mean + margin}


def run_coordination_experiment(
    *,
    training_seeds: Iterable[int] = (11, 23, 37, 41, 53),
    training_episodes: int = 20_000,
    evaluation_episodes: int = 2_000,
    heldout_seed_start: int = 1_000_000,
    game: CoordinationGame | None = None,
) -> dict:
    """Run matched random-vs-trained evaluation on disjoint deterministic seeds.

    The returned interval summarizes independent training seeds. Per-policy
    intervals in each seed's detail summarize held-out evaluation episodes.
    They are descriptive intervals, not a substitute for a pre-registered
    large-sample confirmatory analysis.
    """

    seeds = tuple(training_seeds)
    if len(seeds) < 2 or len(set(seeds)) != len(seeds):
        raise ValueError("Use at least two unique training seeds")
    if evaluation_episodes < 2:
        raise ValueError("Use at least two held-out evaluation episodes")
    if heldout_seed_start < 0:
        raise ValueError("heldout_seed_start must be non-negative")
    game = game or CoordinationGame()
    details = []
    trained_means: list[float] = []
    random_means: list[float] = []
    deltas: list[float] = []
    for run_index, seed in enumerate(seeds):
        heldout = tuple(
            heldout_seed_start + run_index * evaluation_episodes + episode
            for episode in range(evaluation_episodes)
        )
        trained = train_ipg(seed, training_episodes=training_episodes, game=game)
        random_policies = (IPGPolicy([0.0, 0.0]), IPGPolicy([0.0, 0.0]))
        trained_metrics = evaluate_ipg(trained.policies, heldout, game=game)
        random_metrics = evaluate_ipg(random_policies, heldout, game=game)
        delta = trained_metrics.mean_reward - random_metrics.mean_reward
        trained_means.append(trained_metrics.mean_reward)
        random_means.append(random_metrics.mean_reward)
        deltas.append(delta)
        details.append(
            {
                "training_seed": seed,
                "heldout_seed_range": [heldout[0], heldout[-1]],
                "training_episodes": training_episodes,
                "training_mean_reward_first_quarter": trained.training_mean_reward_first_quarter,
                "training_mean_reward_last_quarter": trained.training_mean_reward_last_quarter,
                "agent_action_probabilities": [list(pair) for pair in trained.policy_probabilities()],
                "random_baseline": asdict(random_metrics),
                "trained": asdict(trained_metrics),
                "paired_mean_reward_delta": delta,
            }
        )

    return {
        "schema_version": "gaia-marl-eval-1.0",
        "experiment": "two_agent_common_payoff_coordination",
        "algorithm": "independent_policy_gradient_reinforce",
        "policy_architecture": "independent tabular categorical actors; moving-reward baseline",
        "environment": asdict(game),
        "training_seeds": list(seeds),
        "training_episodes_per_seed": training_episodes,
        "evaluation_episodes_per_seed": evaluation_episodes,
        "heldout_seed_start": heldout_seed_start,
        "training_and_evaluation_rngs_disjoint": True,
        "random_baseline": _mean_ci(random_means),
        "trained": _mean_ci(trained_means),
        "paired_delta": _mean_ci(deltas),
        "runs": details,
        "interpretation": (
            "Trained result for this stationary synthetic matrix game only. "
            "It does not establish generalization to an unseen environment or "
            "performance on an external MARL benchmark."
        ),
    }
