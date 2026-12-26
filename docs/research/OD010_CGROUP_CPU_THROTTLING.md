# OD-010 cgroup-v2 CPU accounting and throttling probe

**Status: research prototype; no cgroup experiment has been executed and no CPU capacity claim is made.**

## Motivation

OD-010 currently records per-child process CPU time and memory telemetry. Those process counters do not explain whether a concurrent workload was constrained by the CPU controller. In a cgroup-v2 environment, `cpu.stat` exposes aggregate usage and throttling counters, while `cpu.max` describes the configured quota/period. These are distinct measurements: quota is configuration, usage is accumulated CPU time, and throttling counters describe controller enforcement.

## Prototype

`benchmarks/probe_od010_cgroup_cpu.py` is a bounded, read-only cgroup-v2 experiment:

- Reuses the existing OD-010 cgroup membership-to-mount resolver and refuses to run when a unique visible leaf cannot be resolved.
- Strictly parses `cpu.stat` counters and `cpu.max`; duplicate keys, malformed values, negative counters, missing required throttling counters, unavailable `cpu.max`, and invalid periods/quotas fail closed.
- Captures before/after snapshots and reports monotonic deltas. A counter decrease is reported as a reset and makes the result incomplete; negative deltas are never fabricated.
- Runs 1–16 bounded CPU workers for a positive duration up to 30 seconds (default: one worker for two seconds), with timeout and child cleanup.
- Never writes or resets cgroup control files or counters.

Example, from a dedicated disposable cgroup-v2 leaf:

```sh
python benchmarks/probe_od010_cgroup_cpu.py --workers 4 --duration-seconds 3
```

## Measurement contract

- `cpu.max` quota divided by period is a configured CPU quota in CPU-equivalents, not observed utilization.
- `cpu.stat usage_usec` is aggregate cgroup CPU time and includes every task in that cgroup during the sample.
- `nr_throttled` and `throttled_usec` are cgroup controller counters; their interpretation follows the kernel's cgroup-v2 accounting semantics.
- The path resolver proves that the harness is in the resolved cgroup leaf, but cannot prove the leaf is exclusive or free of unrelated workloads. The operator must use a dedicated disposable leaf; output explicitly says exclusivity is not verifiable.
- Counter deltas are only meaningful for a stable cgroup whose counters were not reset or recreated between snapshots.
- A missing controller/file, unresolved leaf, parse failure, or counter decrease must not be interpreted as zero usage or zero throttling.

## Regression coverage

`tests/test_od010_cgroup_cpu.py` covers known/future `cpu.stat` fields, duplicate/missing/malformed/negative values, unlimited and fractional `cpu.max` quotas, invalid quota/period values, monotonic deltas, and counter resets. These are deterministic parser tests; they do not simulate a kernel controller or prove live cgroup attribution.

## Limits and next gate

- This prototype does not change production parser/runtime/API/schema, workflows, Outbox, providers, deployment, release, or `main`.
- No host cgroup was created or modified, no CPU worker experiment was run, and no RSS/throughput/latency/capacity result is claimed.
- Exact-head CI, independent review, and a separately authorized experiment in a dedicated disposable cgroup are required before interpreting results.
- No production quota, worker count, SLO, or capacity limit is recommended.
