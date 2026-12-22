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
3. **Injected application exception.** A RuntimeError raised after the first SELECT remains the primary exception; the session is closed.
4. **Connection closure.** Each completed/failed context is checked by attempting to use its connection and requiring sqlite3.ProgrammingError.

The context manager catches BaseException only to guarantee cleanup, then re-raises the same primary exception. If rollback or close also fails while another exception is active, the cleanup failure is attached with BaseException.add_note() rather than masking the original. On a normal exit, a rollback/close failure remains visible as a cleanup error. The fixture injects rollback failure and verifies that the original application exception remains primary and the connection is still closed. A second case injects both rollback and close failures while an application exception is active and verifies that both are attached as notes. A third case injects both failures on normal exit: rollback remains the primary cleanup error and the close failure is attached as a note. It does not retry reads on a second connection.

## Executed validation

Executed with the Python sqlite3 module against a temporary file-backed WAL database:

    PASS: snapshot stability, query-only rejection, application-exception preservation, dual cleanup precedence on error and normal exit, and close

The assertions passed for snapshot stability, visibility to a fresh reader, query_only rejection, exception propagation, and connection closure.

## Design implications

- Put session ownership in the orchestration layer, not individual stores.
- Start the deferred transaction and perform a real first SELECT before relying on snapshot pinning; BEGIN alone does not pin a WAL snapshot.
- Keep writes on a separate connection. A query-only session is not a write transaction and must not be upgraded to persist reasoning output.
- Attempt rollback and close on every exit path. When an application exception is active, keep it primary and annotate cleanup errors; on normal exit, preserve the first cleanup failure and annotate a later close failure. Store methods receiving a caller-owned connection must not close or roll it back.
- Keep provider/network calls outside the read transaction; this probe does not model cancellation latency, request deadlines, busy contention, or production workload.
- A real integration must add tests for open failure, read failure, cancellation, rollback failure, and write-phase failure, and must exercise open/read/cancellation/write failures and define the production adapter's cleanup-error policy, including close failures and cancellation semantics.

## Evidence boundary

This is a small SQLite lifecycle semantics probe, not a production throughput benchmark, not a real-schema test, and not proof that ReasoningEngine.run()/compare() use a shared snapshot. No production code, schema, authorization predicate, workspace isolation, WAL setting, or API behavior is changed.


## Acquisition and initialization failure extension

The probe also injects failures before the context manager yields a usable session:

1. Connection factory raises: the same exception object propagates; the factory is called once; no retry/fallback connection is opened.
2. `PRAGMA query_only = ON` raises: no `BEGIN` or SELECT is attempted; the acquired handle is closed.
3. `BEGIN` raises: no initial SELECT is attempted; the acquired handle is closed.
4. The first SELECT raises: the error propagates; rollback is attempted when a transaction exists; the acquired handle is closed.

The wrapper records every SQL statement attempted and asserts the exact prefix for each failure point. These checks specifically guard against silently continuing with a weaker connection or partially initialized session. They validate the research helper's current control flow only; they do not establish behavior of a production session factory or store adapter.

Run the same command:

    python benchmarks/prototype_read_session_failure_lifecycle.py

Evidence boundary: the extension is a deterministic fault-injection fixture over stdlib sqlite3. It is not an application integration test, a concurrent-load benchmark, or a production fail-closed guarantee.
