# Agent Runtime process-crash atomicity regression

The process-crash regression in
`tests/test_agent_runtime_process_crash_atomicity.py` exercises a harder failure
boundary than terminating an idle worker:

1. A separate Linux worker starts a workspace-scoped Agent Runtime invocation.
2. The worker inserts a pending memory proposal and its audit/authorship rows
   through the live-lease transaction.
3. The worker signals the parent after the insert, while the SQLite transaction
   is still open and before the invocation can commit.
4. The parent forcibly terminates the worker process.
5. After the run lease expires, a fresh `AgentRuntimeStore` performs scoped
   recovery and records exactly one interrupted terminal event.
6. The test verifies that the proposal and its memory audit event were rolled
   back, while the Agent Runtime run is marked `failed/interrupted`.

This validates SQLite rollback after abrupt process death on the Linux CI host.
It does not establish multi-host, network-filesystem, power-loss, or storage-device
failure guarantees. The existing same-host/local-SQLite deployment boundary
continues to apply. The test does not change collaborator access or the
fail-closed non-owner `/v1/*` authorization boundary.
