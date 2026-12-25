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

## Follow-up implementation gate

Before treating cgroup aggregate measurements as attributable, add a fail-closed preflight that proves the configured `memory.peak` belongs to the current process's cgroup-v2 leaf (including mount-root translation). If the mapping cannot be established, the harness should skip reset and mark aggregate memory unattributable rather than relying on the operator's path assertion alone.


## Implemented fail-closed attribution preflight (2026-12-25)

The OD-010 telemetry harness now requires an explicit `OD010_CGROUP_MEMORY_PEAK_PATH` and verifies all of the following before reading or resetting the peak: exactly one unified `0::` membership, exactly one cgroup-v2 mount, membership beneath the mount's reported root, correct mount-root-to-mountpoint translation, a non-root resolved leaf, and a configured `memory.peak` whose resolved parent is that exact leaf with a readable `memory.current`. Missing or ambiguous proc metadata, inaccessible paths, root-cgroup selection, and mismatches fail closed. Ineligible aggregate-memory observations are not read or reset and carry an explicit attribution reason in JSON output.

A deterministic test module covers matching leaves, unconfigured paths, mismatched leaves, root rejection, ambiguous membership, missing mounts, and non-root mount-root translation. These are source changes only until executed in a full checkout; no real cgroup reset or aggregate-memory measurement is implied.


## Fail-closed attribution preflight implementation (2026-12-25)

The telemetry harness now requires an explicit absolute `OD010_CGROUP_MEMORY_PEAK_PATH`. Before reading or resetting it, the harness parses exactly one unified `0::` membership and exactly one cgroup-v2 mount from proc metadata, translates the membership through the mount's reported root, resolves the resulting leaf, and verifies that the configured `memory.peak` and readable `memory.current` are files in that exact non-root leaf. Symlink resolution must remain beneath the cgroup2 mount. Missing, malformed, ambiguous, inaccessible, mismatched, root, or escaped paths fail closed: no aggregate peak is read or reset.

JSONL now separates the raw peak observation from `cgroup_memory_peak_attributable_bytes`, which is populated only after a verified reset. A preflight success without a verified reset is not promoted to an attributable sample.

Deterministic tests cover matching and mismatched leaves, unconfigured and relative paths, root rejection, ambiguous membership, missing mount/current file, membership outside a mount root, wrong filename, mount-root translation, and mountinfo escaped spaces. These tests are added but have not been executed in a full checkout in this connector-only environment.
