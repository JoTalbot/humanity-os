# Agent Runtime recovery runbook

This runbook covers the constrained, same-host Agent Runtime backed by SQLite. It is an operator procedure, not a promise of automatic replay.

## Operating assumptions

- The runtime is one explicit tool invocation per authenticated owner request. It is not an autonomous scheduler.
- Multiple application processes are supported only on the same host, sharing one local SQLite database on a filesystem with reliable SQLite locking.
- Multi-host operation, network filesystems, and mixed-version rolling upgrades are unsupported.
- Each process has a worker identity. Active runs carry a UTC lease expiry; the default lease is 60 seconds and the invocation renews it every 20 seconds.
- Expired runs are recovered transactionally under `BEGIN IMMEDIATE`. Recovery marks the run failed with error code `interrupted` and appends the terminal failure event. It does not retry or replay the tool.
- A worker that no longer owns a live lease cannot renew or finish the run. A recovered run cannot be completed by its former worker.

## Normal recovery after a process crash

1. Stop or confirm termination of the failed application process. Do not start a second deployment or move the database to another host.
2. Preserve the database before maintenance. Use the supported consistent backup command (`humanity-os --backup-to PATH`) and verify the resulting snapshot with `humanity-os --verify-backup PATH`. Store backups with owner-only access; a database backup contains sensitive workspace data.
3. Start the application using the normal supported command and the same database path. Runtime initialization recovers expired leases. Listing run history also checks for expired runs.
4. Inspect the Agent Runtime run history and events. An interrupted invocation should be `failed` with error code `interrupted`, and its audit history should contain the start and failure events.
5. Re-submit work only as a new explicit owner invocation after checking the relevant data state. Do not change a failed run back to `running` or manually extend its lease.

## Clock-step or time-synchronization incident

Leases use the host's UTC wall clock and do not compensate for clock skew.

- A forward clock step can expire a live lease early; a backward step can delay recovery.
- If a clock step is detected or suspected, stop all application workers before restarting.
- Preserve a verified database backup, inspect active and recently interrupted runs, and confirm host time synchronization is healthy.
- Restart all workers against the same database only after the clock is stable. Treat any run recovered during the incident as failed; assess its domain effects before submitting a replacement invocation.
- Never compensate by editing lease timestamps directly in SQLite.

## SQLite lock, corruption, or migration failure

1. Stop every process using the database. Do not attempt a rolling upgrade or copy a live SQLite database with ordinary file-copy tools.
2. Preserve the original database and any WAL/SHM companions before attempting repair or restore. Do not overwrite the only copy.
3. If the database opens, make a supported consistent backup and verify it. If it does not open, retain the original files for forensic recovery and restore from the most recent verified backup to a separate path.
4. Restore only through the documented guarded restore flow: `humanity-os --restore-encrypted-backup PATH --safety-backup PATH --confirm-restore` for encrypted backups. For plain snapshots, follow the corresponding CLI verification/restore options available in the installed version; never improvise a direct production overwrite.
5. Start one application process first. Confirm schema migration and health, then inspect run history and audit events before starting additional same-host workers.
6. If migration or integrity checks fail, stop. Do not bypass a failed migration, delete schema rows, or allow the application to continue against a partially migrated database.

## Security and data-handling constraints

- Run/event records retain agent ID, tool name, status/timestamps, input/result SHA-256 digests, and an error class code; raw arguments and tool results are not persisted in the audit record.
- Events are append-only and metadata is allowlisted. Do not edit or delete audit events to make a run appear successful.
- Worker IDs and lease expiry are operational fields and are excluded from portable workspace export.
- Keep backups private. Encrypted backups use a passphrase that is not stored by the application; losing it makes that backup unrecoverable.
- Never enable remote access, add a shell/network tool, or manually replay an invocation as part of recovery.

## Operator completion checklist

- [ ] All old workers stopped; one supported same-host deployment selected.
- [ ] Verified pre-maintenance backup retained.
- [ ] Host UTC clock and synchronization healthy.
- [ ] Application starts without migration errors.
- [ ] Interrupted runs are marked failed, with failure audit events.
- [ ] No former worker can finish a recovered run.
- [ ] Domain state reviewed before a replacement invocation is submitted.
- [ ] No direct SQL edits or unaudited replay performed.
