# Agent Runtime recovery runbook

Status: operational procedure for the constrained local Agent Runtime 0.1  
Scope: interrupted invocations, lease expiry, process restart, SQLite integrity, and disaster recovery.

This runbook applies to the local, single-host SQLite deployment. The runtime does not support multi-host workers, network filesystems, or mixed-version rolling upgrades. It is not an autonomous job scheduler: an owner explicitly starts each one-tool invocation.

## Safety rules

1. Stop all HUMANITY OS application processes before an upgrade, database replacement, or manual SQLite operation. Do not run two application versions against the same database.
2. Preserve the original database and logs before attempting repair. Copy the database only after the application has stopped; for a live backup use the application's supported backup/export path rather than copying the main SQLite file alone.
3. Never mark a run completed by editing SQLite rows, manually extend a lease, delete audit events, or replay a tool invocation merely because its result is unknown.
4. Treat a run with an uncertain external effect as **unknown outcome**. The current built-in tools are local, but do not generalize this guarantee to future integrations. Reconcile the underlying resource before deciding whether to retry.
5. Keep the non-owner `/v1/*` authorization gate and tool allowlists intact during recovery. Do not enable unauthenticated production mode to regain access.
6. Keep the host clock synchronized. Lease timestamps use UTC wall-clock time and have no clock-skew compensation.

## Normal startup and interrupted-run recovery

The runtime store calls `recover_expired_runs()` during initialization. It also checks expired runs before starting an invocation and when run history is listed. Recovery is transactional under SQLite `BEGIN IMMEDIATE`:

- A `running` row with no lease expiry (legacy row) or an expiry at/before the current UTC time is changed to `failed`.
- Its error code is `interrupted`.
- A `tool_invocation_failed` event is appended.
- Concurrent workers serialize on the SQLite write lock, so only one worker records the interrupted transition.
- A worker may renew or finish only while it still owns an unexpired lease. A stale worker must not complete the run after recovery.

After a normal restart, inspect the run history. A recovered run is a failed/interrupted attempt, not evidence that the tool completed or that it is safe to repeat.

## Triage by symptom

| Symptom | Interpretation | Safe action |
|---|---|---|
| Run is `running` and lease expiry is in the future | Worker may still be executing or heartbeating | Check that the owning application process is healthy. Do not start a duplicate invocation. |
| Run becomes `failed` with `interrupted` after restart | Lease expired or legacy row had no lease metadata | Inspect its start event and affected resource; retry only after confirming no duplicate side effect is possible. |
| Worker reports `AgentRunLeaseLost` | Lease expired, was recovered, or belongs to another worker | Treat the old worker as stale. Do not override the lease or force completion. |
| Many runs recover immediately after a clock change | UTC wall clock may have stepped forward | Stop all workers, preserve database, inspect host time synchronization and run history before restart. |
| Runs remain active longer than expected after a backward clock step | UTC lease expiry may be delayed | Stop workers if execution state is uncertain; restore healthy time synchronization and inspect before resuming. |
| SQLite reports malformed/corrupt database | Storage or process failure may have damaged the database | Stop the app, preserve a byte-for-byte copy, run integrity diagnostics on a copy, and restore a verified backup if needed. |
| Audit events appear missing or altered | Append-only invariants or database integrity may be compromised | Stop writes and preserve evidence. Do not reconstruct or silently rewrite audit history. Escalate to repository maintainers. |

## Recovery procedure: interrupted invocation

1. Confirm the application process has exited or is healthy; do not kill a worker solely because its run is old.
2. Restart the application normally. Initialization performs expired-run recovery before accepting a new invocation.
3. Query `GET /v1/agents/runs` using the normal authenticated owner session. Review status, timestamps, agent ID, tool name, and error code. Use `GET /v1/agents/events?run_id=<id>` to inspect the bounded event history.
4. For a run marked `interrupted`, inspect the target resource and any pending memory proposal before retrying. The audit stores digests, not raw tool arguments or results, so it cannot reconstruct the original request.
5. Retry only as a new, explicitly authorized invocation after establishing that the original action did not already take effect. Never reuse the old run ID or alter its terminal state.

## Recovery procedure: SQLite integrity incident

1. Stop every HUMANITY OS process using the database.
2. Preserve the database file, any `-wal` and `-shm` files, and relevant logs together in a restricted directory. Do not delete WAL files as a first response.
3. Work on a copy. Run SQLite `PRAGMA integrity_check;` and retain the complete output. A healthy database returns `ok`. Also run `PRAGMA foreign_key_check;` and investigate every returned row.
4. If the database is healthy, preserve it and investigate the application/process or storage failure before restarting.
5. If it is corrupt, prefer restoring a previously verified backup. Do not run ad hoc `REPAIR`, `VACUUM`, table deletion, or manual row edits against the only copy.
6. After restore, stop the app until validation is complete. Run integrity and foreign-key checks, then start the application and verify authentication, workspace selection, agent catalog, run/event history, and a harmless read-only invocation.
7. Record the incident, backup identifier, restore point, integrity output, and validation results without including passphrases or sensitive payloads.

## Encrypted backup and restore

Use the documented CLI rather than manually decrypting or replacing database files. The CLI prompts for the passphrase; never put it in shell history, command arguments, environment dumps, tickets, or logs.

Create and verify a backup:

```bash
humanity-os --encrypted-backup-to "$HOME/.humanity-os/backups/workspace.hosb"
```

Verify an existing archive without retaining a plaintext copy:

```bash
humanity-os --verify-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb"
```

Restore only while the application is stopped, and choose a new, non-existing safety-backup path:

```bash
humanity-os --restore-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb" \
  --safety-backup "$HOME/.humanity-os/backups/pre-restore.sqlite3" \
  --confirm-restore
```

Before restoring, verify the archive and confirm the safety-backup destination does not already exist. Restore creates an authenticated encrypted pre-restore backup before replacing the active database. After restore, run the integrity checks above and perform the read-only smoke checks before allowing normal writes.

The encryption passphrase is not stored by the application. There is no recovery key, escrow, reset, or application-managed passphrase recovery. If the passphrase is lost, the encrypted backup cannot be recovered. Keep it separately in a trusted password manager. Encrypted backups do not encrypt the live database, portable JSON exports, logs, filesystem snapshots, or host storage.

## Upgrade and rollback

- Stop all app processes before upgrading the lease-aware runtime. Mixed-version rolling upgrades are unsupported.
- Make and verify an encrypted backup before the upgrade.
- Install the new version and start one process first. Initialization performs the schema migration under a SQLite write lock and recovers legacy running rows without lease metadata as interrupted.
- Verify `/health`, authenticated `/v1/agents`, run history, and a read-only tool invocation before enabling routine use.
- If rollback is required, stop all processes first. Do not point an older binary at a database whose schema or semantics it does not support. Restore a pre-upgrade backup instead, then verify integrity and application behavior.
- Multi-host deployment, network filesystems, and mixed-version rolling upgrades are unsupported. Do not improvise a clustered recovery design from SQLite lease behavior.

## Recovery completion checklist

- [ ] All application processes stopped before database maintenance.
- [ ] Original database and related WAL/SHM files preserved.
- [ ] Backup verified; passphrase kept separate from the archive.
- [ ] SQLite integrity and foreign-key checks recorded.
- [ ] Interrupted runs reviewed; no run manually marked complete.
- [ ] Potential side effects reconciled before any retry.
- [ ] Authentication, owner boundary, workspace isolation, and tool allowlists unchanged.
- [ ] Health, agent catalog, run/event history, and read-only invocation verified.
- [ ] Incident and restore point documented without secrets or raw private payloads.

## Related documentation

- [Agent Runtime design and API](AGENT_RUNTIME.md)
- [Encrypted SQLite backups](ENCRYPTED_BACKUPS.md)
- [Data retention](DATA_RETENTION.md)
- [Threat model](../security/THREAT_MODEL.md)
