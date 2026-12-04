"""Back up a populated PostgreSQL GAIA database and verify isolated restore."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit

from distributed.contracts import WorkerIdentity, WorkloadDefinition
from distributed.control_plane import ControlPlane
from security.tenant_storage import tenant_scope


def _check(command: list[str], *, timeout: int = 120) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        # Avoid printing arguments because the DSN may contain credentials.
        raise RuntimeError(f"Command {Path(command[0]).name} failed ({result.returncode}): {result.stderr[-1000:]}")
    return result.stdout.strip()


def _target_dsn(dsn: str, database: str) -> str:
    parsed = urlsplit(dsn)
    return urlunsplit((parsed.scheme, parsed.netloc, "/" + database, parsed.query, parsed.fragment))


def run_postgres_backup_restore_drill(database_url: str, container_id: str, api_keys: str,
                                     artifact_dir: Path = Path(".gaia")) -> dict:
    if not database_url or not container_id:
        raise ValueError("database_url and PostgreSQL container_id are required")
    parsed = urlsplit(database_url)
    source_db = parsed.path.lstrip("/")
    username = parsed.username or "gaia"
    if not source_db:
        raise ValueError("PostgreSQL URL must name the source database")
    target_db = f"gaia_recovery_{time.time_ns() % 1_000_000_000}"
    tenant = "research-pg-backup-drill"
    os.environ["GAIA_DATABASE_URL"] = database_url
    os.environ["GAIA_API_KEYS"] = api_keys
    worker = WorkerIdentity(name="backup-drill-worker", node="ci-backup", tenant_id=tenant,
                            capabilities=["simulation"], capacity={"cpu": 1})
    workload = WorkloadDefinition(tenant_id=tenant, owner="pg-backup-drill", kind="simulation",
                                  payload={"durable": "backup-restore", "nonce": time.time_ns()},
                                  idempotency_key=f"backup-{time.time_ns()}")
    with tenant_scope(tenant):
        plane = ControlPlane()
        plane.register(worker)
        submitted = plane.submit(workload)
        assigned = plane.claim(worker.id)
        if assigned is None:
            raise RuntimeError("Could not claim fixture workload before backup")
        plane.complete(submitted.id, assigned.lease.token, {"status": "committed-before-backup"})

    target_url = _target_dsn(database_url, target_db)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    dump_path = artifact_dir / f"postgres-recovery-{time.time_ns()}.dump"
    container_dump = f"/tmp/{dump_path.name}"
    created = False
    try:
        _check(["docker", "exec", container_id, "pg_dump", "-U", username, "-Fc", "--no-owner",
                "-f", container_dump, source_db], timeout=600)
        _check(["docker", "cp", f"{container_id}:{container_dump}", str(dump_path)])
        digest = hashlib.sha256(dump_path.read_bytes()).hexdigest()
        size = dump_path.stat().st_size
        _check(["docker", "exec", container_id, "createdb", "-U", username, "-O", username, target_db])
        created = True
        _check(["docker", "exec", container_id, "pg_restore", "-U", username,
                "--no-owner", "--dbname", target_db, container_dump], timeout=600)

        os.environ["GAIA_DATABASE_URL"] = target_url
        with tenant_scope(tenant):
            restored = ControlPlane().workload(submitted.id, tenant)
        if not restored or restored["state"] != "completed" or restored["result"] != {"status": "committed-before-backup"}:
            raise RuntimeError("Restored PostgreSQL database did not contain the exact committed fixture")
        return {
            "drill": "gaia-postgres-populated-dump-isolated-restore-v1",
            "source_database": source_db,
            "restored_database": target_db,
            "tenant_fixture_state": restored["state"],
            "tenant_fixture_result": restored["result"],
            "dump_size_bytes": size,
            "dump_sha256": digest,
            "dump_artifact": str(dump_path),
            "restore_verified": True,
            "result": "passed",
        }
    finally:
        if created:
            _check(["docker", "exec", container_id, "dropdb", "--if-exists", "-U", username, target_db])
        _check(["docker", "exec", container_id, "rm", "-f", container_dump])
        # The logical restore and digest are recorded; don't retain DB dumps in workspace.
        dump_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("GAIA_DATABASE_URL"))
    parser.add_argument("--container-id", required=True)
    parser.add_argument("--api-keys", default=os.getenv("GAIA_API_KEYS", ""))
    parser.add_argument("--artifact-dir", type=Path, default=Path(".gaia"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run_postgres_backup_restore_drill(args.database_url, args.container_id, args.api_keys, args.artifact_dir)
    encoded = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
