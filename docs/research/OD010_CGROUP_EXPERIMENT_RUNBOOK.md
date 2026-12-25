# OD-010 dedicated cgroup experiment runbook

Status: research protocol; not a production capacity test.

## Why this gate exists

A path supplied through `OD010_CGROUP_MEMORY_PEAK_PATH` identifies a file to read or reset. It does not, by itself, prove that the benchmark harness or its child processes are members of the cgroup represented by that file. A valid reset can therefore still produce an irrelevant aggregate-memory observation if the workload runs elsewhere.

The telemetry harness verifies reset readback against pre-reset `memory.current` and `memory.peak`. It also resolves the current process's unified cgroup-v2 membership through `/proc/self/cgroup` and translates that membership through the cgroup2 mount root from `/proc/self/mountinfo`. An explicit peak path is accepted only when it resolves to the `memory.peak` file in that exact process leaf and the sibling `memory.current` is readable.

## Required preconditions

1. Use a disposable, dedicated cgroup-v2 leaf created specifically for one experiment. Never point the variable at the host/root cgroup or a cgroup shared with unrelated workloads.
2. Place the harness process in that leaf before starting Python. Children inherit the cgroup membership. Do not move unrelated processes into it.
3. Confirm the unified cgroup-v2 membership for the harness process from `/proc/self/cgroup` and resolve it against the cgroup2 mount. The resolved leaf must be the directory containing the configured `memory.peak`.
4. Confirm the leaf exposes readable `memory.current` and `memory.peak`, and that the operator has permission to reset the peak. If any precondition is unavailable, do not set `OD010_CGROUP_MEMORY_PEAK_PATH`.
5. Keep the raw JSONL output and environment metadata together: commit SHA, OS/kernel, cgroup-v2 mount and leaf identity, Python/Node versions, worker count, repeat index, and whether reset verification succeeded.

The fail-closed membership/mount-root preflight is implemented in the merged research harness (PR #2156). The mountinfo octal escape decoder was corrected and regression-covered in merged PR #2160. These are harness safeguards, not evidence that a dedicated-cgroup experiment has been executed.

## Additional fail-closed gates discovered during review

The merged membership preflight is a necessary mapping check, but static inspection of the merged implementation found three remaining attribution gaps. Until the corresponding fixes are merged and validated, **do not treat an explicitly configured peak path as sufficient evidence of a dedicated experiment leaf**.

1. **Delegated mount-root equality.** The merged resolver rejects membership equal to the global mount root `/`, but a non-root delegated mount root can still map to an empty relative path and be accepted as the leaf. Reject `membership == mount_root` for every visible cgroup2 mount, not only when the mount root is `/`. Linux documents that cgroup namespaces expose a namespace root as the filesystem root and that delegated sub-hierarchies can be organized beneath a delegation boundary. See [cgroup v2: namespaces and delegation](https://docs.kernel.org/admin-guide/cgroup-v2.html). PRs #2162 and #2165 propose delegated-root rejection; the separate mapping-test PR #2168 should include the same regression before these changes are consolidated.

2. **Same-file-descriptor peak reset.** The merged harness resets `memory.peak` through `Path.write_text()` and reads it back through a separate `Path.read_text()`; those operations open different file descriptors. The kernel specifies that a reset affects subsequent reads through the same file descriptor. Therefore, this sequence does not establish the reset window it claims to verify. Keep one `r+` handle open across pre-reset read, write, readback, workload, and final peak read. PR #2168 contains a same-handle prototype and fake-handle regressions; until integrated, mark reset verification unavailable rather than attributing aggregate peak memory.

3. **Exclusive leaf membership.** Matching the harness path to a cgroup leaf does not prove that the leaf contains only the harness or that it has no descendants. A shared process or descendant can contaminate the aggregate high-water mark; resetting it can erase unrelated history. Require a point-in-time check of `cgroup.procs` and `cgroup.stat` (`nr_descendants == 0` and `nr_dying_descendants == 0`) before reset, while documenting the remaining time-of-check/time-of-use race. PR #2164 proposes this isolation preflight. A disposable leaf and operator-controlled membership stability remain required.

These are research-harness attribution defects, not production-runtime findings. The PRs above are open proposals, not merged guarantees. Do not run a full matrix with aggregate-memory attribution enabled until the three gates are reconciled into one reviewed implementation and exact-head CI passes.

## Execution and interpretation

- Run the same harness revision for both runtimes in the same disposable leaf, preferably as separate recorded experiment groups so that each group has a clean, independently verified high-water reset.
- A reset is accepted only when the pre-reset live usage and old peak are readable and the post-write readback is no greater than the pre-reset live usage and strictly below the old peak.
- A failed or unavailable reset, an unverified cgroup membership, or a shared/non-disposable cgroup makes aggregate peak memory **unattributable**. Preserve the raw observations, but do not label them as workload aggregate memory.
- Per-child `peak_rss_bytes` values remain separate process high-water marks. Do not sum them and describe the result as simultaneous aggregate RSS.
- The launch barrier coordinates workers immediately before child-process launch. It improves overlap but does not guarantee identical start times or a perfectly synchronized peak window.
- The cgroup peak includes the parent harness and all processes in the dedicated leaf, including baseline/runtime overhead. Report the raw peak and pre-run/current context; do not present it as parser-only memory or silently subtract a baseline.
- Repeat the full matrix; report individual samples and robust summaries (median and spread). Do not infer production limits from this synthetic parser workload.

## Current validation state

The telemetry consolidation was merged by PR #2140 at `8e120cbea6814f7b24bb2aed043f36abc385646b`. The fail-closed cgroup membership preflight was merged by PR #2156 at `4d0a3a144a3365361ee23d184d22a92d5a3edcc1`; mountinfo backslash decoding and focused regression coverage were merged by PR #2160 at `732851dcba36159206713e6ccd4c894722ed9e86`.

The checked-in telemetry driver has not been executed from a full checkout in this research round. No JSONL dataset, verified dedicated-cgroup experiment, aggregate-memory measurement, or production capacity measurement is claimed. A CI pass for the harness or its focused tests is not a substitute for running the full measurement matrix.

## Execution command

From a full checkout, with Python and Node.js available:

```sh
python benchmarks/probe_od010_resource_telemetry.py > od010-resource-telemetry.jsonl
```

For an attributable aggregate peak, run the process inside a disposable dedicated cgroup-v2 leaf and set `OD010_CGROUP_MEMORY_PEAK_PATH` to that leaf's `memory.peak`. Without that explicit, verified setup, any ambient high-water mark is observation-only and unattributable.

## Decision boundary

- No 256 KiB, depth-64, node-count, member-count, string-size, canonical-output, CPU, or concurrency limit is selected here.
- No production parser, envelope schema, authorization, identity binding, persistence, dispatch, or CI workflow is changed.
- OD-010 remains research-only. Owner approval and representative workload measurements are still required before normative limits are adopted.
