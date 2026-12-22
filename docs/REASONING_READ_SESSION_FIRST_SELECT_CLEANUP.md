# Initial SELECT failure and cleanup precedence

Status: research-only SQLite fixture; no production adapter or ReasoningEngine integration.

## Question

The acquisition-failure probe establishes that a first-SELECT error aborts session creation and closes the acquired connection. The earlier cleanup probe establishes that rollback/close failures do not mask an exception raised after the session has been yielded. This experiment checks the boundary between those cases: what happens when the initial SELECT itself fails and both rollback and close also report errors?

## Reproduction

Run:

    python benchmarks/prototype_read_session_first_select_cleanup.py

The fixture creates a temporary SQLite database and injects three failures in one acquisition path:

1. The first SELECT raises a `LookupError`.
2. Rollback raises an `OSError`.
3. Close closes the underlying sqlite3 handle and then raises an `OSError`.

Expected result:

    PASS: first-SELECT failure remains primary; rollback/close failures are annotated; underlying connection is closed

The test verifies that the initial-read error remains the propagated exception, both cleanup errors are present in its `__notes__`, and the underlying SQLite handle is unusable after exit.

## Finding

The cleanup-precedence contract must cover failures before the context manager yields, not only exceptions raised by the caller inside the yielded session. In this fixture, the first-SELECT exception remains primary while rollback and close failures are attached as notes; the underlying connection is closed.

This is a narrow semantics check of a standalone helper. It does not prove the production session factory has the same exception structure, nor does it validate cancellation, real-schema access predicates, ReasoningEngine.run()/compare(), or concurrent workload behavior.

## Safety and evidence boundary

- Standard-library sqlite3 and a temporary database only.
- No production code, schema, authorization predicates, workspace isolation, WAL defaults, CI workflow, or API behavior changed.
- No throughput or production reliability claim is made.
