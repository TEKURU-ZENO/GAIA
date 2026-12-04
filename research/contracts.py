"""Frozen, JSON-shaped contracts used by the reproducibility registry."""

from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ExperimentBudget(BaseModel):
    """Hard caps recorded before execution starts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_episodes: int = Field(ge=1, le=10_000_000)
    max_steps_per_episode: int = Field(ge=1, le=10_000_000)
    max_model_calls: int = Field(default=0, ge=0, le=100_000_000)
    wall_clock_seconds: int = Field(ge=1, le=31_536_000)
    compute_budget_usd: float = Field(default=0, ge=0, le=1_000_000_000)

    @field_validator("compute_budget_usd")
    @classmethod
    def finite_cost(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Compute budget must be finite")
        return value


class ExperimentManifest(BaseModel):
    """A preregistered experiment plan; changing it requires a new record.

    `component_versions` must pin the exact artifacts that can affect behavior
    or scoring. The minimum keys are checked here; project-specific keys are
    permitted and become part of the digest.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    experiment_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=3, max_length=240)
    research_question: str = Field(min_length=8, max_length=4000)
    component_versions: dict[str, str]
    dataset_revisions: dict[str, str] = Field(min_length=1)
    seeds: tuple[int, ...] = Field(min_length=1, max_length=100_000)
    held_out_seeds: tuple[int, ...] = Field(default_factory=tuple, max_length=100_000)
    budget: ExperimentBudget
    parameters: dict[str, Any] = Field(default_factory=dict)
    metric_definitions: dict[str, str] = Field(min_length=1)
    comparison_groups: tuple[str, ...] = Field(min_length=1)
    preregistered_hypotheses: tuple[str, ...] = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("component_versions")
    @classmethod
    def versions_are_pinned(cls, value: dict[str, str]) -> dict[str, str]:
        required = {
            "agent",
            "provider",
            "prompt",
            "memory",
            "environment",
            "evolution",
            "dataset",
            "harness",
        }
        missing = sorted(required - set(value))
        if missing:
            raise ValueError("Missing pinned component versions: " + ", ".join(missing))
        if any(not key.strip() or not version.strip() for key, version in value.items()):
            raise ValueError("Component version keys and values must be non-empty")
        return value

    @field_validator("dataset_revisions")
    @classmethod
    def revisions_are_pinned(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not name.strip() or not revision.strip() for name, revision in value.items()):
            raise ValueError("Dataset names and immutable revisions must be non-empty")
        return value

    @field_validator("metric_definitions")
    @classmethod
    def metric_definitions_are_pinned(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not name.strip() or not definition.strip() for name, definition in value.items()):
            raise ValueError("Metric names and definitions must be non-empty")
        return value

    @field_validator("parameters")
    @classmethod
    def parameters_are_json(cls, value: dict[str, Any]) -> dict[str, Any]:
        # Validate JSON compatibility and reject NaN/Infinity before persistence.
        import json

        try:
            json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Experiment parameters must be finite JSON values") from exc
        return value

    @model_validator(mode="after")
    def validate_design(self) -> "ExperimentManifest":
        if len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Training/evaluation seeds must be unique")
        if len(set(self.held_out_seeds)) != len(self.held_out_seeds):
            raise ValueError("Held-out seeds must be unique")
        if set(self.seeds) & set(self.held_out_seeds):
            raise ValueError("Held-out seeds must not overlap registered experiment seeds")
        if len(set(self.comparison_groups)) != len(self.comparison_groups):
            raise ValueError("Comparison group names must be unique")
        if len(set(self.preregistered_hypotheses)) != len(self.preregistered_hypotheses):
            raise ValueError("Preregistered hypotheses must be unique")
        return self


class RegisteredExperiment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest: ExperimentManifest
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    registered_at: datetime


class ExperimentResult(BaseModel):
    """One immutable measured result, attached to an exact manifest digest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    result_id: UUID = Field(default_factory=uuid4)
    experiment_id: UUID
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    group: str = Field(min_length=1, max_length=120)
    seed: int
    split: Literal["train", "validation", "test"]
    repetition: int = Field(default=0, ge=0)
    metrics: dict[str, float] = Field(min_length=1)
    sample_count: int = Field(ge=1)
    artifact_refs: tuple[str, ...] = Field(default_factory=tuple)
    measured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("metrics")
    @classmethod
    def finite_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not name.strip() or not isfinite(metric) for name, metric in value.items()):
            raise ValueError("Metric names and values must be non-empty and finite")
        return value


class ExperimentEvent(BaseModel):
    """Append-only execution event; current status is derived from this log."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: UUID = Field(default_factory=uuid4)
    experiment_id: UUID
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: Literal["started", "heartbeat", "completed", "failed", "cancelled"]
    detail: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

