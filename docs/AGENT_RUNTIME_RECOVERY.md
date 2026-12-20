# Agent Runtime recovery runbook

This runbook covers interrupted local Agent Runtime invocations, expired worker leases, and safe recovery after a process or host interruption. It applies to the current same-host, single-SQLite deployment model only.

## Safety rules

- Keep the service loopback-only; do not expose the API through a reverse proxy or LAN.
- Stop **all** HUMANITY OS processes before restore, upgrade, or manual database maintenance.
- Do not edit `agent_runs`, `agent_events`, worker IDs, or lease timestamps directly in SQLite. Recovery is transactional and writes append-only audit events.
- Do not automatically replay an interrupted invocation. Inspect its outcome first; a tool may have completed an external or durable side effect before the process lost its lease.
- Multi-host workers, network filesystems, and mixed-version rolling upgrades are unsupported.
- Keep a verified, encrypted backup and its passphrase separate from the host.

## 1. Identify the run state

1. Confirm the service is responding locally and authenticate as the owner.
2. Read `GET /v1/agents/runs` and, for a relevant run, `GET /v1/agents/events?run_id=<run-id>`.
3. Correlate the run ID, agent ID, tool name, status, start/finish timestamps, and append-only events. Event details are deliberately allowlisted; raw tool arguments and results are not retained.
4. Treat `running` as active only while its lease is valid. A run marked `failed` with error code `interrupted` was recovered after its lease expired or was missing.

The API is authenticated and workspace-scoped. The current non-owner `/v1/*` gate remains enabled; this runbook assumes the local owner.

## 2. Recover an interrupted process

1. Stop the application process cleanly. If multiple local workers were started, stop all of them.
2. Check host health and time synchronization. Lease timestamps use the shared host's UTC wall clock without skew compensation.
3. If a clock step is suspected, do not restart workers immediately. Preserve the database and logs, verify system time, and inspect the run history before proceeding.
4. Restart the service using the normal local startup procedure. Runtime initialization transactionally recovers rows whose lease is missing or expired, marks them failed with `error_code='interrupted'`, and appends a `tool_invocation_failed` event.
5. Re-read run history and events. Confirm that the affected run is terminal and that unrelated, unexpired runs were not changed.

Recovery is idempotent and serialized with SQLite `BEGIN IMMEDIATE`; competing same-host processes cannot both record the same interrupted transition. Legacy running rows without lease metadata are treated as orphaned.

## 3. Decide whether to retry

- A recovered run is **not** automatically retried.
- Review the tool's declared side effects and available domain state before invoking it again.
- Read-only search/context tools can normally be re-invoked after confirming the prior run is terminal.
- `memory.propose` creates a pending proposal, not an approved memory. Before retrying, inspect pending proposals for a duplicate. Owner approval remains a separate action and is not available to the agent profile.
- If the outcome is ambiguous, preserve the current database and escalate for owner review rather than guessing or modifying audit rows.

A worker that no longer owns a live lease cannot renew or finish the run. Proposal creation and run completion are committed under one SQLite write transaction after the lease is revalidated, preventing a stale worker from committing that protected side effect.

## 4. Backup before repair or restore

With the service stopped, create and verify a consistent SQLite snapshot:

```bash
humanity-os --backup-to "$HOME/humanity-backups/knowledge-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
humanity-os --verify-backup "$HOME/humanity-backups/knowledge-YYYYMMDDTHHMMSSZ.sqlite3"
```

For encrypted backups, use the encrypted backup and verification commands documented in [Local development](LOCAL_DEVELOPMENT.md). Store the passphrase separately. Do not overwrite a known-good backup.

If a restore is required, use the documented restore command with a separate safety-backup path and explicit confirmation. Do not copy a live SQLite database file by hand; WAL state may be required for consistency. The CLI restore procedure stages and verifies the replacement and handles SQLite sidecars.

## 5. Upgrade and restart discipline

- Stop every application process before upgrading to a lease-aware version.
- Do not perform mixed-version rolling upgrades or run workers from different releases against the same database.
- Start one service instance first; verify health, owner authentication, and run history before returning normal use.
- Confirm that new invocations create a start event and reach a terminal state with the expected completion/failure event.
- If recovery repeats unexpectedly, stop workers, preserve a verified backup and diagnostic logs, check host clock stability and SQLite filesystem locking, and escalate. Do not lengthen leases or edit timestamps as an ad hoc fix.

## 6. Known limits

- The lease is process-owned, renewed periodically, and stored as UTC wall-clock time. Forward clock jumps can expire leases early; backward jumps can delay recovery.
- The runtime is designed for multiple processes on one host sharing a local SQLite database with reliable locking. Network filesystems and multi-host deployments are unsupported.
- Run/event exports preserve workspace audit data but intentionally omit worker IDs and lease expiry as operational fields. An imported workspace therefore does not restore an in-flight worker lease.
- Run history is bounded on listing; use the run ID to retrieve its event history. The runtime stores digests and allowlisted metadata, not raw invocation inputs/results.

See [AGENT_RUNTIME.md](AGENT_RUNTIME.md) for the capability model, lease semantics, API endpoints, and tool side-effect boundaries, and [LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md) for the supported backup/restore commands and loopback deployment constraints.
