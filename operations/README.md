# GAIA backup, recovery and multi-region operations

## SQLite recovery drill

The local drill uses SQLite's online backup API, writes a SHA-256 sidecar manifest, restores into a fresh file, runs `PRAGMA integrity_check`, and compares all user-table row counts. It reports measured backup time and restore-plus-verification time. If the operator supplies the timestamp of the latest required write, the report calculates an **RPO proxy** as the age of that timestamp at backup completion; it cannot infer the last committed business transaction by itself.

```powershell
python -m operations.recovery_drill .gaia/gaia.db .gaia/drills/gaia-backup.db .gaia/drills/restored.db
```

To calculate the RPO proxy, pass a timezone-aware timestamp representing the latest write that must survive:

```powershell
python -m operations.recovery_drill .gaia/gaia.db .gaia/drills/gaia-backup.db .gaia/drills/restored.db --source-observed-at 2026-12-05T12:00:00+05:30
```

The CLI refuses to overwrite backup or restore files. Use a new drill directory per run. Keep generated data outside Git.

## PostgreSQL backup/restore

`backup_postgres` uses `pg_dump` custom format and `restore_postgres` uses `pg_restore`; both use argument arrays without a shell and keep the password out of the process argument list. The connection URI is parsed and only the password is placed in the subprocess environment. The target of a restore must be an isolated recovery database because `pg_restore --clean` removes conflicting objects. Compare manifests and tenant-schema inventories after restore, and keep the restore isolated until application-level verification succeeds.

The hosted CI workflow also performs two PostgreSQL failure drills against its disposable `pgvector/pgvector:pg16` service:

```bash
python -m operations.pg_reliability_drill --container-id <service-container-id>
python -m operations.pg_backup_restore_drill --container-id <service-container-id>
```

The first kills a worker after it claims a short lease, restarts PostgreSQL,
reaps and reassigns the lease, and checks stale/duplicate completion fencing
plus tenant visibility. The second dumps a populated database, restores it to
a separate database, and verifies an exact completed workload result. CI
uploads the machine-readable drill reports. These validate one local database
service under process and restart failure; they do not establish regional
replication or cloud recovery objectives.

## Active/standby multi-region runbook

The currently tested topology has one control-plane writer and a PostgreSQL database. A safe multi-region extension should use one fenced writer and a managed PostgreSQL primary with cross-region synchronous or asynchronous replication selected against explicit latency/RPO requirements. Do not allow two regions to accept writes to the same GAIA tenant simultaneously.

1. Provision a secondary region from infrastructure-as-code, with distinct network/security boundaries and a continuously monitored replication stream.
2. Monitor replica replay lag and alert before it exceeds the declared RPO. Keep backups and WAL archives outside both regions.
3. For failover, stop or fence writes to the old primary first; verify the replica is eligible, promote it once, point only the secondary API/workers at it, and record the new writer epoch.
4. Verify health, tenant schemas, queue lease ownership, task/world state and a canary read/write before restoring traffic.
5. On recovery, rebuild the former primary from the current writer; never rejoin the stale primary as writable. Perform a controlled failback and document any lost or replayed transactions.
6. Measure failover duration, replication lag at promotion, rejected stale-writer operations, and data checksums. Repeat with database loss, region/API loss, worker loss and network partition.

No cloud account, managed database, region pair, or deployment credentials are configured by this repository task. The runbook describes the safety procedure; local SQLite drills and CI PostgreSQL smoke do not prove real regional failover, replication lag behavior, cloud IAM, or production RPO/RTO.
