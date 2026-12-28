# OD-010 resource telemetry: failure-path regression coverage

**Status: research-harness hardening only. No benchmark result or production capacity claim.**

## Why this follow-up exists

The OD-010 telemetry driver launches independent Python and Node child processes, writes a raw input file for each sample, and optionally synchronizes concurrent launches with a barrier. The driver already has explicit subprocess deadlines and cleanup paths, but the existing focused tests covered cgroup-v2 path attribution and memory.peak reset semantics rather than the child-runner failure paths.

A timeout or barrier failure is not a parser acceptance result. It must remain a failed measurement, preserve enough context to diagnose the harness, and clean up its temporary raw input.

## Changes

The focused regression tests exercise:

- successful child execution: the child receives the exact raw bytes, the 60-second subprocess timeout is supplied, telemetry is propagated, and the temporary input is removed;
- child timeout: the outcome is explicitly rejected, timeout context is retained, and the temporary input is removed;
- non-zero child exit: stderr is retained as the diagnostic tail and the case is not counted as accepted;
- broken concurrency barrier: the case is marked failed and no child process is launched.

These are unit-level harness tests. They do not execute the full 18-shape × 5-repeat × 2-runtime serial sweep or the 1/4/16-worker concurrency matrix.

## Evidence boundary

- No standalone benchmark was run in this connector-backed batch.
- No RSS, CPU, throughput, latency, memory-amplification, or production-capacity measurement is claimed.
- Existing cgroup attribution checks remain unchanged; ambient/root cgroup high-water marks are not reset or attributed to the experiment.
- OD-010 remains research-only. No production parser, envelope schema, runtime, authorization, identity binding, persistence, dispatch, CI workflow, deployment, or release behavior changes.
- The next measurement step remains execution of the complete telemetry driver on a dedicated disposable cgroup, retaining raw JSONL, exact commit SHA, OS/architecture, runtime versions, and cgroup attribution status.
