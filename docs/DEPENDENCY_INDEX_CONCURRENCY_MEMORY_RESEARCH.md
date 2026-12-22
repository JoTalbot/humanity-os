# Research: concurrent dependency-index memory envelope

## Question

How does request overlap multiply the request-local Python allocation measured by
`benchmark_dependency_path_index_memory.py`? This experiment holds multiple
independent indexes alive at once, approximating concurrent requests that each
construct their own index.

## Method

Run:

```bash
python benchmarks/benchmark_dependency_index_concurrency_memory.py --iterations 5
```

The probe sweeps 5k, 20k, and 50k relation rows; 0%, 50%, and 90% duplicate
dependency-pair density; and 1, 2, 4, 8, and 16 simultaneously resident indexes.
Each fixture is built before `tracemalloc` starts. During a repetition, the
benchmark constructs the requested number of independent dict indexes and
keeps all of them alive until retained and peak traced allocation are sampled.
It reports median retained/peak bytes over repetitions.

## Interpretation

- This is a controlled upper-bound style overlap experiment, not an HTTP load
  test: it models resident per-request indexes, not scheduling, request queues,
  application object graphs, SQLite caches, allocator arenas, or process RSS.
- If per-request index shape is equal, aggregate retained allocation should
  grow approximately with the number of simultaneously live indexes. Deviations
  can arise from allocator/tracemalloc behavior and should be reported rather
  than fitted into a universal capacity formula.
- Duplicate density changes the number of unique keys and therefore the
  allocation per live index. Concurrency and unique-pair count are separate
  dimensions; neither total row count nor concurrency alone is a sufficient
  memory budget.

## Adoption gate

Before introducing a request-local runtime index, measure representative
selected relation sets under realistic concurrent requests and observe process
RSS/high-water marks. Combine those measurements with the latency break-even
study; do not infer a production concurrency limit or change runtime behavior
from this synthetic probe.

## Evidence boundary

The benchmark uses only the Python standard library and synthetic immutable
edge objects. It does not start the application, open SQLite, create threads or
processes, execute pytest/Ruff, or claim production-load/CI validation.


## Follow-up measurement (2026-12-22)

A full 45-cell parameter sweep was executed in an isolated Python 3.13.5 process using the benchmark's fixture, index-building, first-match checks, and tracemalloc measurement logic, with **one measurement iteration per cell** (not the documented five-iteration median run). Elapsed time was approximately 12.2 seconds. This reproduces the committed benchmark logic; it is not represented as a direct CLI invocation of the checked-in file.

Selected retained-allocation results (bytes):

| Rows | Duplicate pairs | 1 index | 4 indexes | 16 indexes | Per-index at 16 |
|---:|---:|---:|---:|---:|---:|
| 5,000 | 0% | 357,632 | 1,430,264 | 5,720,888 | 357,555.5 |
| 5,000 | 50% | 178,952 | 715,376 | 2,861,168 | 178,823 |
| 5,000 | 90% | 39,656 | 158,192 | 632,432 | 39,527 |
| 20,000 | 0% | 1,430,000 | 5,719,736 | 22,878,776 | 1,429,923.5 |
| 20,000 | 50% | 715,136 | 2,860,112 | 11,440,112 | 715,007 |
| 20,000 | 90% | 157,952 | 631,376 | 2,525,168 | 157,823 |
| 50,000 | 0% | 3,410,888 | 13,643,288 | 54,572,984 | 3,410,811.5 |
| 50,000 | 50% | 1,640,056 | 6,559,792 | 26,238,832 | 1,639,927 |
| 50,000 | 90% | 357,688 | 1,430,320 | 5,720,944 | 357,559 |

All 45 cells completed and bounded first-match assertions passed. Retained allocation scaled near-linearly with the number of simultaneously resident indexes in this synthetic model. These are single-iteration traced Python allocations, not RSS, confidence intervals, application load, SQLite, or a production capacity limit. Run the documented five-iteration command on a representative host before treating the figures as stable benchmark medians.
