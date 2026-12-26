# OD-010 CPU telemetry missingness by execution stage (R345)

**Status: research-harness observability improvement. No benchmark execution or production capacity claim.**

## Finding

R344 separated missing CPU measurements by the child's acceptance value. That is useful outcome context, but it does not distinguish why a child record was unavailable. In particular, a rejected parser result, a non-zero child exit, a subprocess timeout, a failed launch barrier, malformed child output, and a process-launch error are materially different observation paths.

## Change

The research runner now attaches a bounded `measurement_outcome` label to each execution result:

- `child-completed`: the child exited successfully and emitted parseable JSON; CPU counters may still be absent or malformed;
- `child-exit-nonzero`: the child process returned a non-zero exit status;
- `subprocess-timeout`: the bounded child execution deadline expired;
- `start-barrier-failure`: the concurrent launch barrier failed before child launch;
- `child-output-invalid`: stdout did not contain the expected parseable record;
- `child-output-decode-error`: captured output could not be decoded as text;
- `process-launch-error`: the operating system rejected process launch or execution.

The aggregate adds `cpu_measurement_missing_by_execution_outcome`. It counts only records without a valid user/system CPU counter pair. Unknown or absent labels are placed in `outcome-unclassified`. The bucket sum is checked against the existing missing-measurement count in regression coverage.

## Interpretation limits

These labels identify the harness-observed execution stage, not the underlying root cause inside the operating system, runtime, scheduler, or child process. `child-completed` with missing counters means the child record completed but did not provide a valid counter pair; it does not explain why. Acceptance-based and execution-stage breakdowns are complementary, not interchangeable.

## Validation boundary

Focused regressions cover each principal execution outcome, unknown-label fail-safe bucketing, and exact missing-count reconciliation. Repository pytest/Ruff, full OD-010 sweep, and runtime benchmark were not executed in this connector-backed batch. No CPU, RSS, latency, throughput, concurrency-capacity, or production-limit result is claimed.

## Scope

Only the OD-010 research telemetry harness, focused research tests, this note, and `BOARD.md` changed. No production parser, schema, runtime, API, authorization, persistence, workflow, deployment, release, or `main` changes. Agent 5 does not merge. T2 production Outbox acceptance remains BLOCKED.
