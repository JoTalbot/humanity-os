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
