"""Execute the frozen GAIA-MARL-01 MPE2 study and persist its raw outcomes."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import time
from uuid import uuid4

import numpy as np
import torch

from learning.mpe2_adapter import dependency_versions, heuristic_episode, run_random_episode
from learning.mpe2_ppo import PPOConfig, PPOCheckpoint, checkpoint_digest, evaluate_policy, train_ppo
from research.contracts import (
    DatasetRecord,
    EnvironmentIdentity,
    EpisodeMetric,
    ExperimentBudget,
    ExperimentEvent,
    ExperimentManifest,
    ExperimentResult,
    environment_config_digest,
)
from research.registry import ExperimentRegistry


ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "research" / "preregistrations" / "gaia_marl_01.yaml"
DEFAULT_OUTPUT = ROOT / "evaluation" / "results" / "gaia_marl_01.json"
GROUPS = {
    "A": "independent-random",
    "B": "memory-only-greedy",
    "C": "memory-social-greedy",
    "D": "ippo-independent",
    "E": "mappo-memory-social",
    "F": "gaia-evolved-mappo",
}
TRAIN_SEEDS = (11, 23, 37, 41, 53)
VALIDATION_SEEDS = tuple(range(80_000, 80_010))
TEST_SEEDS = tuple(range(100_000, 100_020))
METRIC_DEFINITIONS = {
    "mean_team_return": "Sum over episode steps of mean per-agent environment reward.",
    "mean_step_return": "Mean team reward per environment step.",
    "coverage_fraction": "Fraction of landmarks occupied at episode termination.",
    "collision_count": "Sum of benchmark-reported agent collisions over the episode.",
    "mean_landmark_distance": "Mean benchmark-reported minimum landmark distance over steps.",
    "episode_steps": "Number of parallel environment steps before termination/truncation.",
    "training_episodes": "Number of environment episodes used to train a checkpoint.",
    "environment_steps": "Number of parallel environment steps in training.",
    "training_wall_seconds": "Elapsed wall-clock time for this training run.",
    "evaluation_wall_seconds": "Elapsed wall-clock time to evaluate the recorded episode set.",
    "validation_mean_team_return": "Mean team return on preregistered validation seeds used for promotion.",
    "evolution_generations": "Number of completed validation-selected hyperparameter generations.",
}


def _environment(environment_id: str, count: int, split: str) -> EnvironmentIdentity:
    configuration = {
        "agents": count,
        "max_cycles": 25,
        "local_ratio": 0.0,
        "continuous_actions": False,
        "dynamic_rescaling": False,
        "benchmark_data": True,
        "scenario": "simple_spread_v3",
    }
    return EnvironmentIdentity(
        environment_id=environment_id,
        benchmark="MPE2",
        revision="1.1.1",
        scenario="simple_spread_v3",
        split=split,
        configuration=configuration,
        config_sha256=environment_config_digest(configuration),
    )


def build_manifest(code_revision: str, *, episodes: int, output: Path,
                   experiment_id=None) -> ExperimentManifest:
    if episodes != 135:
        raise ValueError("GAIA-MARL-01 preregisters exactly 135 training episodes per policy/seed")
    versions = dependency_versions()
    source_sha = hashlib.sha256(PROTOCOL.read_bytes()).hexdigest()
    return ExperimentManifest(
        experiment_id=experiment_id or uuid4(),
        title="GAIA-MARL-01: MPE2 Simple Spread held-out population generalization",
        research_question=(
            "Do memory-enabled agents with learned policies and social interaction outperform matched "
            "independent and non-memory baselines on unfamiliar multi-agent tasks?"
        ),
        component_versions={
            "agent": "homogeneous-shared-policy-v1",
            "provider": "local-pytorch-cpu",
            "prompt": "not-applicable",
            "memory": "one-step-observation-memory-v1",
            "environment": "mpe2==1.1.1/simple_spread_v3",
            "evolution": "validation-selected-lr-entropy-ga-v1",
            "dataset": "MPE2 Simple Spread MIT",
            "harness": "experiments/gaia_marl_01/run_study.py",
            "torch": torch.__version__,
        },
        dataset_revisions={"MPE2": "1.1.1; Simple Spread; MIT"},
        seeds=TRAIN_SEEDS,
        validation_seeds=VALIDATION_SEEDS,
        held_out_seeds=TEST_SEEDS,
        budget=ExperimentBudget(
            max_episodes=6000,
            max_steps_per_episode=25,
            max_model_calls=0,
            wall_clock_seconds=14_400,
            compute_budget_usd=0,
        ),
        parameters={
            "protocol_id": "GAIA-MARL-01",
            "protocol_sha256": source_sha,
            "planned_training_episodes_per_ppo_seed": episodes,
            "evolution_generations": 3,
            "evolution_candidates_per_generation": 3,
            "evolution_episodes_per_candidate": 15,
            "evolution_validation_seeds": list(VALIDATION_SEEDS),
            "evaluation_action_selection": "deterministic-argmax",
            "primary_outcome": "mean_team_return at N=4",
            "analysis": "paired bootstrap percentile 95%; 10000 resamples; fixed seed 20261205",
            "output_location": str(output),
        },
        metric_definitions=METRIC_DEFINITIONS,
        comparison_groups=tuple(GROUPS.values()),
        preregistered_hypotheses=(
            "B improves held-out return over A through episode-local sticky target memory.",
            "C improves held-out return over B through coordinated distinct landmark assignment.",
            "D improves held-out return over A through learned independent policies.",
            "E improves held-out return over D through centralized training, social observation, and one-step memory.",
            "F improves held-out return over E through validation-selected evolutionary hyperparameter promotion.",
        ),
        dataset_records=(DatasetRecord(
            name="MPE2 Simple Spread",
            revision="MPE2 v1.1.1; simple_spread_v3",
            split="train/validation/test environment seeds",
            source_url="https://github.com/Farama-Foundation/MPE2",
            license_name="MIT",
        ),),
        environment_identities=(
            _environment("mpe2-simple-spread-n3-train", 3, "train"),
            _environment("mpe2-simple-spread-n3-validation", 3, "validation"),
            _environment("mpe2-simple-spread-n3-test", 3, "test"),
            _environment("mpe2-simple-spread-n4-test", 4, "test"),
        ),
        source_revisions={
            "git_commit": code_revision,
            "protocol_sha256": source_sha,
            "analysis_code": "paired-bootstrap-holm-v1",
        },
        hardware_specification={
            "platform": platform.platform(),
            "processor": platform.processor() or "unspecified",
            "python": platform.python_version(),
            "torch_device": "cpu",
            "torch_threads": 1,
        },
        analysis_revision="paired-bootstrap-holm-v1",
        protocol_uri="research/preregistrations/gaia_marl_01.yaml",
    )


def _summary_metrics(summary) -> dict[str, float]:
    return {
        "mean_team_return": float(summary.mean_team_return),
        "mean_step_return": float(summary.mean_step_return),
        "coverage_fraction": float(summary.coverage_fraction),
        "collision_count": float(summary.collision_count),
        "mean_landmark_distance": float(summary.mean_landmark_distance),
        "episode_steps": float(summary.steps),
    }


def _persist_checkpoint(checkpoint: PPOCheckpoint, output: Path, group: str, seed: int) -> dict[str, str]:
    path = (output.parent / f"{output.stem}_checkpoints" / f"{group}_seed_{seed}.pt").resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    torch.save({
        "algorithm": checkpoint.algorithm,
        "actor": checkpoint.actor,
        "critic": checkpoint.critic,
        "config": asdict(checkpoint.config),
        "training_return_curve": checkpoint.training_return_curve,
        "environment_steps": checkpoint.environment_steps,
        "tensor_digest": checkpoint_digest(checkpoint),
    }, temp_path)
    temp_path.replace(path)
    try:
        artifact_path = str(path.relative_to(ROOT))
    except ValueError:
        artifact_path = str(path.resolve())
    return {"path": artifact_path, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _evolve(seed: int, validation_seeds: tuple[int, ...]) -> tuple[PPOCheckpoint, dict]:
    """Three rounds of mutation and validation-gated champion promotion."""
    champion = None
    champion_config = PPOConfig(algorithm="mappo", episodes=15, rollout_episodes=5)
    lineage = []
    validation_returns = {}
    total_environment_steps = 0
    promoted_validation_score = float("nan")
    for generation in range(3):
        candidates = [
            ("base", champion_config.learning_rate, champion_config.entropy_coefficient),
            ("lr-up", min(1e-3, champion_config.learning_rate * 1.5), champion_config.entropy_coefficient),
            ("entropy-down", champion_config.learning_rate, max(0.001, champion_config.entropy_coefficient * 0.5)),
        ]
        scored = []
        for candidate_id, lr, entropy in candidates:
            cfg = PPOConfig(
                algorithm="mappo",
                learning_rate=lr,
                entropy_coefficient=entropy,
                episodes=15,
                rollout_episodes=5,
            )
            started = time.perf_counter()
            candidate = train_ppo(seed + generation * 101 + len(scored), cfg, initial_checkpoint=champion)
            total_environment_steps += candidate.environment_steps
            evaluated = evaluate_policy(candidate, list(validation_seeds), 3)
            score = float(np.mean([item.mean_team_return for item in evaluated]))
            row = {
                "generation": generation,
                "candidate_id": candidate_id,
                "learning_rate": lr,
                "entropy_coefficient": entropy,
                "validation_mean_team_return": score,
                "checkpoint_sha256": checkpoint_digest(candidate),
                "training_wall_seconds": time.perf_counter() - started,
            }
            lineage.append(row)
            validation_returns[f"g{generation}:{candidate_id}"] = score
            scored.append((score, candidate_id, candidate, cfg))
        promoted_validation_score, selected_id, champion, champion_config = sorted(
            scored, key=lambda item: (-item[0], item[1])
        )[0]
        lineage[-1]["promoted"] = lineage[-1]["candidate_id"] == selected_id
        for row in lineage[-len(candidates):-1]:
            row["promoted"] = row["candidate_id"] == selected_id
        lineage.append({"generation": generation, "promotion": selected_id})
    return champion, {
        "lineage": lineage,
        "candidate_validation_scores": validation_returns,
        "validation_mean_team_return": promoted_validation_score,
        "evolution_environment_steps": float(total_environment_steps),
        "evolution_generations": 3.0,
    }


def _bootstrap_comparisons(rows: list[dict], seed: int = 20261205, resamples: int = 10_000) -> dict:
    rng = np.random.default_rng(seed)
    values = {}
    for agent_count in (3, 4):
        by_group = {
            group: {(r["training_seed"], r["environment_seed"]): r["metrics"]["mean_team_return"]
                    for r in rows if r["group"] == group and r["agent_count"] == agent_count and r["status"] == "completed"}
            for group in GROUPS.values()
        }
        for left, right in (("B", "A"), ("C", "B"), ("D", "A"), ("E", "D"), ("E", "C"), ("F", "E")):
            lhs, rhs = GROUPS[left], GROUPS[right]
            keys = sorted(set(by_group[lhs]) & set(by_group[rhs]))
            if not keys:
                continue
            training_seeds = sorted({key[0] for key in keys})
            environment_seeds = sorted({key[1] for key in keys})
            delta_matrix = np.asarray([
                [by_group[lhs].get((train_seed, test_seed), np.nan) - by_group[rhs].get((train_seed, test_seed), np.nan)
                 for test_seed in environment_seeds]
                for train_seed in training_seeds
            ], dtype=np.float64)
            if not np.isfinite(delta_matrix).all():
                # Failed/missing outcomes are reported as failures and are not silently
                # replaced. A comparison with incomplete pairing is left unestimated.
                continue
            train_draws = rng.integers(0, len(training_seeds), size=(resamples, len(training_seeds)))
            test_draws = rng.integers(0, len(environment_seeds), size=(resamples, len(training_seeds), len(environment_seeds)))
            draws = delta_matrix[train_draws[:, :, None], test_draws].mean(axis=(1, 2))
            deltas = delta_matrix.reshape(-1)
            values[f"N{agent_count}:{left}-{right}"] = {
                "n_paired_episodes": len(keys),
                "n_training_seeds": len(training_seeds),
                "n_environment_seeds": len(environment_seeds),
                "mean_delta": float(delta_matrix.mean()),
                "ci95_percentile": [float(np.quantile(draws, 0.025)), float(np.quantile(draws, 0.975))],
                "p_greater_than_zero_bootstrap": float(np.mean(draws <= 0.0)),
            }
    # Holm-adjusted p-values use paired two-sided sign-flip randomization.
    p_values = []
    for name, item in values.items():
        key = name.split(":", 1)[1]
        if not key.startswith(("B-A", "C-B", "D-A", "E-D", "E-C", "F-E")):
            continue
        agent_count = int(name.split(":", 1)[0][1:])
        if agent_count != 4:
            continue
        ltr, rtr = key.split("-")
        lookup = {(r["training_seed"], r["environment_seed"]): r["metrics"]["mean_team_return"]
                  for r in rows if r["group"] == GROUPS[ltr] and r["agent_count"] == agent_count and r["status"] == "completed"}
        lookr = {(r["training_seed"], r["environment_seed"]): r["metrics"]["mean_team_return"]
                 for r in rows if r["group"] == GROUPS[rtr] and r["agent_count"] == agent_count and r["status"] == "completed"}
        keys = sorted(set(lookup) & set(lookr))
        deltas = np.asarray([lookup[k] - lookr[k] for k in keys])
        expected_pairs = len(TRAIN_SEEDS) * len({
            row["environment_seed"] for row in rows if row["agent_count"] == 4
        })
        if expected_pairs and len(deltas) == expected_pairs:
            delta_matrix = deltas.reshape(len(TRAIN_SEEDS), -1)
            observed = abs(float(delta_matrix.mean()))
            signs = rng.choice(np.array([-1.0, 1.0]), size=(resamples, len(TRAIN_SEEDS), 1))
            permuted = (signs * delta_matrix[None, :, :]).mean(axis=(1, 2))
            p = float((1 + np.sum(np.abs(permuted) >= observed)) / (resamples + 1))
            p_values.append((name, p))
    sorted_p = sorted(p_values, key=lambda pair: pair[1])
    adjusted = {}
    running = 0.0
    for index, (name, p) in enumerate(sorted_p):
        running = max(running, min(1.0, (len(sorted_p) - index) * p))
        adjusted[name] = running
    return {"bootstrap_seed": seed, "bootstrap_resamples": resamples, "comparisons": values, "holm_adjusted_p_values": adjusted}


def run_study(
    *, output: Path = DEFAULT_OUTPUT, registry_path: Path = ROOT / ".gaia" / "research.db",
    episodes: int = 135, test_seed_count: int = 20, validation_seed_count: int = 10,
    code_revision: str = "working-tree-uncommitted", signing_key_path: Path | None = None,
    experiment_id=None,
) -> dict:
    if episodes != 135 or test_seed_count != len(TEST_SEEDS) or validation_seed_count != len(VALIDATION_SEEDS):
        raise ValueError("Use the complete frozen GAIA-MARL-01 episode and seed counts")
    validation_seeds = VALIDATION_SEEDS[:validation_seed_count]
    test_seeds = TEST_SEEDS[:test_seed_count]
    if not validation_seeds or not test_seeds:
        raise ValueError("validation/test seed counts must be positive")
    output.parent.mkdir(parents=True, exist_ok=True)
    registry = ExperimentRegistry(registry_path)
    manifest = build_manifest(code_revision, episodes=episodes, output=output, experiment_id=experiment_id)
    registered = registry.create(manifest)
    registry.append_event(ExperimentEvent(
        experiment_id=manifest.experiment_id,
        config_digest=registered.config_digest,
        kind="started",
        detail={"protocol": "GAIA-MARL-01", "code_revision": code_revision},
    ))
    rows: list[dict] = []
    training: list[dict] = []
    started_all = time.perf_counter()
    failure_rows: list[dict] = []

    for train_seed in TRAIN_SEEDS:
        checkpoints: dict[str, PPOCheckpoint] = {}
        checkpoint_info: dict[str, dict] = {}
        for group, algorithm in (("D", "ippo"), ("E", "mappo")):
            config = PPOConfig(algorithm=algorithm, episodes=episodes, rollout_episodes=10)
            started = time.perf_counter()
            try:
                checkpoint = train_ppo(train_seed, config)
                elapsed = time.perf_counter() - started
                checkpoints[group] = checkpoint
                artifact = _persist_checkpoint(checkpoint, output, group, train_seed)
                checkpoint_info[group] = {"digest": checkpoint_digest(checkpoint), "episodes": episodes,
                                           "environment_steps": checkpoint.environment_steps,
                                           "wall_seconds": elapsed, "checkpoint_artifact": artifact}
            except Exception as exc:
                reason = f"{type(exc).__name__}: {exc}"
                failure_rows.append({"group": GROUPS[group], "training_seed": train_seed,
                                     "stage": "training", "reason": reason})
                registry.record_result(ExperimentResult(
                    experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
                    group=GROUPS[group], seed=train_seed, training_seed=train_seed, split="train",
                    metrics={}, sample_count=0, status="failed", failure_reason=reason,
                    hardware_usage={"device": "cpu"},
                ))
            training.append({"group": GROUPS[group], "training_seed": train_seed,
                             **checkpoint_info.get(group, {"status": "failed"})})
        try:
            evo_started = time.perf_counter()
            checkpoint, evolution = _evolve(train_seed + 900_000, validation_seeds)
            checkpoints["F"] = checkpoint
            artifact = _persist_checkpoint(checkpoint, output, "F", train_seed)
            checkpoint_info["F"] = {"digest": checkpoint_digest(checkpoint),
                                     "episodes": 3 * 3 * 15,
                                     "environment_steps": evolution["evolution_environment_steps"],
                                     "wall_seconds": time.perf_counter() - evo_started,
                                     "checkpoint_artifact": artifact, **evolution}
            training.append({"group": GROUPS["F"], "training_seed": train_seed, **checkpoint_info["F"]})
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            failure_rows.append({"group": GROUPS["F"], "training_seed": train_seed,
                                 "stage": "evolution", "reason": reason})
            registry.record_result(ExperimentResult(
                experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
                group=GROUPS["F"], seed=train_seed, training_seed=train_seed, split="train",
                metrics={}, sample_count=0, status="failed", failure_reason=reason,
                hardware_usage={"device": "cpu"},
            ))
            training.append({"group": GROUPS["F"], "training_seed": train_seed, "status": "failed"})

        for agent_count in (3, 4):
            env_id = f"mpe2-simple-spread-n{agent_count}-test"
            for eval_seed in test_seeds:
                for group in GROUPS:
                    name = GROUPS[group]
                    eval_started = time.perf_counter()
                    try:
                        if group == "A":
                            summary = run_random_episode(eval_seed, agent_count)
                        elif group == "B":
                            summary = heuristic_episode(eval_seed, agent_count, social=False)
                        elif group == "C":
                            summary = heuristic_episode(eval_seed, agent_count, social=True)
                        else:
                            checkpoint = checkpoints[group]
                            summary = evaluate_policy(checkpoint, [eval_seed], agent_count)[0]
                        metrics = _summary_metrics(summary)
                        row = {
                            "group": name, "group_code": group, "training_seed": train_seed,
                            "environment_seed": eval_seed, "agent_count": agent_count,
                            "environment_id": env_id, "split": "test", "status": "completed",
                            "metrics": metrics,
                            "evaluation_wall_seconds": time.perf_counter() - eval_started,
                            "checkpoint_sha256": checkpoint_info.get(group, {}).get("digest"),
                        }
                    except Exception as exc:
                        reason = f"{type(exc).__name__}: {exc}"
                        row = {"group": name, "group_code": group, "training_seed": train_seed,
                               "environment_seed": eval_seed, "agent_count": agent_count,
                               "environment_id": env_id, "split": "test", "status": "failed",
                               "reason": reason,
                               "evaluation_wall_seconds": time.perf_counter() - eval_started}
                        failure_rows.append(row.copy())
                        registry.record_result(ExperimentResult(
                            experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
                            group=name, seed=eval_seed, training_seed=train_seed, split="test",
                            metrics={}, sample_count=0, status="failed", failure_reason=reason,
                            environment_id=env_id,
                            hardware_usage={"device": "cpu", "evaluation_wall_seconds": row["evaluation_wall_seconds"]},
                        ))
                    rows.append(row)

        # Persist measured training summaries to the append-only registry.
        for group in ("D", "E", "F"):
            info = checkpoint_info.get(group)
            if info:
                train_result = ExperimentResult(
                    experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
                    group=GROUPS[group], seed=train_seed, training_seed=train_seed, split="train",
                    metrics={"training_episodes": float(info["episodes"]),
                             "environment_steps": float(info["environment_steps"]),
                             "training_wall_seconds": float(info["wall_seconds"])},
                    sample_count=int(info["episodes"]), checkpoint_digests=(info["digest"],),
                    hardware_usage={"device": "cpu", "wall_seconds": info["wall_seconds"]},
                    artifact_refs=("evaluation/results/gaia_marl_01.json", info["checkpoint_artifact"]["path"]),
                )
                registry.record_result(train_result)

    # Results are committed per training seed, retaining partial runs if later work fails.
    for row in rows:
        if row["status"] != "completed":
            continue
        group = row["group"]
        test_result = ExperimentResult(
            experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
            group=group, seed=row["environment_seed"], training_seed=row["training_seed"], split="test",
            metrics={**row["metrics"], "evaluation_wall_seconds": row["evaluation_wall_seconds"]},
            sample_count=1, environment_id=row["environment_id"],
            checkpoint_digests=(row["checkpoint_sha256"],) if row.get("checkpoint_sha256") else (),
            hardware_usage={"device": "cpu", "evaluation_wall_seconds": row["evaluation_wall_seconds"]},
            artifact_refs=("evaluation/results/gaia_marl_01.json",),
        )
        registry.record_result(test_result)
        registry.record_episode_metric(test_result.result_id, EpisodeMetric(
            episode_index=0, environment_id=row["environment_id"], seed=row["environment_seed"],
            metrics={**row["metrics"], "evaluation_wall_seconds": row["evaluation_wall_seconds"]},
            artifact_refs=("evaluation/results/gaia_marl_01.json",),
        ))

    analysis = _bootstrap_comparisons(rows)
    result = {
        "study_id": "GAIA-MARL-01",
        "status": "completed-with-failures" if failure_rows else "completed",
        "registered_experiment_id": str(manifest.experiment_id),
        "registered_config_digest": registered.config_digest,
        "protocol_path": str(PROTOCOL.relative_to(ROOT)),
        "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
        "code_revision": code_revision,
        "dependency_versions": dependency_versions(),
        "training": training,
        "evaluation_rows": rows,
        "failures": failure_rows,
        "analysis": analysis,
        "resource_accounting": {
            "training_episodes": sum(int(item.get("episodes", 0)) for item in training),
            "validation_episodes": len(TRAIN_SEEDS) * 3 * 3 * len(validation_seeds),
            "held_out_test_episodes": len(rows),
            "evaluation_episodes": len(TRAIN_SEEDS) * 3 * 3 * len(validation_seeds) + len(rows),
            "wall_clock_seconds": time.perf_counter() - started_all,
            "device": "cpu",
        },
        "evidence_boundary": (
            "This is an empirical result only for the preregistered MPE2 Simple Spread benchmark. "
            "N=4 tests population-size generalization within the same scenario, not transfer to unrelated tasks, "
            "natural-language social intelligence, or broad autonomous capability."
        ),
    }
    output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    registry.append_event(ExperimentEvent(
        experiment_id=manifest.experiment_id, config_digest=registered.config_digest,
        kind="failed" if failure_rows else "completed",
        detail={"failure_count": len(failure_rows), "evaluation_rows": len(rows),
                "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest()},
    ))
    if signing_key_path:
        if not signing_key_path.is_file():
            raise FileNotFoundError(f"Signing key file not found: {signing_key_path}")
        bundle_path = output.with_suffix(".signed.json")
        registry.export_signed_bundle(manifest.experiment_id, signing_key_path.read_bytes(), bundle_path)
        result["signed_bundle_path"] = str(bundle_path)
        result["signed_bundle_sha256"] = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
        output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--registry", type=Path, default=ROOT / ".gaia" / "research.db")
    parser.add_argument("--episodes", type=int, default=135)
    parser.add_argument("--test-seeds", type=int, default=len(TEST_SEEDS))
    parser.add_argument("--validation-seeds", type=int, default=len(VALIDATION_SEEDS))
    parser.add_argument("--code-revision", default=os.getenv("GAIA_CODE_REVISION", "working-tree-uncommitted"))
    parser.add_argument("--signing-key", type=Path)
    parser.add_argument("--experiment-id", type=lambda value: __import__("uuid").UUID(value))
    parser.add_argument("--register-only", action="store_true",
                        help="Register the immutable protocol manifest, then exit without training")
    args = parser.parse_args()
    if args.register_only:
        manifest = build_manifest(args.code_revision, episodes=args.episodes, output=args.output,
                                  experiment_id=args.experiment_id)
        registered = ExperimentRegistry(args.registry).create(manifest)
        print(json.dumps({"experiment_id": str(manifest.experiment_id),
                          "config_digest": registered.config_digest,
                          "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
                          "registered_at": registered.registered_at.isoformat()}, indent=2, sort_keys=True))
        return 0
    result = run_study(output=args.output, registry_path=args.registry, episodes=args.episodes,
                       test_seed_count=args.test_seeds, validation_seed_count=args.validation_seeds,
                       code_revision=args.code_revision, signing_key_path=args.signing_key,
                       experiment_id=args.experiment_id)
    print(json.dumps({key: value for key, value in result.items() if key != "evaluation_rows"}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
