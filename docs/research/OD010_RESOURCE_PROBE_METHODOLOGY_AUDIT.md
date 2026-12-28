# OD-010 resource-probe methodology audit

**Status: static research review only. No benchmark execution or capacity claim is made in this note.**

## Scope reviewed

Reviewed the merged OD-010 research harness on `main`:

- `benchmarks/probe_od010_resource_bounds.py`
- `benchmarks/probe_od010_json_conformance.py`
- `benchmarks/probe_od010_json_conformance.mjs`
- `benchmarks/od010_json_conformance_vectors.json`
- `docs/research/OD010_CROSS_RUNTIME_CONFORMANCE.md`
- `docs/research/OD010_PARSER_BOUNDARY_RESOURCE_CONTRACT.md`

The checked-in resource sweep contains 40 runtime/case executions:

| Dimension | Cases per runtime | Values |
|---|---:|---|
| Nesting depth | 7 | 63, 64, 65, 256, 1,024, 2,048, 4,096 |
| String payload size | 4 | 64 KiB, 256 KiB, 1 MiB, 4 MiB |
| Exact raw document size | 3 | 262,143, 262,144, 262,145 bytes |
| Shallow width | 6 | arrays and objects at 1k, 10k, 50k |
| **Total** | **20** | **40 across Python and JavaScript** |

Each case has a 30-second subprocess timeout. Since the sweep is serial, its theoretical timeout ceiling is 20 minutes (40 × 30 seconds), excluding setup and reporting. This is a worst-case bound, not an observed runtime.

## Findings

### 1. The current measurement is not parser-only RSS

Each case writes a temporary vector corpus where the tested raw JSON document is itself stored as a JSON string in the vector file. The runner then:

1. reads and parses the complete vector JSON file;
2. materializes the embedded document string;
3. encodes that string into raw UTF-8 bytes;
4. parses and materializes the input value;
5. creates canonical output bytes and computes SHA-256.

Consequently, process memory includes fixture decoding and multiple representations of the payload, not just the parser's working set. This is useful for measuring the end-to-end research harness, but it must not be presented as isolated parser memory amplification.

### 2. No memory or concurrency measurement exists yet

The probe records wall-clock elapsed time and accept/reject outcome. It does not record peak RSS, CPU time, allocation counts, or aggregate memory under concurrent requests. The current serial execution also cannot support a throughput or contention claim.

### 3. The byte and depth candidates are observational boundaries only

The exact raw-document cases measure behavior around 256 KiB; they do not enforce a 256 KiB cap. Similarly, the depth cases observe behavior around 64; they do not establish a parser-level depth limit. Width probes are important because shallow arrays and objects can still cause substantial allocation.

### 4. Timing includes process startup

The timer starts immediately before `subprocess.run`, so elapsed time includes interpreter startup, module loading, vector-file I/O, parsing, canonicalization, and hashing. The numbers are end-to-end per-case timings, not parser latency or an application SLO.

## Recommended next measurement design

Before choosing any production limit, run a separate measurement phase with:

1. **A raw-input child path:** place the tested wire document in a raw file and feed it directly to a child harness. Avoid wrapping the payload inside a JSON vector string for the memory experiment.
2. **A startup baseline:** measure an empty child process using the same Python/Node launch path, and report it separately rather than silently subtracting it.
3. **Repeated samples:** collect at least 5 runs per case and report median and p95; retain raw samples and runtime versions.
4. **Memory telemetry:** record per-process peak RSS for isolated cases. On Linux, use a documented `/usr/bin/time -v` or `/proc` method and state its measurement semantics.
5. **Concurrency matrix:** run 1, 4, and 16 simultaneous workers with a fixed corpus; record aggregate cgroup-v2 `memory.peak`, wall time, and completed cases. Do not sum per-process maxima and call that simultaneous peak memory.
6. **Separate dimensions:** keep depth, raw bytes, width/member count, string size, and malformed-input rejection as independent axes. Include mixed nested/wide inputs after the single-axis baselines.
7. **Exact-head provenance:** record commit SHA, OS/architecture, Python and Node versions, command, and complete output. A repository CI pass is not evidence that a standalone research probe was executed unless the workflow explicitly invokes it.

A dedicated child harness can be introduced as a research-only follow-up without changing production parser behavior. The present probe should remain intact as an end-to-end conformance/resource smoke test until the new measurement path is independently reviewed.

## Decision boundary

- No 256 KiB, depth-64, node-count, member-count, string-size, canonical-output, CPU, or concurrency limit is selected here.
- No production parser, envelope schema, authorization, identity binding, persistence, dispatch, or CI workflow is changed.
- OD-010 remains research-only. Owner approval and representative workload measurements are still required before normative limits are adopted.

## Raw-input telemetry follow-up (implemented, not executed)

The follow-up harness is now checked in:

- `benchmarks/probe_od010_resource_telemetry.py`
- `benchmarks/probe_od010_json_conformance.py --raw-input <path>`
- `benchmarks/probe_od010_json_conformance.mjs --raw-input <path>`

The raw-input mode reads the wire document directly from a file and bypasses the JSON-vector wrapper. It reports input/canonical byte counts, SHA-256, child-process peak RSS, and CPU time. Python uses `resource.getrusage(RUSAGE_SELF).ru_maxrss` (KiB on Linux); Node uses `process.resourceUsage().maxRSS` (KiB). The parent still reports end-to-end elapsed time, which includes process startup and file I/O. The separate startup baseline is reported rather than subtracted.

The telemetry driver runs 18 independent input shapes (depth 63/64/65/256/1024; 64 KiB/256 KiB/1 MiB/4 MiB string payloads; exact raw-document sizes around 256 KiB; wide arrays and objects at 1k/10k/50k) five times per runtime. The concurrency phase runs a 50k-member object at worker counts 1/4/16, with five repetitions per runtime and worker count. Each worker writes its input before waiting at a shared barrier immediately before process launch, reducing start skew and increasing overlap. Concurrency records retain each child process's peak RSS values as separate observations; they are not summed or substituted for aggregate cgroup peak. Python and Node CPU counters are emitted in microseconds for direct comparison. This is a measurement plan, not a claim that the measurements have run.

### Concurrency memory caveat

The driver reads cgroup-v2 `memory.current` and `memory.peak` when available. It **never resets an ambient/root cgroup high-water mark**. To obtain an attributable aggregate peak, run it inside a dedicated disposable cgroup and explicitly set `OD010_CGROUP_MEMORY_PEAK_PATH` to that cgroup's `memory.peak` file; the harness then resets only that explicitly selected file before each concurrency sample. Without this opt-in, the reported peak is an ambient lifetime high-water mark and must not be attributed to the experiment. If the cgroup files are inaccessible, aggregate peak memory is unavailable. Per-process RSS maxima must not be summed and described as simultaneous aggregate RSS.

### Execution and interpretation

From a full checkout, run:

```sh
python benchmarks/probe_od010_resource_telemetry.py > od010-resource-telemetry.jsonl
```

Retain the complete JSONL output with commit SHA, OS/architecture, Python/Node versions, cgroup configuration, and command. The harness has not been executed in this connector-only batch; no RSS, CPU, concurrency, latency, or capacity result is claimed. Its output is research evidence only and does not select or enforce any OD-010 production limit.


## R339 concurrent CPU telemetry correction

Static inspection found that the raw-input child runners already emitted
`cpu_user_microseconds` and `cpu_system_microseconds`, and the serial
`run_one()` records preserved those fields. The concurrency aggregator,
however, retained only each child's RSS fields and silently discarded CPU
counters. That made the concurrency JSONL incomplete despite the runner-level
CPU instrumentation.

R339 adds a `process_cpu` array to each concurrency result, retaining the
repeat identifier, acceptance outcome, and both CPU counters for every child
that emitted a complete non-negative integer pair. It also emits
`cpu_user_microseconds_total`, `cpu_system_microseconds_total`,
`cpu_measurement_count`, and `cpu_measurement_missing_count`. Missing or
malformed counters are not converted to zero; they remain visible through the
missing count. Boolean values are rejected as counters even though Python
treats `bool` as an `int` subclass.

The totals are sums of CPU time across child processes. They are not elapsed
wall time, CPU utilization, a per-core percentage, or a capacity/SLO result.
Per-process RSS remains a separate list and is not summed. No benchmark was
executed in this batch, so no numerical performance or capacity result is
claimed.
## Concurrency telemetry refinement (implemented, not executed)

A follow-up refinement aligns concurrent child launches with a shared barrier after each worker has prepared its raw-input file. The concurrency matrix now repeats each runtime/worker-count combination five times and records the individual child peak-RSS values alongside cgroup aggregate peak. The cgroup reset is read back and recorded; it is counted as verified only when both pre-reset `memory.current` and `memory.peak` are available, and the post-reset readback is no greater than the pre-reset live-usage sample and strictly below the prior high-water mark. A successful write or a readback merely no greater than the old peak is insufficient, because a no-op could otherwise be misclassified as a reset. Missing baselines or ambiguous readback fail closed and leave the aggregate peak unattributed. Python CPU counters are normalized from seconds to microseconds to match Node's `process.resourceUsage()` units.

The barrier reduces launch skew but does not guarantee identical parser start timestamps: process creation and scheduler dispatch still vary. The cgroup metric remains attributable only inside a dedicated disposable cgroup with the explicit environment variable. No benchmark has been executed as part of this change, and no resource limit or capacity claim follows from the harness update.
