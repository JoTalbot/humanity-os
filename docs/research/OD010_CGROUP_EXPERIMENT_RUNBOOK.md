# OD-010 dedicated cgroup experiment runbook

Status: research protocol; not a production capacity test.

## Why this gate exists

A path supplied through `OD010_CGROUP_MEMORY_PEAK_PATH` identifies a file to read or reset. It does not, by itself, prove that the benchmark harness or its child processes are members of the cgroup represented by that file. A valid reset can therefore still produce an irrelevant aggregate-memory observation if the workload runs elsewhere.

The telemetry harness currently verifies reset readback against pre-reset `memory.current` and `memory.peak`. That is necessary for attribution, but it is not sufficient to establish workload membership.

## Required preconditions

1. Use a disposable, dedicated cgroup-v2 leaf created specifically for one experiment. Never point the variable at the host/root cgroup or a cgroup shared with unrelated workloads.
2. Place the harness process in that leaf before starting Python. Children inherit the cgroup membership. Do not move unrelated processes into it.
3. Confirm the unified cgroup-v2 membership for the harness process from `/proc/self/cgroup` (or the equivalent process entry from the host) and resolve it against the cgroup2 mount. The resolved leaf must be the directory containing the configured `memory.peak`.
4. Confirm the leaf exposes readable `memory.current` and `memory.peak`, and that the operator has permission to reset the peak. If any precondition is unavailable, do not set `OD010_CGROUP_MEMORY_PEAK_PATH`.
5. Keep the raw JSONL output and environment metadata together: commit SHA, OS/kernel, cgroup-v2 mount and leaf identity, Python/Node versions, worker count, repeat index, and whether reset verification succeeded.

## Execution and interpretation

- Run the same harness revision for both runtimes in the same disposable leaf, preferably as separate recorded experiment groups so that each group has a clean, independently verified high-water reset.
- A reset is accepted only when the pre-reset live usage and old peak are readable and the post-write readback is no greater than the pre-reset live usage and strictly below the old peak.
- A failed or unavailable reset, an unverified cgroup membership, or a shared/non-disposable cgroup makes aggregate peak memory **unattributable**. Preserve the raw observations, but do not label them as workload aggregate memory.
- Per-child `peak_rss_bytes` values remain separate process high-water marks. Do not sum them and describe the result as simultaneous aggregate RSS.
- The current launch barrier coordinates the workers immediately before child-process launch. It improves overlap but does not guarantee identical start times or a perfectly synchronized peak window.
- Repeat the full matrix; report individual samples and robust summaries (median and spread). Do not infer production limits from this synthetic parser workload.

## Current validation state

The telemetry consolidation was merged by PR #2140 at `8e120cbea6814f7b24bb2aed043f36abc385646b`. At the time of this note, exact-main CI run #51714689023 was still in progress. No full-checkout telemetry execution, JSONL dataset, verified dedicated-cgroup experiment, or production capacity measurement is claimed here.

## Implemented fail-closed attribution preflight

Before reading or resetting aggregate-memory counters, the harness now:

- Requires an explicit absolute `OD010_CGROUP_MEMORY_PEAK_PATH` ending in
  `memory.peak`; no ambient/root fallback is used.
- Requires exactly one unified `0::` membership and exactly one cgroup2 mount.
- Resolves the membership through the mount's reported root and decodes
  mountinfo octal escapes.
- Rejects mount-root selection, path traversal, mountpoint/leaf symlink escape,
  and a configured peak path that does not resolve to the exact leaf.
- Resolves `memory.current` and `cgroup.procs` and requires both to remain
  inside the same leaf.
- Confirms the current harness PID appears in `cgroup.procs` **before reading
  either memory counter**. Missing or ambiguous membership fails closed.
- Parses `memory.current` and `memory.peak` as non-negative integer counters
  before allowing the caller to attempt the peak reset.

The telemetry result records a concrete preflight reason. Aggregate peak memory
is only attributable after both this preflight and the existing reset-readback
check succeed. Per-child RSS remains separate from aggregate cgroup memory.

Deterministic tests cover valid mount-root translation, missing/ambiguous
membership, missing/multiple cgroup2 mounts, wrong/relative paths, root
selection, escaped mountinfo paths, mountpoint and counter symlink escapes,
invalid counters, and missing PID membership. The tests have been added but
have not been executed in a full checkout in this connector-only environment.

## Remaining isolation and validation gates

The preflight proves that the harness process is listed in the cgroup leaf at
inspection time and that the configured counters map to that leaf. It does
**not** prove that the leaf is exclusive to this experiment or contains no
unrelated processes. The operator must still create a disposable dedicated
leaf and keep unrelated workloads out. A full-checkout pytest/Ruff run,
exact-head CI, and a real dedicated-cgroup experiment remain pending. No
measurements, production capacity claims, or normative resource limits are
asserted.


## memory.peak descriptor semantics

The Linux kernel cgroup-v2 documentation specifies that `memory.peak` tracks
the maximum for the lifetime of the cgroup or since the most recent reset for
**that file descriptor**; a reset affects subsequent reads through the same
descriptor. See the [kernel cgroup-v2 memory interface documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-interface-files).

Accordingly, the telemetry harness opens `memory.peak` once in read/write mode
and keeps that descriptor open across baseline read, reset write, reset
readback, workload execution, and final peak read. Reset verification and the
final sample must use that same descriptor. Separate pathname-based
`write_text()` and `read_text()` calls are not valid evidence of a reset
because they open different descriptors.

Two deterministic tests cover the helper's same-descriptor reset/readback path
and a no-op reset that must remain unverified. These tests are added but have
not been run in a full checkout. No real cgroup reset or memory measurement
has been performed.
