# OD-010 failure-path cleanup regressions

**Scope:** research-harness tests only. This follow-up closes the non-blocking review gap recorded on PR #2684.

## Regression coverage

The focused tests now verify temporary raw-input cleanup on every exercised `run_one()` exit path:

- successful child execution;
- bounded subprocess timeout;
- non-zero child exit, while preserving the stderr diagnostic;
- broken concurrency start barrier, without launching a child process.

For the non-zero exit, the test captures the actual path passed to the child runner and verifies it no longer exists after the result is returned. For the broken barrier, the test wraps `NamedTemporaryFile` to capture the path before the barrier raises, then verifies cleanup and separately asserts that subprocess launch never occurs.

The implementation already unlinks the raw input in its `finally` block. This batch strengthens the regression contract; it does not change runtime behavior.

## Validation and evidence limits

- GitHub Contents inspection/edit only; no local checkout was available.
- pytest and Ruff were not run in this batch.
- The full OD-010 serial/concurrency sweep was not run.
- No RSS, CPU, latency, throughput, memory-amplification, capacity, or production-readiness result is claimed.
- Exact-final-head CI must be observed independently; absence of an Actions run is not a pass.

## Safety boundary

Only the focused test module, this research note, and `BOARD.md` are changed. No production parser, schema, API, runtime, authorization, persistence, dispatch, workflow, deployment, release, or `main` changes. No CI dispatch/rerun, provider calls, external delivery, or merge. Agent 5 does not merge.
