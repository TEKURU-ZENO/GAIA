"""Append-only SQLite registry for reproducible GAIA research runs."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import UUID

from security.tenant_storage import current_tenant, sqlite_tenant_path

from .contracts import EpisodeMetric, ExperimentEvent, ExperimentManifest, ExperimentResult, RegisteredExperiment


class ExperimentRegistryError(ValueError):
    """Base class for registry integrity errors."""


class ExperimentNotFound(ExperimentRegistryError):
    pass


class ExperimentConflict(ExperimentRegistryError):
    pass


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def manifest_digest(manifest: ExperimentManifest) -> str:
    """Hash the preregistration design, excluding ID and timestamp metadata."""

    payload = manifest.model_dump(mode="json")
    payload.pop("experiment_id", None)
    payload.pop("created_at", None)
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


class ExperimentRegistry:
    """SQLite-backed immutable experiment and result ledger.

    Explicit paths are useful for isolated test fixtures. The default path is
    routed through GAIA's authenticated tenant storage mapping when API-key
    tenancy is enabled.
    """

    def __init__(self, path: str | Path | None = None):
        self.explicit_path = path is not None
        self.path = Path(path or os.getenv("GAIA_RESEARCH_DB_PATH", ".gaia/research.db"))
        if not self.explicit_path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect():
            pass

    def _actual_path(self) -> Path:
        path = sqlite_tenant_path(self.path, explicit=self.explicit_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        path = self._actual_path()
        connection = sqlite3.connect(path, timeout=30, isolation_level="IMMEDIATE")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS research_experiments (
                    experiment_id TEXT PRIMARY KEY,
                    config_digest TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    registered_at TEXT NOT NULL,
                    tenant TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS research_experiment_digest_idx
                    ON research_experiments(config_digest);
                CREATE TABLE IF NOT EXISTS research_results (
                    result_id TEXT PRIMARY KEY,
                    experiment_id TEXT NOT NULL,
                    config_digest TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    tenant TEXT NOT NULL,
                    FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id)
                );
                CREATE INDEX IF NOT EXISTS research_result_experiment_idx
                    ON research_results(experiment_id, result_id);
                CREATE TABLE IF NOT EXISTS research_episode_metrics (
                    result_id TEXT NOT NULL,
                    episode_index INTEGER NOT NULL,
                    episode_json TEXT NOT NULL,
                    tenant TEXT NOT NULL,
                    PRIMARY KEY(result_id, episode_index),
                    FOREIGN KEY(result_id) REFERENCES research_results(result_id)
                );
                CREATE TABLE IF NOT EXISTS research_events (
                    event_id TEXT PRIMARY KEY,
                    experiment_id TEXT NOT NULL,
                    config_digest TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    tenant TEXT NOT NULL,
                    FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id)
                );
                CREATE INDEX IF NOT EXISTS research_event_experiment_idx
                    ON research_events(experiment_id, occurred_at);
                """
            )
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _registered(row: sqlite3.Row) -> RegisteredExperiment:
        manifest = ExperimentManifest.model_validate_json(row["manifest_json"])
        actual = manifest_digest(manifest)
        if actual != row["config_digest"]:
            raise ExperimentConflict("Persisted experiment manifest digest does not match its content")
        return RegisteredExperiment(
            manifest=manifest,
            config_digest=actual,
            registered_at=datetime.fromisoformat(row["registered_at"]),
        )

    def create(self, manifest: ExperimentManifest) -> RegisteredExperiment:
        snapshot = ExperimentManifest.model_validate(manifest.model_dump(mode="json"))
        digest = manifest_digest(snapshot)
        registered_at = datetime.now(timezone.utc)
        experiment_id = str(snapshot.experiment_id)
        encoded = _canonical_json(snapshot.model_dump(mode="json"))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM research_experiments WHERE experiment_id=?",
                (experiment_id,),
            ).fetchone()
            if existing:
                registered = self._registered(existing)
                if registered.config_digest != digest:
                    raise ExperimentConflict("Experiment ID is already registered with a different manifest")
                return registered
            db.execute(
                "INSERT INTO research_experiments VALUES(?,?,?,?,?)",
                (experiment_id, digest, encoded, registered_at.isoformat(), current_tenant()),
            )
        return RegisteredExperiment(manifest=snapshot, config_digest=digest, registered_at=registered_at)

    def get(self, experiment_id: UUID | str) -> RegisteredExperiment:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM research_experiments WHERE experiment_id=? AND tenant=?",
                (str(experiment_id), current_tenant()),
            ).fetchone()
        if row is None:
            raise ExperimentNotFound(f"Unknown experiment: {experiment_id}")
        return self._registered(row)

    def list(self, limit: int = 100, offset: int = 0) -> list[RegisteredExperiment]:
        if not 1 <= limit <= 1000 or offset < 0:
            raise ValueError("Limit must be 1–1000 and offset must be non-negative")
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM research_experiments WHERE tenant=? ORDER BY registered_at,experiment_id LIMIT ? OFFSET ?",
                (current_tenant(), limit, offset),
            ).fetchall()
        return [self._registered(row) for row in rows]

    def record_result(self, result: ExperimentResult) -> ExperimentResult:
        registered = self.get(result.experiment_id)
        if result.config_digest != registered.config_digest:
            raise ExperimentConflict("Result digest does not match the preregistered experiment")
        manifest = registered.manifest
        if result.split == "train" and result.seed not in manifest.seeds:
            raise ExperimentConflict("Training result seed is not in the preregistered training seeds")
        if result.split == "validation" and result.seed not in manifest.validation_seeds:
            raise ExperimentConflict("Validation result seed is not in the preregistered validation seeds")
        if result.split == "test" and result.seed not in manifest.held_out_seeds:
            raise ExperimentConflict("Test result seed is not in the preregistered held-out seeds")
        if result.training_seed is not None and result.training_seed not in manifest.seeds:
            raise ExperimentConflict("training_seed is not in the preregistered training seeds")
        if result.group not in manifest.comparison_groups:
            raise ExperimentConflict("Result group is not preregistered")
        if result.split == "train" and result.training_seed not in (None, result.seed):
            raise ExperimentConflict("Training results must identify their own training seed")
        if set(result.metrics) - set(manifest.metric_definitions):
            raise ExperimentConflict("Result contains metrics absent from the preregistered metric definitions")
        environment_ids = {item.environment_id for item in manifest.environment_identities}
        if result.environment_id and environment_ids and result.environment_id not in environment_ids:
            raise ExperimentConflict("Result environment is absent from the preregistered environment identities")
        encoded = _canonical_json(result.model_dump(mode="json"))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT result_json FROM research_results WHERE result_id=? AND tenant=?",
                (str(result.result_id), current_tenant()),
            ).fetchone()
            if existing:
                if existing["result_json"] != encoded:
                    raise ExperimentConflict("Result ID is immutable and already contains different data")
                return result
            db.execute(
                "INSERT INTO research_results VALUES(?,?,?,?,?)",
                (
                    str(result.result_id),
                    str(result.experiment_id),
                    result.config_digest,
                    encoded,
                    current_tenant(),
                ),
            )
        return result

    def results(self, experiment_id: UUID | str) -> list[ExperimentResult]:
        self.get(experiment_id)
        with self._connect() as db:
            rows = db.execute(
                "SELECT result_json FROM research_results WHERE experiment_id=? AND tenant=? ORDER BY result_id",
                (str(experiment_id), current_tenant()),
            ).fetchall()
        return [ExperimentResult.model_validate_json(row["result_json"]) for row in rows]

    def record_episode_metric(self, result_id: UUID | str, episode: EpisodeMetric) -> EpisodeMetric:
        """Append one episode outcome to an existing completed run."""
        encoded = _canonical_json(episode.model_dump(mode="json"))
        with self._connect() as db:
            parent = db.execute(
                "SELECT result_json FROM research_results WHERE result_id=? AND tenant=?",
                (str(result_id), current_tenant()),
            ).fetchone()
            if parent is None:
                raise ExperimentNotFound(f"Unknown result: {result_id}")
            result = ExperimentResult.model_validate_json(parent["result_json"])
            if result.status != "completed":
                raise ExperimentConflict("Per-episode outcomes can only attach to completed runs")
            if episode.seed != result.seed:
                raise ExperimentConflict("Episode seed must match its parent result seed")
            if result.environment_id and episode.environment_id != result.environment_id:
                raise ExperimentConflict("Episode environment must match its parent result environment")
            registered = self.get(result.experiment_id)
            allowed = set(registered.manifest.metric_definitions)
            if set(episode.metrics) - allowed:
                raise ExperimentConflict("Episode contains metrics absent from the preregistered definitions")
            permitted_seeds = {
                "train": set(registered.manifest.seeds),
                "validation": set(registered.manifest.validation_seeds),
                "test": set(registered.manifest.held_out_seeds),
            }[result.split]
            if episode.seed not in permitted_seeds:
                raise ExperimentConflict("Episode seed does not match the preregistered split")
            environment_ids = {item.environment_id for item in registered.manifest.environment_identities}
            if environment_ids and episode.environment_id not in environment_ids:
                raise ExperimentConflict("Episode environment is absent from the preregistered identities")
            existing = db.execute(
                "SELECT episode_json FROM research_episode_metrics WHERE result_id=? AND episode_index=? AND tenant=?",
                (str(result_id), episode.episode_index, current_tenant()),
            ).fetchone()
            if existing:
                if existing["episode_json"] != encoded:
                    raise ExperimentConflict("Episode metrics are append-only and cannot be changed")
                return episode
            db.execute(
                "INSERT INTO research_episode_metrics VALUES(?,?,?,?)",
                (str(result_id), episode.episode_index, encoded, current_tenant()),
            )
        return episode

    def episode_metrics(self, result_id: UUID | str) -> list[EpisodeMetric]:
        with self._connect() as db:
            parent = db.execute(
                "SELECT result_id FROM research_results WHERE result_id=? AND tenant=?",
                (str(result_id), current_tenant()),
            ).fetchone()
            if parent is None:
                raise ExperimentNotFound(f"Unknown result: {result_id}")
            rows = db.execute(
                "SELECT episode_json FROM research_episode_metrics WHERE result_id=? AND tenant=? ORDER BY episode_index",
                (str(result_id), current_tenant()),
            ).fetchall()
        return [EpisodeMetric.model_validate_json(row["episode_json"]) for row in rows]

    def export_signed_bundle(
        self,
        experiment_id: UUID | str,
        signing_key: bytes,
        destination: str | Path | None = None,
    ) -> dict:
        """Export the full ledger with an HMAC for external immutable retention.

        HMAC provides tamper detection to key holders; use a separately stored
        key and external retention service for operational separation.
        """
        if not isinstance(signing_key, bytes) or len(signing_key) < 32:
            raise ValueError("signing_key must be at least 32 externally managed bytes")
        registered = self.get(experiment_id)
        results = self.results(experiment_id)
        bundle = {
            "schema_version": "gaia-signed-research-export-v1",
            "experiment": registered.model_dump(mode="json"),
            "results": [item.model_dump(mode="json") for item in results],
            "episodes": {
                str(item.result_id): [
                    episode.model_dump(mode="json") for episode in self.episode_metrics(item.result_id)
                ]
                for item in results
            },
            "events": [item.model_dump(mode="json") for item in self.events(experiment_id)],
        }
        signature = hmac.new(signing_key, _canonical_json(bundle).encode("utf-8"), hashlib.sha256).hexdigest()
        bundle["signature"] = {"algorithm": "HMAC-SHA256", "value": signature}
        if destination is not None:
            output = Path(destination)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(_canonical_json(bundle) + "\n", encoding="utf-8")
        return bundle

    @staticmethod
    def verify_signed_bundle(bundle: dict, signing_key: bytes) -> bool:
        signature = bundle.get("signature", {})
        if signature.get("algorithm") != "HMAC-SHA256" or not signature.get("value"):
            return False
        unsigned = {key: value for key, value in bundle.items() if key != "signature"}
        expected = hmac.new(signing_key, _canonical_json(unsigned).encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature["value"])

    def append_event(self, event: ExperimentEvent) -> ExperimentEvent:
        registered = self.get(event.experiment_id)
        if event.config_digest != registered.config_digest:
            raise ExperimentConflict("Event digest does not match the preregistered experiment")
        encoded = _canonical_json(event.model_dump(mode="json"))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT event_json FROM research_events WHERE event_id=? AND tenant=?",
                (str(event.event_id), current_tenant()),
            ).fetchone()
            if existing:
                if existing["event_json"] != encoded:
                    raise ExperimentConflict("Event ID is immutable and already contains different data")
                return event
            db.execute(
                "INSERT INTO research_events VALUES(?,?,?,?,?,?)",
                (
                    str(event.event_id),
                    str(event.experiment_id),
                    event.config_digest,
                    encoded,
                    event.occurred_at.isoformat(),
                    current_tenant(),
                ),
            )
        return event

    def events(self, experiment_id: UUID | str) -> list[ExperimentEvent]:
        self.get(experiment_id)
        with self._connect() as db:
            rows = db.execute(
                "SELECT event_json FROM research_events WHERE experiment_id=? AND tenant=? ORDER BY occurred_at,event_id",
                (str(experiment_id), current_tenant()),
            ).fetchall()
        return [ExperimentEvent.model_validate_json(row["event_json"]) for row in rows]

