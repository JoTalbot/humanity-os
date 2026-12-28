# Research: summed worker RSS versus PSS attribution

## Question

When several independent workers map the same file-backed pages, how much does summing per-process RSS overstate the memory attributed by proportional set size (PSS)?

This isolates the accounting caveat identified during review of the multi-worker upload probe. It does not model an application server or claim a production memory total.

## Method

Run:

```sh
python benchmarks/benchmark_process_rss_pss.py \
  --shared-mib 16 --private-mib 4 --worker-processes 2 --repeats 3
```

The Linux-only, standard-library probe starts independent workers with the `spawn` start method. Each worker maps the same temporary file read-only, hashes the mapping to verify that all pages are read, allocates and touches a private bytearray, then waits at a release barrier. The parent samples each worker's `/proc/<pid>/smaps_rollup` while all allocations remain live.

The report includes per-worker aggregate RSS and PSS, baseline-subtracted RSS/PSS deltas, private/shared page totals, and payload integrity. RSS counts a shared mapped page in each process; PSS apportions it among the processes mapping that page. PSS is therefore more suitable than summed RSS for proportional attribution across this worker set, but it is not a cgroup or whole-machine memory total.

## Executed observation

Environment: Linux, Python 3.13.5; 2 spawned workers; each maps the same 16 MiB file and holds 4 MiB of touched private memory; 3 fresh-process repetitions.

| Metric | Median |
|---|---:|
| Summed worker RSS delta from per-worker baseline | 40.19 MiB |
| Summed worker PSS delta from per-worker baseline | 24.08 MiB |
| RSS/PSS delta ratio | 1.67× |
| Payload integrity | 3/3 samples verified |

Across the three samples, RSS delta was 40.19–40.20 MiB and PSS delta was 24.01–24.11 MiB. All workers exited cleanly. The shared-file SHA-256 matched in every worker and every sample.

The synthetic 16 MiB shared mapping is counted in each worker's RSS but apportioned across mappings in PSS. The measured gap is consistent with that accounting distinction; it is not a claim that the service's real worker memory would differ by the same amount.

## Interpretation

- Do not label the sum of worker `VmRSS` as unique physical RAM or process-tree PSS.
- For a multi-worker memory study, report the metric explicitly: summed RSS is a conservative process-accounting envelope that may count shared pages repeatedly; summed PSS proportionally apportions mapped shared pages.
- Keep private-memory and shared-memory fields visible where available. A single aggregate number hides the reason for divergence.
- The baseline-subtracted delta is useful for this controlled experiment, but remains approximate because interpreter startup, allocator state, and shared runtime mappings vary.

## Limits

- Synthetic mmap and bytearray allocations only; no FastAPI/ASGI body buffering, parser/OCR, SQLite/WAL, or real upload was exercised.
- PSS comes from Linux `smaps_rollup`; it is proportional mapping attribution, not a cgroup-level or whole-machine total.
- The parent process, unmapped page cache, kernel memory, and other service processes are excluded.
- Sampling is a point-in-time snapshot, not a synchronized process-tree high-water measurement.
- Baseline subtraction is approximate and allocator/interpreter overhead is included.
- No safe concurrency, deployment capacity, or production migration recommendation is made.

## Decision

Use summed RSS only when explicitly described as an RSS accounting envelope. For physical-memory attribution across workers, include PSS (or a clearly defined cgroup-level measurement) alongside RSS. Keep production capacity decisions gated on real ASGI, parser, SQLite/WAL, worker-topology, and temporary-disk measurements.
