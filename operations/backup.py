"""Consistent, checksummed GAIA data backups."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from urllib.parse import parse_qs, unquote, urlsplit


class BackupError(RuntimeError):
    """Backup or restore failed validation."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("Timestamps must include a timezone")
    return value.astimezone(timezone.utc).isoformat()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sqlite_inventory(path: str | Path) -> dict:
    """Run SQLite's integrity checker and return table row counts."""
    database = Path(path)
    if not database.is_file():
        raise FileNotFoundError(database)
    with closing(sqlite3.connect(database)) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise BackupError(f"SQLite integrity check failed: {result}")
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        counts = {}
        for (table_name,) in tables:
            quoted = '"' + table_name.replace('"', '""') + '"'
            counts[table_name] = connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
    return {"integrity": result, "tables": counts}


def _atomic_backup(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source)) as source_db, closing(sqlite3.connect(temp_name)) as backup_db:
            source_db.backup(backup_db, pages=256, sleep=0.01)
        with closing(sqlite3.connect(temp_name)) as backup_db:
            backup_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        os.replace(temp_name, destination)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def backup_sqlite(
    source: str | Path,
    destination: str | Path,
    *,
    source_observed_at: datetime | None = None,
    overwrite: bool = False,
) -> dict:
    """Create a transactionally consistent SQLite snapshot and sidecar manifest.

    ``source_observed_at`` must be a timestamp that the caller knows corresponds
    to the latest required write. Its age at snapshot completion is reported as
    an RPO proxy; it is not inferred from SQLite metadata.
    """
    source_path = Path(source).resolve()
    destination_path = Path(destination).resolve()
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    if source_path == destination_path:
        raise ValueError("Backup destination must differ from the source database")
    manifest_path = destination_path.with_suffix(destination_path.suffix + ".manifest.json")
    if (destination_path.exists() or manifest_path.exists()) and not overwrite:
        raise FileExistsError(destination_path)
    anchor = _iso(source_observed_at)
    started = _utc_now()
    if source_observed_at and source_observed_at.astimezone(timezone.utc) > started:
        raise ValueError("source_observed_at cannot be later than the backup time")
    _atomic_backup(source_path, destination_path)
    finished = _utc_now()
    inventory = sqlite_inventory(destination_path)
    manifest = {
        "format": "gaia-sqlite-backup-v1",
        "source_name": source_path.name,
        "created_at": _iso(finished),
        "backup_started_at": _iso(started),
        "backup_completed_at": _iso(finished),
        "duration_seconds": (finished - started).total_seconds(),
        "source_observed_at": anchor,
        "rpo_proxy_seconds": (finished - source_observed_at.astimezone(timezone.utc)).total_seconds()
        if source_observed_at
        else None,
        "backup_path": destination_path.name,
        "size_bytes": destination_path.stat().st_size,
        "sha256": sha256_file(destination_path),
        "inventory": inventory,
    }
    _write_manifest(manifest_path, manifest)
    return manifest


def restore_sqlite(
    backup: str | Path,
    destination: str | Path,
    *,
    overwrite: bool = False,
) -> dict:
    """Restore an isolated SQLite database from a backup file."""
    backup_path = Path(backup).resolve()
    destination_path = Path(destination).resolve()
    if not backup_path.is_file():
        raise FileNotFoundError(backup_path)
    if backup_path == destination_path:
        raise ValueError("Restore destination must differ from the backup")
    manifest_path = destination_path.with_suffix(destination_path.suffix + ".manifest.json")
    if (destination_path.exists() or manifest_path.exists()) and not overwrite:
        raise FileExistsError(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{destination_path.name}.", suffix=".tmp", dir=destination_path.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(backup_path)) as backup_db, closing(sqlite3.connect(temp_name)) as restored_db:
            backup_db.backup(restored_db, pages=256, sleep=0.01)
        inventory = sqlite_inventory(temp_name)
        os.replace(temp_name, destination_path)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise
    return inventory


def _write_manifest(path: Path, manifest: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _postgres_args(dsn: str) -> tuple[list[str], dict[str, str]]:
    """Translate a postgres URI into argv and a child-only secret environment."""
    parsed = urlsplit(dsn)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise ValueError("PostgreSQL DSN must use a postgres:// or postgresql:// URI")
    params = parse_qs(parsed.query)
    info = {
        "host": parsed.hostname,
        "port": str(parsed.port) if parsed.port else None,
        "user": unquote(parsed.username) if parsed.username else None,
        "password": unquote(parsed.password) if parsed.password else None,
        "dbname": unquote(parsed.path.lstrip("/")),
        **{key: values[-1] for key, values in params.items() if values},
    }
    database = info.get("dbname", "")
    if not database:
        raise ValueError("PostgreSQL DSN must name a database")
    args: list[str] = []
    for key, flag in (("host", "--host"), ("port", "--port"), ("user", "--username"), ("sslmode", "--sslmode"), ("sslrootcert", "--sslrootcert"), ("sslcert", "--sslcert"), ("sslkey", "--sslkey")):
        value = info.get(key)
        if value:
            args.extend((flag, str(value)))
    args.extend(("--dbname", database))
    child_env = os.environ.copy()
    if info.get("password"):
        child_env["PGPASSWORD"] = info["password"]
    return args, child_env


def backup_postgres(dsn: str, destination: str | Path, *, overwrite: bool = False) -> dict:
    """Create a custom-format pg_dump without putting the password in argv."""
    destination_path = Path(destination).resolve()
    manifest_path = destination_path.with_suffix(destination_path.suffix + ".manifest.json")
    if (destination_path.exists() or manifest_path.exists()) and not overwrite:
        raise FileExistsError(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    args, child_env = _postgres_args(dsn)
    fd, temp_name = tempfile.mkstemp(prefix=f".{destination_path.name}.", suffix=".tmp", dir=destination_path.parent)
    os.close(fd)
    try:
        subprocess.run(
            ["pg_dump", "--format=custom", "--no-owner", "--file", temp_name, *args],
            check=True,
            capture_output=True,
            text=True,
            env=child_env,
            timeout=3600,
        )
        os.replace(temp_name, destination_path)
    except (OSError, subprocess.SubprocessError) as exc:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise BackupError(f"PostgreSQL backup failed: {type(exc).__name__}") from exc
    manifest = {
        "format": "gaia-postgres-custom-v1",
        "created_at": _iso(_utc_now()),
        "backup_path": destination_path.name,
        "size_bytes": destination_path.stat().st_size,
        "sha256": sha256_file(destination_path),
    }
    _write_manifest(manifest_path, manifest)
    return manifest


def restore_postgres(backup: str | Path, target_dsn: str) -> None:
    """Restore a pg_dump into the explicitly selected target database.

    This is destructive to conflicting objects in the target database; use an
    isolated recovery database or a newly provisioned cluster for drills.
    """
    backup_path = Path(backup).resolve()
    if not backup_path.is_file():
        raise FileNotFoundError(backup_path)
    args, child_env = _postgres_args(target_dsn)
    try:
        subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", *args, str(backup_path)],
            check=True,
            capture_output=True,
            text=True,
            env=child_env,
            timeout=3600,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackupError(f"PostgreSQL restore failed: {type(exc).__name__}") from exc
