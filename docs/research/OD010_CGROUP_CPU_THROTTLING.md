# OD-010 cgroup-v2 CPU accounting and throttling probe

**Status: research prototype; no cgroup experiment has been executed and no CPU capacity claim is made.**

## Motivation

OD-010 currently records per-child process CPU time and memory telemetry. Those process counters do not explain whether a concurrent workload was constrained by the CPU controller. In a cgroup-v2 environment, `cpu.stat` exposes aggregate usage and this cgroup's own bandwidth-throttling counters, `cpu.stat.local` (when available) exposes local runqueue throttling that may include ancestor limits, and `cpu.max` describes the configured quota/period. These are distinct measurements: quota is configuration, usage is accumulated CPU time, and throttling counters describe different scopes.

## Prototype

`benchmarks/probe_od010_cgroup_cpu.py` is a bounded, read-only cgroup-v2 experiment:

- Reuses the existing OD-010 cgroup membership-to-mount resolver and refuses to run when a unique visible leaf cannot be resolved.
- Strictly parses `cpu.stat`, optional `cpu.stat.local`, and `cpu.max`; duplicate keys, malformed values, negative counters, missing required `cpu.stat` throttling counters, unavailable `cpu.max`, and invalid periods/quotas fail closed.
- Captures before/after snapshots and reports monotonic deltas. A counter decrease is reported as a reset and makes the result incomplete; negative deltas are never fabricated.
- Treats `cpu.stat.local` as stable only when its availability is unchanged across both snapshots. Missing at both snapshots is an unavailable optional metric; appearing or disappearing mid-run makes the experiment incomplete.
- Captures `cpu.max` before and after the worker interval. A quota/period change makes the result incomplete and both snapshots are reported, rather than attributing the interval to a single configuration.
- Runs 1–16 bounded CPU workers for a positive duration up to 30 seconds (default: one worker for two seconds), with timeout and child cleanup.
- Never writes or resets cgroup control files or counters.

Example, from a dedicated disposable cgroup-v2 leaf:

```sh
python benchmarks/probe_od010_cgroup_cpu.py --workers 4 --duration-seconds 3
```

## Measurement contract

- `cpu.max` quota divided by period is a configured CPU quota in CPU-equivalents, not observed utilization.
- `cpu.stat usage_usec` is aggregate cgroup CPU time and includes tasks in descendant cgroups.
- `cpu.stat`'s `nr_throttled` and `throttled_usec` are non-hierarchical: they count throttling caused by this cgroup's own bandwidth limit, not inherited ancestor throttling.
- `cpu.stat.local`'s `throttled_usec`, when present, measures throttling on this cgroup's runqueues and may include inherited ancestor bandwidth limits. If the file is unavailable, the probe reports that metric as unavailable, not zero.
- See the [Linux kernel cgroup-v2 CPU interface documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html#cpu-interface-files) for the kernel-defined scopes.
- The path resolver proves that the harness is in the resolved cgroup leaf, but cannot prove the leaf is exclusive or free of unrelated workloads. The operator must use a dedicated disposable leaf; output explicitly says exclusivity is not verifiable.
- Counter deltas are only meaningful for a stable cgroup whose counters were not reset or recreated between snapshots.
- A missing controller/file, unresolved leaf, parse failure, or counter decrease must not be interpreted as zero usage or zero throttling.
- Optional `cpu.stat.local` absence is non-fatal only when absent in both snapshots. A mid-run availability transition is an attribution gap and marks the experiment incomplete.
- The reported `cpu.max` is a before/after configuration pair. If it changes during the interval, the probe marks the result incomplete; it does not silently label the whole interval with the pre-run quota.

## Regression coverage

`tests/test_od010_cgroup_cpu.py` covers known/future `cpu.stat` fields, optional `cpu.stat.local` scope, duplicate/missing/malformed/negative values, unlimited and fractional `cpu.max` quotas, invalid quota/period values, monotonic deltas, and counter resets. These are deterministic parser tests; they do not simulate a kernel controller or prove live cgroup attribution.

## Regression coverage

The follow-up tests also cover `cpu.stat.local` absent at both snapshots, appearing/disappearing between snapshots, monotonic deltas and counter resets. A separate quota-stability assertion verifies that before/after `cpu.max` snapshots must match for a completed experiment.

## Limits and next gate

- This prototype does not change production parser/runtime/API/schema, workflows, Outbox, providers, deployment, release, or `main`.
- No host cgroup was created or modified, no CPU worker experiment was run, and no RSS/throughput/latency/capacity result is claimed.
- Exact-head CI, independent review, and a separately authorized experiment in a dedicated disposable cgroup are required before interpreting results.
- No production quota, worker count, SLO, or capacity limit is recommended.


## Per-cgroup CPU pressure (PSI) follow-up (R358)

The probe now optionally snapshots the resolved leaf's `cpu.pressure` file.
The parser requires the `some` line and accepts an optional `full` line;
each line must contain exactly `avg10`, `avg60`, `avg300`, and integer
`total` fields. Averages must be finite percentages in the inclusive
0–100 range. Duplicate lines/fields, unknown fields, malformed values, and
missing required `some` data fail closed.

The before/after rolling averages are retained as snapshots and are not
subtracted: they describe moving windows, not cumulative counters. Only
monotonic `total` microsecond counters are differenced. Optional-file absence
at both snapshots is reported as unavailable without fabricating zero; an
availability or line-set change, or a counter decrease, marks the experiment
incomplete. The PSI result is an independent signal from `cpu.stat` bandwidth
throttling. It describes per-cgroup CPU runqueue pressure and does not identify
a root cause or establish a production capacity/SLO threshold.

The cgroup-v2 PSI interface and line semantics follow the Linux kernel
documentation: https://docs.kernel.org/accounting/psi.html. No live cgroup
experiment was run for this follow-up.
