# OD-010 raw-input RSS and concurrency probe

**Status: research prototype; not executed in this connector-only batch. No capacity, performance, or production-limit claim is made.**

## Purpose

The existing 40-case resource sweep is an end-to-end conformance smoke test: its vector loader decodes the test document from a JSON string, re-encodes it, then parses/canonicalizes it. This new probe separates the raw input file from the vector wrapper and starts one child process per sample.

It currently exercises the Python raw-byte parser only. JavaScript parity is deliberately not claimed; the next iteration can add an equivalent Node child path after reviewing the measurement semantics.

## Run

From a full checkout:

```sh
python benchmarks/probe_od010_raw_rss_concurrency.py --samples 5 --workers 1 4 16
```

The script prints JSON Lines containing:

- environment and commit provenance;
- a separately measured interpreter/process startup baseline (never subtracted);
- repeated isolated raw-input samples for a small object, a near-256-KiB string document, and a 10,000-element shallow array;
- median and nearest-rank p95 end-to-end wall time and child `ru_maxrss`;
- concurrent worker completion counts, wall time, and available cgroup-v2 memory telemetry.

## Measurement semantics and caveats

1. The child reads the tested document directly from a raw UTF-8 file; it does not decode a vector wrapper.
2. `ru_maxrss` is the child's peak resident-set high-water mark. It includes interpreter startup, imports, parser, canonicalization, and hashing. It is not parser-only memory or allocation amplification.
3. Parent wall time includes process startup and child execution. The baseline is reported independently; subtracting it would be statistically unsound for these short, variable workloads.
4. The cgroup-v2 `memory.peak` value is a cgroup-lifetime high-water mark. The prototype does not reset it, because reset permissions and cgroup ownership are environment-dependent. The before/after delta is therefore explicitly marked **not attributable** to this run; it must not be represented as aggregate concurrent peak memory.
5. The concurrency phase launches all children before waiting. The result reports completed/failed workers and elapsed time, not throughput under a representative service workload.
6. Each concurrency worker wave shares one wall-clock timeout budget from the launch of the first child; the timeout is not multiplied by the number of workers. The p95 uses the nearest-rank definition, `ceil(0.95 × n)`, rather than selecting the maximum for some small sample sizes.
7. The corpus is synthetic and intentionally small. It does not represent production payload distributions, ASGI/HTTP buffering, queueing, authentication, persistence, or application-level concurrency.
8. A sample count of five is a starting point, not a statistical confidence guarantee. Retain raw JSONL output, host details, commit SHA, and runtime versions for any later comparison.

## Follow-up gates

- Execute from a full checkout on a documented Linux host and retain raw output.
- Add a JavaScript raw-input child path and compare accepted/rejected outcome plus canonical digest for identical bytes.
- Add a controlled cgroup-v2 measurement mode only where the experiment owns a dedicated cgroup and can safely reset its peak counter.
- Expand mixed nested/wide and malformed-input scenarios, and repeat on more than one host.
- Obtain independent review before interpreting results as capacity evidence.

No parser limit, production schema, API, authorization, identity binding, persistence, dispatch, workflow, or runtime behavior is changed. The 256-KiB and depth-64 values remain observational candidates only.
