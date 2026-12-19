# Agent Runtime recovery runbook

This runbook is the operational procedure for interrupted Agent Runtime invocations. It complements [the runtime design and recovery notes](AGENT_RUNTIME.md).

## Safety rule

**Do not automatically replay an interrupted invocation.** A worker can stop after performing an effect but before recording completion. The runtime can recover its lease and audit state, but cannot establish whether an arbitrary tool effect happened.

## Procedure

1. Stop routing new invocations to the service.
2. Stop all application workers using the normal process supervisor. Confirm that no older process remains attached to the active database.
3. Create and verify a consistent SQLite backup using the [local backup procedure](LOCAL_DEVELOPMENT.md#sqlite-backup). Protect the backup as personal data.
4. Confirm that the host clock is synchronized to UTC. Lease expiry is evaluated against the host wall clock; there is no clock-skew compensation.
5. Start one application process against the intended database. Store initialization performs transactional recovery under `BEGIN IMMEDIATE`.
6. Review run history and events. Legacy running rows without lease metadata and rows whose lease expiry is at or before current UTC time are marked `failed` with `error_code=interrupted`; the failure event is appended in the same transaction.
7. For each interrupted run, assess whether the tool could have produced an effect before interruption. Retry only after an owner explicitly decides it is safe; use a new invocation rather than altering old audit records.
8. Verify health and complete a harmless read-only smoke check before restoring normal traffic.

Recovery is also invoked before a new run starts and when run history is listed. SQLite write locking serializes concurrent recovery attempts by supported same-host workers.

## Clock anomalies

A forward clock step may expire leases prematurely; a backward step may delay recovery. If a clock step is detected, stop all workers, preserve the database, inspect active runs and their events, and wait until time synchronization is stable before restarting. Do not edit lease timestamps manually to force a run to appear live.

## Supported deployment boundary

Only same-host processes sharing one local SQLite database on a filesystem with reliable locking are supported. Multi-host operation, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all processes before upgrading. If database migration or recovery fails, keep the service unavailable and investigate; do not bypass the fail-closed recovery path or silently initialize a replacement database.

## Completion record

Record the maintenance window, database identity, backup verification, interrupted run IDs reviewed, retry decisions and smoke-check result in the operator's change record. Do not copy raw invocation arguments/results or secrets into that record.
