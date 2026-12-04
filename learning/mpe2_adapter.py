"""Pinned MPE2/PettingZoo-compatible environment adapter used by GAIA studies."""

from __future__ import annotations

from dataclasses import dataclass
import importlib.metadata
from typing import Any

import numpy as np


MPE2_VERSION = "1.1.1"
ENVIRONMENT_VERSION = "simple_spread_v3"
MAX_AGENTS = 4
OBSERVATION_SIZE = 6 * MAX_AGENTS
GLOBAL_STATE_SIZE = MAX_AGENTS * OBSERVATION_SIZE


def dependency_versions() -> dict[str, str]:
    return {
        "mpe2": importlib.metadata.version("mpe2"),
        "pettingzoo": importlib.metadata.version("pettingzoo"),
        "gymnasium": importlib.metadata.version("gymnasium"),
        "numpy": np.__version__,
    }


def make_simple_spread(agent_count: int, seed: int | None = None):
    if agent_count not in (3, 4):
        raise ValueError("The preregistered study supports three or four agents")
    if dependency_versions()["mpe2"] != MPE2_VERSION:
        raise RuntimeError(f"Expected pinned MPE2 {MPE2_VERSION}")
    from mpe2 import simple_spread_v3

    env = simple_spread_v3.parallel_env(
        N=agent_count,
        local_ratio=0.0,
        max_cycles=25,
        continuous_actions=False,
        render_mode=None,
        dynamic_rescaling=False,
        benchmark_data=True,
        curriculum=False,
        terminate_on_success=False,
    )
    if seed is not None:
        env.reset(seed=seed)
    return env


def fixed_observation(observation: np.ndarray, agent_count: int, *, social: bool) -> np.ndarray:
    """Pad N=3/4 observations to one shape; optionally mask teammate state."""
    raw = np.asarray(observation, dtype=np.float32)
    expected = 6 * agent_count
    if raw.shape != (expected,):
        raise ValueError(f"Expected simple_spread observation length {expected}, got {raw.shape}")
    fixed = np.zeros(OBSERVATION_SIZE, dtype=np.float32)
    fixed[:expected] = raw
    if not social:
        landmark_end = 4 + 2 * agent_count
        fixed[landmark_end:expected] = 0.0
    return fixed


def global_state(observations: dict[str, np.ndarray], agent_count: int) -> np.ndarray:
    state = np.zeros(GLOBAL_STATE_SIZE, dtype=np.float32)
    for index, agent in enumerate(sorted(observations)):
        start = index * OBSERVATION_SIZE
        state[start : start + OBSERVATION_SIZE] = fixed_observation(
            observations[agent], agent_count, social=True
        )
    return state


@dataclass(frozen=True)
class EpisodeSummary:
    mean_team_return: float
    mean_step_return: float
    coverage_fraction: float
    collision_count: float
    mean_landmark_distance: float
    steps: int


def run_random_episode(seed: int, agent_count: int) -> EpisodeSummary:
    rng = np.random.default_rng(seed)
    env = make_simple_spread(agent_count)
    try:
        observations, _ = env.reset(seed=seed)
        step_returns: list[float] = []
        collisions = 0.0
        distances: list[float] = []
        occupied = 0
        steps = 0
        while env.agents:
            actions = {agent: int(rng.integers(0, 5)) for agent in env.agents}
            observations, rewards, terminations, truncations, infos = env.step(actions)
            step_returns.append(float(np.mean(list(rewards.values()))))
            benchmark = next(iter(infos.values())).get("benchmark_data", (0.0, 0, 0.0, 0))
            collisions += float(benchmark[1])
            distances.append(float(benchmark[2]))
            occupied = int(benchmark[3])
            steps += 1
            if not env.agents:
                break
        mean_step = float(np.mean(step_returns)) if step_returns else 0.0
        return EpisodeSummary(
            mean_team_return=float(sum(step_returns)),
            mean_step_return=mean_step,
            coverage_fraction=occupied / agent_count,
            collision_count=collisions,
            mean_landmark_distance=float(np.mean(distances)) if distances else 0.0,
            steps=steps,
        )
    finally:
        env.close()


def _greedy_action(relative_target: np.ndarray) -> int:
    dx, dy = float(relative_target[0]), float(relative_target[1])
    if abs(dx) < 0.08 and abs(dy) < 0.08:
        return 0
    if abs(dx) >= abs(dy):
        return 2 if dx > 0 else 1
    return 4 if dy > 0 else 3


def heuristic_episode(seed: int, agent_count: int, *, social: bool) -> EpisodeSummary:
    """Greedy landmark assignment control; memory is episode-local for B/C."""
    from itertools import permutations

    env = make_simple_spread(agent_count)
    targets: dict[str, int] = {}
    try:
        observations, _ = env.reset(seed=seed)
        step_returns: list[float] = []
        collisions = 0.0
        distances: list[float] = []
        occupied = 0
        steps = 0
        while env.agents:
            agents = sorted(env.agents)
            count = len(agents)
            current_targets: dict[str, int] = {}
            if social:
                anchor = agents[0]
                anchor_obs = np.asarray(observations[anchor], dtype=np.float32)
                anchor_position = anchor_obs[2:4]
                landmark_end = 4 + 2 * agent_count
                landmark_positions = anchor_obs[4:landmark_end].reshape(agent_count, 2) + anchor_position
                agent_positions = [anchor_position]
                teammate_positions = anchor_obs[landmark_end : landmark_end + 2 * (agent_count - 1)].reshape(-1, 2)
                agent_positions.extend(relative + anchor_position for relative in teammate_positions)
                distance_matrix = [
                    [float(np.linalg.norm(position - landmark)) for landmark in landmark_positions]
                    for position in agent_positions
                ]
                assignment = min(
                    permutations(range(agent_count)),
                    key=lambda candidate: sum(distance_matrix[index][target] for index, target in enumerate(candidate)),
                )
                current_targets = dict(zip(agents, assignment))
            actions = {}
            for index, agent in enumerate(agents):
                obs = np.asarray(observations[agent], dtype=np.float32)
                landmark_end = 4 + 2 * agent_count
                relative_landmarks = obs[4:landmark_end].reshape(agent_count, 2)
                if social:
                    target = current_targets[agent]
                    if agent in targets and np.linalg.norm(relative_landmarks[targets[agent]]) < 0.12:
                        target = targets[agent]
                    targets[agent] = target
                else:
                    if agent not in targets or np.linalg.norm(relative_landmarks[targets[agent]]) < 0.12:
                        targets[agent] = int(np.argmin(np.linalg.norm(relative_landmarks, axis=1)))
                    target = targets[agent]
                actions[agent] = _greedy_action(relative_landmarks[target])
            observations, rewards, terminations, truncations, infos = env.step(actions)
            step_returns.append(float(np.mean(list(rewards.values()))))
            benchmark = next(iter(infos.values())).get("benchmark_data", (0.0, 0, 0.0, 0))
            collisions += float(benchmark[1])
            distances.append(float(benchmark[2]))
            occupied = int(benchmark[3])
            steps += 1
            if not env.agents:
                break
        return EpisodeSummary(
            mean_team_return=float(sum(step_returns)),
            mean_step_return=float(np.mean(step_returns)) if step_returns else 0.0,
            coverage_fraction=occupied / agent_count,
            collision_count=collisions,
            mean_landmark_distance=float(np.mean(distances)) if distances else 0.0,
            steps=steps,
        )
    finally:
        env.close()
