# SQLite setup failure and cleanup precedence

Status: research-only semantics probe; no production adapter or ReasoningEngine integration.

## Question

The acquisition probes cover setup failures when cleanup succeeds, while the first-SELECT probe covers simultaneous primary and cleanup failures after the setup statements. This experiment tests the earlier setup boundary itself: does a PRAGMA or BEGIN failure remain primary when cleanup also fails?

## Reproduction

Run:

    python benchmarks/prototype_read_session_setup_cleanup.py

The fixture injects two paths:

1. `PRAGMA query_only = ON` fails before a transaction begins; close then closes the underlying SQLite handle and raises.
2. `BEGIN` takes effect and then reports a setup error; rollback and close both raise, with close still closing the underlying handle.

Expected result:

    PASS: setup failure remains primary; applicable rollback/close failures are annotated; acquired SQLite handles are closed

The assertions check the exact attempted SQL sequence (no later SELECT or retry), preservation of the setup `RuntimeError`, presence of applicable cleanup errors in `__notes__`, and actual handle closure.

## Finding

Cleanup precedence must also be verified for failures during session setup, not inferred solely from first-SELECT or post-yield failures. For the two injected paths, the setup error remains primary and cleanup failures are attached as notes. The wrapper closes the underlying handle even when its close method reports an error.

## Evidence boundary

- Uses standard-library sqlite3 and a temporary database.
- Exercises a standalone context-manager model, not the production session implementation.
- Does not establish cancellation behavior beyond the injected exception paths, production authorization/workspace predicates, WAL retention, ReasoningEngine integration, or performance.
- No production code, schema, CI workflow, API behavior, or security policy is changed.
