"""Frozen, JSON-shaped contracts used by the reproducibility registry."""

from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any, Literal
from uuid import UUID, uuid4
import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def environment_config_digest(configuration: dict[str, Any]) -> str:
    encoded = json.dumps(configuration, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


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


class DatasetRecord(BaseModel):
    """Immutable benchmark/dataset identity and licensing provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=240)
    revision: str = Field(min_length=1, max_length=500)
    split: str = Field(min_length=1, max_length=80)
    source_url: str = Field(min_length=1, max_length=2000)
    license_name: str = Field(min_length=1, max_length=160)
    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class EnvironmentIdentity(BaseModel):
    """A benchmark environment and canonical configuration digest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    environment_id: str = Field(min_length=1, max_length=240)
    benchmark: str = Field(min_length=1, max_length=240)
    revision: str = Field(min_length=1, max_length=500)
    scenario: str = Field(min_length=1, max_length=240)
    split: Literal["train", "validation", "test"]
    configuration: dict[str, Any]
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def configuration_digest_matches(self) -> "EnvironmentIdentity":
        actual = environment_config_digest(self.configuration)
        if actual != self.config_sha256:
            raise ValueError("Environment configuration digest does not match its canonical configuration")
        return self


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
    validation_seeds: tuple[int, ...] = Field(default_factory=tuple, max_length=100_000)
    held_out_seeds: tuple[int, ...] = Field(default_factory=tuple, max_length=100_000)
    budget: ExperimentBudget
    parameters: dict[str, Any] = Field(default_factory=dict)
    metric_definitions: dict[str, str] = Field(min_length=1)
    comparison_groups: tuple[str, ...] = Field(min_length=1)
    preregistered_hypotheses: tuple[str, ...] = Field(min_length=1)
    dataset_records: tuple[DatasetRecord, ...] = Field(default_factory=tuple)
    environment_identities: tuple[EnvironmentIdentity, ...] = Field(default_factory=tuple)
    source_revisions: dict[str, str] = Field(default_factory=dict)
    hardware_specification: dict[str, Any] = Field(default_factory=dict)
    analysis_revision: str = ""
    protocol_uri: str = ""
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
        if len(set(self.validation_seeds)) != len(self.validation_seeds):
            raise ValueError("Validation seeds must be unique")
        if (set(self.seeds) & set(self.held_out_seeds)) or (set(self.seeds) & set(self.validation_seeds)) or (set(self.held_out_seeds) & set(self.validation_seeds)):
            raise ValueError("Training, validation and held-out seeds must not overlap")
        if len(set(self.comparison_groups)) != len(self.comparison_groups):
            raise ValueError("Comparison group names must be unique")
        if len(set(self.preregistered_hypotheses)) != len(self.preregistered_hypotheses):
            raise ValueError("Preregistered hypotheses must be unique")
        if len({item.name for item in self.dataset_records}) != len(self.dataset_records):
            raise ValueError("Dataset records must have unique names")
        if len({item.environment_id for item in self.environment_identities}) != len(self.environment_identities):
            raise ValueError("Environment identities must have unique ids")
        for collection_name, collection in (("hardware_specification", self.hardware_specification),):
            try:
                json.dumps(collection, sort_keys=True, separators=(",", ":"), allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{collection_name} must contain finite JSON values") from exc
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
    run_id: UUID = Field(default_factory=uuid4)
    experiment_id: UUID
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    group: str = Field(min_length=1, max_length=120)
    seed: int
    training_seed: int | None = None
    split: Literal["train", "validation", "test"]
    repetition: int = Field(default=0, ge=0)
    metrics: dict[str, float] = Field(default_factory=dict)
    sample_count: int = Field(ge=0)
    status: Literal["completed", "failed", "excluded"] = "completed"
    failure_reason: str | None = Field(default=None, max_length=4000)
    exclusion_reason: str | None = Field(default=None, max_length=4000)
    environment_id: str | None = Field(default=None, max_length=240)
    checkpoint_digests: tuple[str, ...] = Field(default_factory=tuple)
    hardware_usage: dict[str, Any] = Field(default_factory=dict)
    artifact_refs: tuple[str, ...] = Field(default_factory=tuple)
    measured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("metrics")
    @classmethod
    def finite_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not name.strip() or not isfinite(metric) for name, metric in value.items()):
            raise ValueError("Metric names and values must be non-empty and finite")
        return value

    @model_validator(mode="after")
    def status_has_required_detail(self) -> "ExperimentResult":
        if self.status == "completed" and (self.sample_count < 1 or not self.metrics):
            raise ValueError("Completed runs need at least one sample and measured metrics")
        if self.status == "failed" and not self.failure_reason:
            raise ValueError("Failed runs need a failure_reason")
        if self.status == "excluded" and not self.exclusion_reason:
            raise ValueError("Excluded runs need an exclusion_reason")
        for digest in self.checkpoint_digests:
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest.lower()):
                raise ValueError("checkpoint_digests must contain SHA-256 digests")
        try:
            json.dumps(self.hardware_usage, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("hardware_usage must contain finite JSON values") from exc
        return self


class EpisodeMetric(BaseModel):
    """An append-only per-episode outcome linked to its parent run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    episode_index: int = Field(ge=0)
    environment_id: str = Field(min_length=1, max_length=240)
    seed: int
    metrics: dict[str, float] = Field(min_length=1)
    artifact_refs: tuple[str, ...] = Field(default_factory=tuple)

    @field_validator("metrics")
    @classmethod
    def finite_episode_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not name.strip() or not isfinite(metric) for name, metric in value.items()):
            raise ValueError("Episode metric names and values must be non-empty and finite")
        return value


class ExperimentEvent(BaseModel):
    """Append-only execution event; current status is derived from this log."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: UUID = Field(default_factory=uuid4)
    run_id: UUID | None = None
    experiment_id: UUID
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: Literal["started", "heartbeat", "completed", "failed", "cancelled"]
    detail: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

