from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

import pytest

from operations.backup import BackupError, backup_postgres, backup_sqlite, restore_sqlite, sqlite_inventory
from operations.recovery_drill import run_sqlite_recovery_drill


def source_db(path: Path):
    import sqlite3

    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        db.executemany("INSERT INTO events(body) VALUES(?)", [("alpha",), ("beta",)])
        db.commit()
    db.close()


def test_sqlite_backup_and_restore_verify_integrity_inventory_and_rpo(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    restored = tmp_path / "restored.db"
    source_db(source)
    latest_required_write = datetime.now(timezone.utc) - timedelta(seconds=42)

    report = run_sqlite_recovery_drill(source, backup, restored, source_observed_at=latest_required_write)

    assert report["integrity"] == "ok"
    assert report["verified_tables"] == {"events": 2}
    assert report["backup_sha256"] == report["restored_sha256"]
    assert report["rpo_proxy_seconds"] >= 42
    assert report["rto_seconds"] >= 0
    manifest = json.loads((tmp_path / "backup.db.manifest.json").read_text(encoding="utf-8"))
    assert manifest["inventory"] == sqlite_inventory(backup)


def test_backup_restore_refuse_overwrite_and_corrupt_backups(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    source_db(source)
    backup_sqlite(source, backup)
    with pytest.raises(FileExistsError):
        backup_sqlite(source, backup)
    target = tmp_path / "target.db"
    restore_sqlite(backup, target)
    with pytest.raises(FileExistsError):
        restore_sqlite(backup, target)
    backup.write_bytes(b"not a sqlite database")
    with pytest.raises((BackupError, sqlite3.DatabaseError)):
        restore_sqlite(backup, tmp_path / "bad-restore.db")


def test_postgres_dump_keeps_password_out_of_process_arguments(tmp_path, monkeypatch):
    import operations.backup as module

    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        Path(args[args.index("--file") + 1]).write_bytes(b"custom dump")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setenv("PGPASSWORD", "ambient-value")
    manifest = backup_postgres("postgresql://gaia:do-not-log@db.example:5432/gaia?sslmode=require", tmp_path / "db.dump")

    args, kwargs = calls[0]
    assert "do-not-log" not in " ".join(args)
    assert kwargs["env"]["PGPASSWORD"] == "do-not-log"
    assert "--sslmode" in args and "require" in args
    assert manifest["size_bytes"] == len(b"custom dump")
