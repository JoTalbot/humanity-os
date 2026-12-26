# OD-010 concurrent CPU telemetry preservation (R339)

**Status: research-harness reporting correction. No benchmark execution or production capacity claim.**

## Finding

The raw-input Python and Node runners already emitted process CPU user and
system time in microseconds. Serial samples retained those fields because
`run_one()` spreads the child's JSON record into its result. The concurrent
path did not: `run_concurrency()` built a result containing per-process RSS
and cgroup memory fields but discarded both CPU counters from every child.
This was a reporting gap, not a parser or runtime behavior defect.

## Change

The concurrency result now includes:

- `process_cpu`: one record per child with both valid counters, preserving
  repeat number and accepted/rejected outcome;
- `cpu_user_microseconds_total` and
  `cpu_system_microseconds_total`: sums across measured child processes;
- `cpu_measurement_count` and
  `cpu_measurement_missing_count`: explicit coverage accounting.

Counters must be non-negative integers and the acceptance outcome must be a
boolean; booleans-as-counters, malformed outcomes, and incomplete/malformed
pairs are not accepted. The concurrency-level accepted count also counts only
literal boolean `true` outcomes. A child that times out or exits before emitting its
telemetry is counted as missing rather than assigned zero CPU time.

## Interpretation

The totals are accumulated CPU time across processes. They are not wall-clock
elapsed time, CPU utilization, per-core percentages, or a production capacity
guarantee. Per-process RSS remains separate and is never summed into a
simultaneous-memory claim. CPU counters are child-process-wide and include
startup, input-file reading, parsing, canonicalization, and hashing.

## Validation boundary

Focused regressions cover two complete child measurements, missing
telemetry, boolean-counter and malformed-outcome rejection, per-child
preservation, aggregate arithmetic, and end-to-end wiring through
`run_concurrency()`. The existing child-runner test also asserts CPU fields survive
`run_one()`. Tests, Ruff, and the complete 18-shape × 5-repeat × 2-runtime
sweep were not executed in this connector-backed batch. Exact-head CI is
pending. No CPU, RSS, latency, throughput, concurrency-capacity, or production
limit result is claimed.

## Scope

Only the OD-010 research telemetry harness, focused research tests,
methodology documentation, and `BOARD.md` are changed. No production parser,
schema, runtime, API, authorization, persistence, dispatch, workflow,
deployment, release, or `main` changes. Agent 5 does not merge. T2 production
Outbox acceptance remains BLOCKED.
