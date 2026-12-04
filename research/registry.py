"""Append-only SQLite registry for reproducible GAIA research runs."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import UUID

from security.tenant_storage import current_tenant, sqlite_tenant_path

from .contracts import ExperimentEvent, ExperimentManifest, ExperimentResult, RegisteredExperiment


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
        if result.seed not in (*manifest.seeds, *manifest.held_out_seeds):
            raise ExperimentConflict("Result seed is not in the preregistered seed sets")
        if result.group not in manifest.comparison_groups:
            raise ExperimentConflict("Result group is not preregistered")
        if result.split == "test" and result.seed not in manifest.held_out_seeds:
            raise ExperimentConflict("Test-split results must use a held-out seed")
        if result.split != "test" and result.seed in manifest.held_out_seeds:
            raise ExperimentConflict("Held-out seeds may only be recorded in the test split")
        if set(result.metrics) - set(manifest.metric_definitions):
            raise ExperimentConflict("Result contains metrics absent from the preregistered metric definitions")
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

