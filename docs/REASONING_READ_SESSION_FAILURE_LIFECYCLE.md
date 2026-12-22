# SQLite read-session failure-lifecycle probe

Status: research prototype only; no production adapter or ReasoningEngine integration.

## Question

A shared read transaction is useful only if its owner reliably releases it. What happens when a request's read phase succeeds, attempts a forbidden write, or raises after pinning a WAL snapshot?

## Prototype

Run:

    python benchmarks/prototype_read_session_failure_lifecycle.py

The disposable fixture creates a WAL database and exercises:

1. **Normal exit with a concurrent writer.** The reader pins value 1; a separate writer commits value 2; the reader continues to observe 1; a fresh reader observes 2 after the session closes.
2. **Query-only violation.** An UPDATE through the read session raises sqlite3.OperationalError; the context still rolls back and closes.
3. **Injected application exception.** A RuntimeError raised after the first SELECT propagates unchanged; the session is rolled back and closed.
4. **Connection closure.** Each completed/failed context is checked by attempting to use its connection and requiring sqlite3.ProgrammingError.

The context manager uses nested try/finally so connection.close() still runs if rollback raises. It does not suppress application exceptions. It intentionally does not catch BaseException or retry reads on a second connection.

## Executed validation

Executed with the Python sqlite3 module against a temporary file-backed WAL database:

    PASS: snapshot stability, query-only rejection, exception cleanup, and close

The assertions passed for snapshot stability, visibility to a fresh reader, query_only rejection, exception propagation, and connection closure.

## Design implications

- Put session ownership in the orchestration layer, not individual stores.
- Start the deferred transaction and perform a real first SELECT before relying on snapshot pinning; BEGIN alone does not pin a WAL snapshot.
- Keep writes on a separate connection. A query-only session is not a write transaction and must not be upgraded to persist reasoning output.
- Use finally-based rollback/close on every exit path. Store methods receiving a caller-owned connection must not close or roll it back.
- Keep provider/network calls outside the read transaction; this probe does not model cancellation latency, request deadlines, busy contention, or production workload.
- A real integration must add tests for open failure, read failure, cancellation, rollback failure, and write-phase failure, and must assert the original exception is not accidentally masked by cleanup errors.

## Evidence boundary

This is a small SQLite lifecycle semantics probe, not a production throughput benchmark, not a real-schema test, and not proof that ReasoningEngine.run()/compare() use a shared snapshot. No production code, schema, authorization predicate, workspace isolation, WAL setting, or API behavior is changed.
