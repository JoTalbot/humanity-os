# OD-010 dedicated cgroup experiment runbook

Status: research protocol; not a production capacity test.

## Why this gate exists

A path supplied through `OD010_CGROUP_MEMORY_PEAK_PATH` identifies a file to read or reset. It does not, by itself, prove that the benchmark harness or its child processes are members of the cgroup represented by that file. A valid reset can therefore still produce an irrelevant aggregate-memory observation if the workload runs elsewhere.

The telemetry harness currently verifies reset readback against pre-reset `memory.current` and `memory.peak`. That is necessary for attribution, but it is not sufficient to establish workload membership.

## Required preconditions

1. Use a disposable, dedicated cgroup-v2 leaf created specifically for one experiment. Never point the variable at the host/root cgroup or a cgroup shared with unrelated workloads.
2. Place the harness process in that leaf before starting Python. Children inherit the cgroup membership. Do not move unrelated processes into it.
3. Confirm the unified cgroup-v2 membership for the harness process from `/proc/self/cgroup` (or the equivalent process entry from the host) and resolve it against the cgroup2 mount. The resolved leaf must be the directory containing the configured `memory.peak`.
4. The harness performs a best-effort isolation preflight: `cgroup.procs` must contain only the harness PID, while `cgroup.stat` must report both `nr_descendants=0` and `nr_dying_descendants=0`. Missing, malformed, shared, or non-empty descendant metadata fails closed before any peak reset. This does not eliminate a time-of-check/time-of-use race if another actor can migrate processes or create descendants after the check.
5. Confirm the leaf exposes readable `memory.current` and `memory.peak`, and that the operator has permission to reset the peak. If any precondition is unavailable, do not set `OD010_CGROUP_MEMORY_PEAK_PATH`.
6. Keep the raw JSONL output and environment metadata together: commit SHA, OS/kernel, cgroup-v2 mount and leaf identity, Python/Node versions, worker count, repeat index, and whether reset verification succeeded.

## Execution and interpretation

- Run the same harness revision for both runtimes in the same disposable leaf, preferably as separate recorded experiment groups so that each group has a clean, independently verified high-water reset.
- A reset is accepted only when the pre-reset live usage and old peak are readable and the post-write readback is no greater than the pre-reset live usage and strictly below the old peak.
- A failed or unavailable reset, an unverified cgroup membership, or a shared/non-disposable cgroup makes aggregate peak memory **unattributable**. Preserve the raw observations, but do not label them as workload aggregate memory.
- The isolation preflight is a point-in-time guard, not a kernel-enforced reservation. Keep the experiment leaf private to the harness, prevent concurrent migration/creation, and discard the run if the environment cannot guarantee that operational isolation.
- Per-child `peak_rss_bytes` values remain separate process high-water marks. Do not sum them and describe the result as simultaneous aggregate RSS.
- The current launch barrier coordinates the workers immediately before child-process launch. It improves overlap but does not guarantee identical start times or a perfectly synchronized peak window.
- Repeat the full matrix; report individual samples and robust summaries (median and spread). Do not infer production limits from this synthetic parser workload.

## Current validation state

The telemetry consolidation was merged by PR #2140 at `8e120cbea6814f7b24bb2aed043f36abc385646b`. At the time of this note, exact-main CI run #51714689023 was still in progress. No full-checkout telemetry execution, JSONL dataset, verified dedicated-cgroup experiment, or production capacity measurement is claimed here.

## Implemented preflight and remaining validation gate

Before treating cgroup aggregate measurements as attributable, add a fail-closed preflight that proves the configured `memory.peak` belongs to the current process's cgroup-v2 leaf (including mount-root translation). If the mapping cannot be established, the harness should skip reset and mark aggregate memory unattributable rather than relying on the operator's path assertion alone.


## Mount mapping hardening follow-up

The R38 mountinfo decoder fix is merged. A follow-up research branch extracts membership-to-mount translation into a deterministic helper so it can be tested without relying on the host's /proc or cgroup namespace. The resolver rejects non-absolute membership/mount paths and parent traversal, and verifies that the resolved leaf remains beneath the resolved mount point after symlink resolution. Deterministic tests cover non-root mount-root translation, an unmappable membership, escaped mount-point names, and a symlink escape.

These tests validate path-mapping logic only. They do not prove that a real host cgroup namespace is delegated correctly, that a cgroup is disposable, or that aggregate memory measurements are attributable. The dedicated-cgroup experiment and full-checkout JSONL run remain pending.
The telemetry harness now resolves the configured path against the current process's cgroup-v2 leaf and checks that `cgroup.procs` contains only the harness PID and that `cgroup.stat` reports no visible or dying descendants. Any unavailable or inconsistent isolation metadata skips the reset and marks aggregate memory unattributable.

This check cannot prevent a privileged external actor from migrating processes or creating descendants immediately after preflight. A real experiment still requires a disposable leaf with controlled membership, followed by full-checkout synthetic fixtures, exact-head CI, and an isolated runtime measurement. No production limit is inferred.
## Follow-up implementation and validation gate

The fail-closed preflight is now implemented in `benchmarks/probe_od010_resource_telemetry.py`. It resolves the unified membership through the cgroup2 mount root, rejects the visible mount root (there is no child path proving a dedicated leaf), and accepts an explicit peak path only when it matches the resolved process leaf and its sibling `memory.current` is readable. It evaluates all visible cgroup2 mount views before accepting attribution: any view that exposes the membership as its mount root, or multiple distinct resolved leaf paths, causes a fail-closed result rather than selecting the first match.

A follow-up review also corrected mountinfo octal `\\134` decoding to produce exactly one literal backslash. Focused regressions cover this decoding, visible-root rejection, mount-root-relative mapping, and membership outside the visible mount.

The PR-head CI for the initial preflight change passed, but the post-merge push workflow was cancelled. The follow-up edge-case tests must pass on their exact PR head before this code is treated as validated. No full-checkout telemetry run, dedicated-cgroup reset, JSONL dataset, aggregate-memory measurement, or production capacity claim is asserted.
