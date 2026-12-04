"""Small reproducible IPPO/MAPPO PPO trainer for MPE2 Simple Spread."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import copy
import math
from typing import Any

import numpy as np
import torch
from torch import nn
from torch.distributions import Categorical

from .mpe2_adapter import (
    GLOBAL_STATE_SIZE,
    OBSERVATION_SIZE,
    EpisodeSummary,
    fixed_observation,
    global_state,
    make_simple_spread,
)


@dataclass(frozen=True)
class PPOConfig:
    algorithm: str
    learning_rate: float = 3e-4
    entropy_coefficient: float = 0.01
    episodes: int = 300
    gamma: float = 0.99
    gae_lambda: float = 0.95
    clip_ratio: float = 0.2
    update_epochs: int = 4
    rollout_episodes: int = 10
    hidden_size: int = 64


class _MLP(nn.Module):
    def __init__(self, inputs: int, outputs: int, hidden: int):
        super().__init__()
        self.network = nn.Sequential(
            nn.Linear(inputs, hidden),
            nn.Tanh(),
            nn.Linear(hidden, hidden),
            nn.Tanh(),
            nn.Linear(hidden, outputs),
        )

    def forward(self, value: torch.Tensor) -> torch.Tensor:
        return self.network(value)


@dataclass
class PPOCheckpoint:
    algorithm: str
    actor: dict[str, torch.Tensor]
    critic: dict[str, torch.Tensor]
    config: PPOConfig
    training_return_curve: list[float]
    environment_steps: int

    def clone(self) -> "PPOCheckpoint":
        return PPOCheckpoint(
            algorithm=self.algorithm,
            actor=copy.deepcopy(self.actor),
            critic=copy.deepcopy(self.critic),
            config=self.config,
            training_return_curve=list(self.training_return_curve),
            environment_steps=self.environment_steps,
        )


def _actor_dimensions(algorithm: str) -> tuple[int, bool, bool]:
    if algorithm == "ippo":
        return OBSERVATION_SIZE, False, False
    if algorithm == "mappo":
        return OBSERVATION_SIZE * 2, True, True
    raise ValueError("algorithm must be 'ippo' or 'mappo'")


def _features(raw: np.ndarray, previous: np.ndarray, agent_count: int, *, social: bool, memory: bool) -> np.ndarray:
    current = fixed_observation(raw, agent_count, social=social)
    return np.concatenate((current, previous)) if memory else current


def _compute_gae(rewards: list[float], values: list[float], gamma: float, lam: float) -> tuple[list[float], list[float]]:
    advantages = [0.0] * len(rewards)
    carry = 0.0
    next_value = 0.0
    for index in reversed(range(len(rewards))):
        delta = rewards[index] + gamma * next_value - values[index]
        carry = delta + gamma * lam * carry
        advantages[index] = carry
        next_value = values[index]
    returns = [advantage + value for advantage, value in zip(advantages, values)]
    return advantages, returns


def train_ppo(
    seed: int,
    config: PPOConfig,
    *,
    initial_checkpoint: PPOCheckpoint | None = None,
) -> PPOCheckpoint:
    """Train a shared-parameter IPPO or MAPPO actor on N=3 Simple Spread."""
    if config.episodes < 1 or config.rollout_episodes < 1 or config.update_epochs < 1:
        raise ValueError("PPO episode and update counts must be positive")
    if not math.isfinite(config.learning_rate) or config.learning_rate <= 0:
        raise ValueError("learning_rate must be finite and positive")
    if config.algorithm not in {"ippo", "mappo"}:
        raise ValueError("algorithm must be ippo or mappo")

    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(1)
    actor_size, actor_social, actor_memory = _actor_dimensions(config.algorithm)
    actor = _MLP(actor_size, 5, config.hidden_size).cpu()
    critic_size = GLOBAL_STATE_SIZE if config.algorithm == "mappo" else OBSERVATION_SIZE
    critic = _MLP(critic_size, 1, config.hidden_size).cpu()
    if initial_checkpoint is not None:
        actor.load_state_dict(initial_checkpoint.actor)
        critic.load_state_dict(initial_checkpoint.critic)
    actor_optimizer = torch.optim.Adam(actor.parameters(), lr=config.learning_rate)
    critic_optimizer = torch.optim.Adam(critic.parameters(), lr=config.learning_rate)

    env = make_simple_spread(3)
    curve: list[float] = []
    env_steps = 0
    actor_batch: list[np.ndarray] = []
    action_batch: list[int] = []
    log_prob_batch: list[float] = []
    advantage_batch: list[float] = []
    critic_batch: list[np.ndarray] = []
    return_batch: list[float] = []

    def update() -> None:
        if not actor_batch:
            return
        states = torch.as_tensor(np.asarray(actor_batch), dtype=torch.float32)
        actions = torch.as_tensor(action_batch, dtype=torch.int64)
        old_log_probs = torch.as_tensor(log_prob_batch, dtype=torch.float32)
        advantages = torch.as_tensor(advantage_batch, dtype=torch.float32)
        if advantages.numel() > 1:
            advantages = (advantages - advantages.mean()) / (advantages.std(unbiased=False) + 1e-8)
        critic_states = torch.as_tensor(np.asarray(critic_batch), dtype=torch.float32)
        returns = torch.as_tensor(return_batch, dtype=torch.float32)
        for _ in range(config.update_epochs):
            distribution = Categorical(logits=actor(states))
            new_log_probs = distribution.log_prob(actions)
            ratio = torch.exp(new_log_probs - old_log_probs)
            unclipped = ratio * advantages
            clipped = torch.clamp(ratio, 1 - config.clip_ratio, 1 + config.clip_ratio) * advantages
            actor_loss = -torch.minimum(unclipped, clipped).mean() - config.entropy_coefficient * distribution.entropy().mean()
            actor_optimizer.zero_grad(set_to_none=True)
            actor_loss.backward()
            nn.utils.clip_grad_norm_(actor.parameters(), 0.5)
            actor_optimizer.step()

            value = critic(critic_states).squeeze(-1)
            critic_loss = 0.5 * torch.square(value - returns).mean()
            critic_optimizer.zero_grad(set_to_none=True)
            critic_loss.backward()
            nn.utils.clip_grad_norm_(critic.parameters(), 0.5)
            critic_optimizer.step()
        actor_batch.clear()
        action_batch.clear()
        log_prob_batch.clear()
        advantage_batch.clear()
        critic_batch.clear()
        return_batch.clear()

    try:
        for episode in range(config.episodes):
            episode_seed = seed * 1_000_000 + episode
            observations, _ = env.reset(seed=episode_seed)
            agents = sorted(env.agents)
            previous = {agent: np.zeros(OBSERVATION_SIZE, dtype=np.float32) for agent in agents}
            episode_actor_states: dict[str, list[np.ndarray]] = {agent: [] for agent in agents}
            episode_critic_states: list[np.ndarray] = []
            episode_actions: dict[str, list[int]] = {agent: [] for agent in agents}
            episode_log_probs: dict[str, list[float]] = {agent: [] for agent in agents}
            episode_values: dict[str, list[float]] = {agent: [] for agent in agents}
            episode_rewards: dict[str, list[float]] = {agent: [] for agent in agents}
            episode_total = 0.0
            while env.agents:
                current_actor_states = {
                    agent: _features(
                        observations[agent],
                        previous[agent],
                        len(agents),
                        social=actor_social,
                        memory=actor_memory,
                    )
                    for agent in agents
                }
                team_state = global_state(observations, len(agents))
                with torch.no_grad():
                    actions: dict[str, int] = {}
                    values: dict[str, float] = {}
                    log_probs: dict[str, float] = {}
                    for agent in agents:
                        obs_tensor = torch.as_tensor(current_actor_states[agent], dtype=torch.float32)
                        distribution = Categorical(logits=actor(obs_tensor))
                        action = distribution.sample()
                        actions[agent] = int(action.item())
                        log_probs[agent] = float(distribution.log_prob(action).item())
                        if config.algorithm == "mappo":
                            critic_state = team_state
                        else:
                            critic_state = fixed_observation(observations[agent], len(agents), social=False)
                        values[agent] = float(critic(torch.as_tensor(critic_state, dtype=torch.float32)).item())
                observations, rewards, terminations, truncations, infos = env.step(actions)
                team_reward = float(np.mean(list(rewards.values())))
                episode_total += team_reward
                episode_critic_states.append(team_state if config.algorithm == "mappo" else np.zeros(0, dtype=np.float32))
                for agent in agents:
                    episode_actor_states[agent].append(current_actor_states[agent])
                    episode_actions[agent].append(actions[agent])
                    episode_log_probs[agent].append(log_probs[agent])
                    episode_values[agent].append(values[agent])
                    episode_rewards[agent].append(float(rewards[agent]))
                    previous[agent] = fixed_observation(
                        observations.get(agent, np.zeros(6 * len(agents), dtype=np.float32)),
                        len(agents),
                        social=actor_social,
                    )
                env_steps += 1
                if not env.agents:
                    break
            curve.append(episode_total)
            for agent in agents:
                advantages, returns = _compute_gae(
                    episode_rewards[agent], episode_values[agent], config.gamma, config.gae_lambda
                )
                actor_batch.extend(episode_actor_states[agent])
                action_batch.extend(episode_actions[agent])
                log_prob_batch.extend(episode_log_probs[agent])
                advantage_batch.extend(advantages)
                return_batch.extend(returns)
                if config.algorithm == "mappo":
                    critic_batch.extend(episode_critic_states)
                else:
                    critic_batch.extend(episode_actor_states[agent])
            if (episode + 1) % config.rollout_episodes == 0 or episode + 1 == config.episodes:
                update()
        return PPOCheckpoint(
            algorithm=config.algorithm,
            actor=copy.deepcopy(actor.state_dict()),
            critic=copy.deepcopy(critic.state_dict()),
            config=config,
            training_return_curve=curve,
            environment_steps=env_steps,
        )
    finally:
        env.close()


def evaluate_policy(
    checkpoint: PPOCheckpoint,
    seeds: list[int],
    agent_count: int,
) -> list[EpisodeSummary]:
    algorithm = checkpoint.algorithm
    actor_size, social, memory = _actor_dimensions(algorithm)
    actor = _MLP(actor_size, 5, checkpoint.config.hidden_size).cpu()
    actor.load_state_dict(checkpoint.actor)
    actor.eval()
    env = make_simple_spread(agent_count)
    results: list[EpisodeSummary] = []
    try:
        for seed in seeds:
            observations, _ = env.reset(seed=seed)
            agents = sorted(env.agents)
            previous = {agent: np.zeros(OBSERVATION_SIZE, dtype=np.float32) for agent in agents}
            episode_return = 0.0
            collisions = 0.0
            distances: list[float] = []
            occupied = 0
            steps = 0
            while env.agents:
                actions: dict[str, int] = {}
                with torch.no_grad():
                    for agent in agents:
                        state = _features(
                            observations[agent], previous[agent], agent_count, social=social, memory=memory
                        )
                        actions[agent] = int(torch.argmax(actor(torch.as_tensor(state, dtype=torch.float32))).item())
                observations, rewards, terminations, truncations, infos = env.step(actions)
                episode_return += float(np.mean(list(rewards.values())))
                benchmark = next(iter(infos.values())).get("benchmark_data", (0.0, 0, 0.0, 0))
                collisions += float(benchmark[1])
                distances.append(float(benchmark[2]))
                occupied = int(benchmark[3])
                for agent in agents:
                    previous[agent] = fixed_observation(
                        observations.get(agent, np.zeros(6 * agent_count, dtype=np.float32)),
                        agent_count,
                        social=social,
                    )
                steps += 1
                if not env.agents:
                    break
            results.append(
                EpisodeSummary(
                    mean_team_return=episode_return,
                    mean_step_return=episode_return / max(steps, 1),
                    coverage_fraction=occupied / agent_count,
                    collision_count=collisions,
                    mean_landmark_distance=float(np.mean(distances)) if distances else 0.0,
                    steps=steps,
                )
            )
        return results
    finally:
        env.close()


def checkpoint_digest(checkpoint: PPOCheckpoint) -> str:
    import hashlib

    digest = hashlib.sha256()
    digest.update(checkpoint.algorithm.encode())
    for state in (checkpoint.actor, checkpoint.critic):
        for key in sorted(state):
            digest.update(key.encode())
            digest.update(state[key].detach().cpu().numpy().tobytes())
    return digest.hexdigest()
