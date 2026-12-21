# Agent Runtime recovery runbook

This procedure is for an operator recovering a **local, single-host HUMANITY OS instance** after an Agent Runtime process interruption or suspected lease/clock problem. It is not a data-repair procedure and must not be used to edit SQLite rows manually.

## Scope and safety boundary

- Agent Runtime coordinates workers only when they share one local SQLite database on a filesystem with reliable SQLite locking.
- Multi-host workers, network filesystems, and mixed-version rolling upgrades are unsupported.
- The lease uses the host's UTC wall clock without clock-skew compensation. A forward clock step can expire leases early; a backward step can delay recovery.
- Recovery marks expired or legacy lease-less `running` runs as failed with `error_code=interrupted` and appends a failure event. It does not replay a tool or repeat a side effect.
- Run/event history stores digests and allowlisted metadata, not raw tool arguments or results. Do not expect the original tool input to be recoverable from the audit log.
- Do not run SQL updates/deletes against `agent_runs` or `agent_events` to force recovery.

## 1. Stop and preserve

1. Stop every HUMANITY OS application process that uses the workspace database. Do not start a second worker while investigating.
2. Confirm the configured database path (for example, `HUMANITY_OS_DB`) and ensure you are inspecting the intended workspace.
3. Preserve a filesystem-level copy or use the supported offline backup command while the service is stopped. Keep the copy outside the database directory and protect it as sensitive workspace data.
4. Verify the backup using the matching supported `humanity-os --verify-backup PATH` command. For encrypted backups, use `humanity-os --verify-encrypted-backup PATH`; never put the passphrase in shell history or process arguments.
5. Record the application version/commit, host, UTC time, database path, backup path, and observed symptoms. Do not include passwords, bearer tokens, private knowledge content, or backup passphrases.

If SQLite reports corruption, the filesystem is read-only, or the backup cannot be verified, stop here. Preserve the original files and follow the separate database/backup recovery process; do not attempt Agent Runtime lease recovery on a damaged database.

## 2. Check host time and deployment compatibility

1. Check the host's UTC clock and time-synchronization service using the operating system's standard tools.
2. Compare the clock with a trusted time source and inspect recent clock-step/NTP events if a lease appears to have expired unexpectedly.
3. Confirm that all workers ran the same compatible application version and used the same local database file.
4. Do not resume multi-host, network-filesystem, or mixed-version operation; those modes are not supported.

If the host clock stepped or its correctness is uncertain, keep all workers stopped until time synchronization is healthy. Do not manually extend or rewrite lease timestamps.

## 3. Restart and let the runtime recover

1. Start one application process using the normal supported startup command and the intended database configuration.
2. Runtime initialization performs transactional recovery of expired runs before accepting a new invocation. Listing run history also triggers recovery.
3. Through the authenticated Agent Runtime UI/API, inspect `GET /v1/agents/runs` and, for affected run IDs, `GET /v1/agents/events?run_id=<run-id>`.
4. Confirm that each genuinely expired run has one terminal failed state with `error_code=interrupted` and one corresponding `tool_invocation_failed` event. A live run with an unexpired lease must remain running.
5. Confirm the application can perform a harmless read-only knowledge/document search before enabling normal owner workflows.

Do not retry a previously interrupted tool automatically. First determine whether its operation was read-only or could have produced an effect before the process stopped. The current built-in memory proposal operation commits the proposal, audit event, and run completion atomically; other future side-effecting tools require their own documented idempotency/recovery contract.

## 4. If a run remains stuck or recovery repeats

1. Stop the application again and preserve a fresh verified backup.
2. Check whether another process is still using the database; do not start competing workers.
3. Check host clock health, SQLite lock/I/O errors, filesystem health, and whether the database path is actually shared by all intended workers.
4. Capture sanitized application logs and run/event metadata. Avoid copying raw database contents into tickets or chat.
5. Escalate with the commit SHA, sanitized error class, run ID, timestamps, host clock observations, and backup verification result.

A run that is still within its lease is not stale merely because it is old. Do not force it to failed. If a worker has lost its lease, its conditional renewal/finish must fail; a replacement worker recovers only after expiry.

## 5. Upgrade and rollback

- Stop all application processes before upgrading to or rolling back from a lease-aware runtime. Mixed-version rolling upgrades are unsupported.
- Take and verify a backup before changing application versions.
- Start only one process after the upgrade, inspect run/event history, and perform a harmless read-only smoke check.
- If rollback is needed, stop all processes first and restore only through the documented backup/restore workflow. Do not copy a live SQLite database while writers are active or hand-edit schema/lease columns.
- Keep the pre-upgrade backup until the restored version and workspace have been verified.

## 6. Recovery record

Record the following without secrets or private content:

| Field | Value |
| --- | --- |
| Operator / UTC date | |
| Application version / commit | |
| Host / OS | |
| Database path (redacted if needed) | |
| Backup path and verification result | |
| Clock/time-sync status | |
| Number of interrupted runs recovered | |
| Run IDs and sanitized event evidence | |
| Read-only smoke check | |
| Any side-effecting operation requiring manual reconciliation | |
| Final state (RECOVERED / BLOCKED / ESCALATED) | |

A successful restart is not proof that external side effects were reconciled. Mark the incident RECOVERED only after the database backup is verified, run/event state is consistent, and any potentially non-idempotent operation has been independently checked.
