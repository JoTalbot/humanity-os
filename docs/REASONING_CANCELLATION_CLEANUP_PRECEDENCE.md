# SQLite cancellation and cleanup-error precedence

Status: standalone research fixture only. It is not a production adapter or ReasoningEngine integration.

## Question

The existing lifecycle probes separately cover cancellation propagation and dual-cleanup precedence. This probe composes those conditions: when cancellation is already active and both rollback and close raise BaseException subclasses, does the cancellation object remain primary while both cleanup failures are visible and the underlying handle is released?

## Run

```bash
python benchmarks/prototype_cancellation_cleanup_precedence.py
```

## Assertions

- The exact `InjectedCancellation` object raised by the caller is the object observed outside the context manager.
- A rollback-time `KeyboardInterrupt` is attached as the first exception note.
- A close-time `SystemExit` is attached as the second exception note.
- The close wrapper closes the real sqlite3 handle before surfacing its injected cleanup error; the underlying handle is unusable afterward.
- Cancellation is neither swallowed nor replaced by cleanup failures.

## Evidence boundary

This is deterministic fault injection over Python's stdlib sqlite3 API. It checks the interaction of cancellation-like control flow with cleanup-error precedence only. It is not a timing/latency benchmark, concurrent-load test, real-schema test, production adapter validation, or proof of ReasoningEngine.run()/compare() shared-snapshot behavior. The wrapper deliberately raises after physically closing the handle so the probe can distinguish a reported close error from a leaked connection.

No production code, schema, ACL/workspace predicates, WAL defaults, CI workflow, or API behavior is changed. Full validation must be reported only for the exact PR head on which it runs.
