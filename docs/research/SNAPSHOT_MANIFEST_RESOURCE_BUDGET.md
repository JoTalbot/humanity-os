# Snapshot manifest resource-budget probe

## Question

The bounded Documents snapshot prototype caps membership at 10,000 resource IDs
and TTL at 15 minutes. That row cap is not a process-wide memory budget:
many simultaneously active manifests can multiply the cost. This probe
quantifies a narrow part of that cost before anyone chooses per-principal or
global concurrency quotas.

## Method

Run:

```bash
python benchmarks/probe_snapshot_manifest_footprint.py
python benchmarks/probe_snapshot_manifest_footprint.py --rows 10000 --active-snapshots 100 --id-length 36
python benchmarks/probe_snapshot_manifest_footprint.py --rows 10000 --active-snapshots 10 --id-length 256
```

The standard-library-only probe generates unique fixed-width ASCII IDs,
measures tuple-plus-string shallow heap size, captures a `tracemalloc`
allocation delta for multiple active manifests, and measures compact JSON
serialization bytes. It does not import production code. A conservative
128 MiB estimated-allocation guard rejects oversized synthetic runs before
allocating the fixture; this guard protects the probe itself, not production.

## Isolated scratch observations

Python 3.13.5, CPython, 10,000 IDs per manifest:

| ID width | Manifests | Tracemalloc current delta | JSON bytes / manifest | Shallow tuple + strings / manifest |
|---:|---:|---:|---:|---:|
| 36 | 1 | 858,010 B | 390,001 B | 850,040 B |
| 36 | 10 | 8,502,755 B total | 390,001 B | 850,040 B |
| 256 | 1 | 3,089,466 B | 2,628,891 B | 3,088,930 B |

These are synthetic in-process measurements from an isolated scratch script,
not execution of the checked-in CLI or repository pytest. They are not RSS,
PSS, SQLite/WAL storage, production capacity, or a safe concurrency limit.
The checked-in probe must be run in the target environment before relying on
its numbers.

## Interpretation

- At 36 ASCII characters, the measured tuple/string graph is about 0.85 MB
  per 10,000-row manifest in this CPython build; 100 such manifests would
  approach 85 MB for this narrow object graph alone.
- At the accepted 256-character ID bound, the same row count is about 3.09 MB
  per manifest before application metadata, indexes, allocator fragmentation,
  request buffers, or process overhead.
- Compact JSON is smaller than the in-memory Python object graph in these
  examples, but persistence adds database pages, indexes, journaling/WAL,
  and serialization/deserialization transients.
- A 10,000-row cap therefore needs to be paired with active-snapshot quotas,
  per-principal limits, TTL cleanup, creation backpressure, and an explicit
  byte budget. A row count alone is not a memory budget.

## Production gates

Before adoption, measure representative identifier distributions and actual
manifest persistence under concurrent creation, paging, expiry, and cleanup.
Record process RSS/PSS, SQLite database/WAL growth, peak serialization memory,
cleanup lag, and write amplification. Set global and per-principal quotas from
a stated resource budget and leave headroom for unrelated application work.

No production store, schema, API, authorization, runtime, dependency, workflow,
or deployment behavior is changed by this probe.
