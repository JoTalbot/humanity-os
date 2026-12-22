# Research: declared dependency-path lookup

## Question

Does `ReasoningEngine.run()` spend avoidable time resolving explicit
`depends_on` paths by repeatedly scanning every selected relation?

## Source-grounded observation

In `src/humanity_os/reasoning.py`, the engine walks each emitted claim path,
then uses `next(... for edge in selected_relations.values())` for every
adjacent claim pair. Each lookup scans from the beginning until it finds a
matching `depends_on` edge, or scans the entire relation collection on a miss.
The traversal is bounded (at most 50 selected claims and at most 100 directly
linked relations per visited claim), but the lookup cost is proportional to
path-pair count multiplied by selected-relation count in the worst case.

A candidate optimization is a one-pass map keyed by
`(source_claim_id, target_claim_id)`. To preserve current behavior when
duplicate dependency edges exist, construction must use first-write-wins
(`setdefault`), matching the current insertion-order `next()` result.

## Prototype and measured result

Run:

```bash
python benchmarks/benchmark_dependency_path_lookup.py --iterations 200
```

Synthetic fixture: 4,800 unrelated dependency edges followed by 200 path
edges; 50 paths, each containing five claims. This deliberately puts matching
edges late in the current linear scan. Both implementations produce exactly
the same resolved path/relation-ID tuples before timing.

Observed in the analysis runtime (Python 3.13, Linux; host-specific):

| Method | p50 | p95 |
| --- | ---: | ---: |
| Repeated linear scan | 37.240 ms | 48.236 ms |
| One-pass index + lookups | 0.722 ms | 1.681 ms |

The observed synthetic p50 speedup was approximately 51.6x. These numbers
characterize this constructed worst-position lookup pattern, not production
latency or a representative request distribution. The benchmark includes
index construction in the indexed measurement, but does not include database
access, graph traversal, Pydantic serialization, or SQLite writes.

## Recommendation

The index is a low-complexity optimization candidate, but do not change runtime
based on this isolated synthetic result alone. Before adoption, add a focused
production-shaped benchmark using actual selected-relation distributions,
including early hits, late hits, misses, duplicate edges, and mixed relation
types. Keep the first-match equivalence assertion. If implemented, build the
index once after relation selection and leave graph traversal, authorization,
workspace predicates, limits, and persisted report semantics unchanged.

## Evidence boundary

- The benchmark is a standalone Python standard-library probe.
- Correctness equivalence was asserted for the deterministic synthetic fixture.
- No repository pytest/Ruff run, exact-head GitHub Actions success, production
  benchmark, or load test is claimed by this research note.
- This research does not modify runtime code, API/schema, auth, ACL, workspace
  isolation, WAL settings, CI workflows, or defaults.
