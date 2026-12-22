# SQLite read-session acquisition and cancellation matrix

Status: standalone research fixture only. No production adapter or ReasoningEngine integration.

## Question

The earlier WAL lifecycle probes cover snapshot pinning and cleanup-error precedence after a session has started. This follow-up isolates three boundary cases that were not independently asserted: connection-open failure, failure during the first read that pins the snapshot, and cancellation-like control flow after acquisition.

## Run

```bash
python benchmarks/prototype_read_session_failure_matrix.py
```

## Scenarios

1. **Open failure:** the connection factory raises before ownership is acquired. The same exception object must propagate; there is no connection to close.
2. **First-read failure:** the connection opens and enters a transaction, but the first SELECT fails. The read-session owner must attempt rollback and close.
3. **Cancellation-like failure:** a custom `BaseException` subclass is raised inside the session. It must not be swallowed or replaced, and the connection must be closed.
4. **Normal exit:** the read transaction is rolled back and the owned connection is closed.

## Evidence boundary

This is deterministic fault injection around Python's sqlite3 API, not a load test, real-schema benchmark, production adapter validation, or proof of ReasoningEngine shared-snapshot behavior. It does not measure cancellation latency, busy contention, WAL checkpoint pressure, or provider/network interactions. The existing probes #752/#761 cover snapshot consistency and cleanup precedence; this file adds acquisition/read/cancellation boundary assertions without changing their implementation.

No production code, schema, ACL/workspace predicates, WAL defaults, API behavior, or CI workflow is changed. Full validation must be reported only for the exact PR head on which it runs.
