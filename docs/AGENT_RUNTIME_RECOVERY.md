# Agent Runtime recovery runbook

## Scope and recovery model

The local Agent Runtime executes one explicitly requested tool invocation at a time. It is not an autonomous scheduler. A run in `running` state is protected by a worker-owned SQLite lease. The default lease is 60 seconds and the runtime renews it every 20 seconds while a tool is executing.

A process restart does **not** resume an interrupted tool call. During runtime initialization, and when run history is listed, expired runs (including legacy rows without lease metadata) are transactionally changed to `failed` with error code `interrupted`. A corresponding terminal audit event is appended. The next action is an explicit owner/operator decision to retry the original task; do not replay side effects automatically.

## Routine restart

1. Stop the HUMANITY OS process using the service manager or terminal that started it. Confirm that all processes using the database have stopped.
2. Preserve the active database and its SQLite sidecars. Do not delete, rename, or copy only the main database file while a process is active.
3. Start the service using the normal loopback-only command, for example:

   ```sh
   humanity-os --host 127.0.0.1 --port 8765
   ```

4. Runtime initialization performs lease recovery before accepting new invocations. If the service fails during startup, preserve logs and the database; do not repeatedly start competing workers against the same file.
5. After authentication, inspect `GET /v1/agents/runs` and the events for any interrupted run with `GET /v1/agents/events?run_id=<run-id>`. A recovered run should be `failed` with `error_code=interrupted` and a terminal `tool_invocation_failed` event.

The API is loopback-only. Keep it bound to `127.0.0.1` or `::1`; authentication does not authorize LAN or public exposure.

## Before upgrades or schema changes

- Stop **all** application workers before upgrading. Mixed-version rolling upgrades and concurrent old/new workers are unsupported.
- Create and verify a consistent backup before changing the installation or database.
- Keep the backup outside the active database path and protect it as sensitive workspace data.

Example plain SQLite backup and verification:

```sh
humanity-os --backup-to /secure/path/humanity-os-pre-upgrade.sqlite3
humanity-os --verify-backup /secure/path/humanity-os-pre-upgrade.sqlite3
```

Encrypted backup is available with `humanity-os --encrypted-backup-to PATH`; the passphrase is entered interactively and is not stored by the application. Losing it makes that backup unrecoverable. Verify encrypted backups with `humanity-os --verify-encrypted-backup PATH`.

## Interrupted runs and retry decisions

1. Confirm the run is terminal and inspect its audit events.
2. Determine whether the underlying tool could have completed an external side effect before interruption. Built-in tools currently perform local bounded reads or create a pending memory proposal; do not infer that an arbitrary future tool is safe to replay.
3. Review any pending memory proposal through the owner review workflow. A proposal is not approved memory.
4. Retry only through a new explicit invocation after confirming that repeating the operation is safe. The runtime does not provide automatic resume or exactly-once semantics for arbitrary future side effects.

If a run is still active, do not mark it failed manually or launch another worker to take it over. Allow the lease to expire, or stop all workers and restart the service so startup recovery can serialize the transition.

## SQLite and clock assumptions

Supported multi-process operation is limited to same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported.

Leases use the host's UTC wall clock without skew compensation. A forward clock step can expire leases early; a backward step can delay recovery. Keep host time synchronized. After a detected clock step, stop all workers and inspect active runs before restarting.

For database-busy, corruption, or unexpected migration errors: stop all workers, preserve the database and sidecars, capture the error output, and verify a separate backup copy. Do not delete SQLite WAL/SHM/journal files as a troubleshooting shortcut. Restore only through the documented guarded restore procedure, with a separate safety backup and explicit confirmation.

## Security boundaries

The runtime's static capability allowlists and lease fencing do not provide an OS sandbox. The runtime has no shell, arbitrary Python, unrestricted filesystem, network-fetch, or credential-access tool. Do not add such tools without a separate threat review and isolation design. Run the service as an unprivileged local user and keep the workspace directory private.
