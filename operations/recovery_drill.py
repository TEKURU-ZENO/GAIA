"""Run and report an isolated SQLite backup/restore recovery drill."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from .backup import BackupError, backup_sqlite, restore_sqlite, sha256_file, sqlite_inventory


def run_sqlite_recovery_drill(
    source: str | Path,
    backup: str | Path,
    restore_target: str | Path,
    *,
    source_observed_at: datetime | None = None,
) -> dict:
    """Back up, restore, verify, and report observed recovery timings."""
    source_path = Path(source).resolve()
    backup_path = Path(backup).resolve()
    target_path = Path(restore_target).resolve()
    if len({source_path, backup_path, target_path}) != 3:
        raise ValueError("Source, backup and restore target must be distinct files")
    backup_manifest = backup_sqlite(source_path, backup_path, source_observed_at=source_observed_at)
    backup_inventory = sqlite_inventory(backup_path)
    restore_started = time.perf_counter()
    restore_sqlite(backup_path, target_path)
    restored_inventory = sqlite_inventory(target_path)
    restore_seconds = time.perf_counter() - restore_started
    if backup_inventory != restored_inventory:
        raise BackupError("Restored database inventory does not match its backup")
    return {
        "drill": "gaia-sqlite-recovery-v1",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "source_name": source_path.name,
        "backup_name": backup_path.name,
        "restore_target_name": target_path.name,
        "backup_sha256": sha256_file(backup_path),
        "restored_sha256": sha256_file(target_path),
        "backup_duration_seconds": backup_manifest["duration_seconds"],
        "restore_and_verification_seconds": restore_seconds,
        "rpo_proxy_seconds": backup_manifest["rpo_proxy_seconds"],
        "rto_seconds": restore_seconds,
        "verified_tables": backup_inventory["tables"],
        "integrity": "ok",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("backup", type=Path)
    parser.add_argument("restore_target", type=Path)
    parser.add_argument(
        "--source-observed-at",
        help="Timezone-aware ISO timestamp for the latest required write, used only as an RPO proxy",
    )
    args = parser.parse_args(argv)
    anchor = datetime.fromisoformat(args.source_observed_at) if args.source_observed_at else None
    report = run_sqlite_recovery_drill(args.source, args.backup, args.restore_target, source_observed_at=anchor)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
