# SQLite read-session cleanup precedence matrix

Status: standalone research fixture; no production adapter or ReasoningEngine integration.

## Question

The earlier lifecycle probes covered individual acquisition/read failures, normal-exit cleanup precedence, and cancellation with simultaneous rollback/close failures. This matrix checks the cross-product that matters for cleanup ordering: does an already-active body exception remain primary, and on normal exit does the first cleanup failure remain primary while later cleanup still runs?

## Run

```bash
python benchmarks/prototype_read_session_cleanup_matrix.py
```

Expected output:

```
PASS: cleanup precedence matrix; first failure retained; all handles closed
```

## Cases

| Exit path | Rollback | Close | Expected primary | Additional notes |
|---|---|---|---|---|
| Normal | succeeds | succeeds | none | none |
| Normal | fails | succeeds | rollback error | none |
| Normal | succeeds | fails | close error | none |
| Normal | fails | fails | rollback error | close error |
| Body raises | fails | succeeds | exact body exception | rollback error |
| Body raises | succeeds | fails | exact body exception | close error |
| Body raises | fails | fails | exact body exception | rollback, then close |

Every case also verifies that the owned underlying sqlite3 connection is physically closed and unusable after context exit, including when the wrapper reports a close-time exception.

## Interpretation

- On exceptional exit, cleanup failures are secondary diagnostics; the exact body exception object must survive.
- On normal exit, rollback is attempted before close. If rollback fails, it remains the primary cleanup error; close is still attempted and any close failure is attached as a note. If rollback succeeds and close fails, close is the surfaced error.
- Cleanup order is observable and deterministic in this fixture; it does not imply that every production session helper uses this exact policy.

## Evidence boundary

This is deterministic fault injection over Python's stdlib sqlite3 API. It is not a load/latency benchmark, concurrency test, real-schema test, production adapter validation, or proof of ReasoningEngine.run()/compare() snapshot behavior. The wrapper closes the real handle before raising its injected close error so the test distinguishes a reported close failure from a leaked handle.

No production code, schema, ACL/workspace predicates, WAL defaults, CI workflow, or API behavior is changed. The `agent-5/**` branches are excluded by the current pull_request workflow filter; lack of a workflow run is not a green CI result.
