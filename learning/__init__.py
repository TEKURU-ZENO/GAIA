"""Small, dependency-free learning baselines for GAIA research experiments."""

from .ipg import (
    CoordinationGame,
    IPGPolicy,
    evaluate_ipg,
    run_coordination_experiment,
    train_ipg,
)

__all__ = [
    "CoordinationGame",
    "IPGPolicy",
    "evaluate_ipg",
    "run_coordination_experiment",
    "train_ipg",
]
