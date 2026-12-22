# Research: randomized dependency-path lookup equivalence

## Question

Does the one-pass `depends_on` pair index preserve the existing first-match
resolver semantics beyond the five hand-designed benchmark fixtures?

## Method

Run from the repository root:

```bash
python benchmarks/verify_dependency_path_lookup_properties.py
```

The standard-library-only differential probe imports the two implementations
from `benchmark_dependency_path_lookup_matrix.py`. With a fixed random seed,
it generates 500 small graph/path cases containing missing edges, arbitrary
edge order, duplicate endpoint pairs, and mixed `depends_on`, `supports`,
and `contradicts` relations. Each indexed result is compared exactly with the
linear-scan result. The script also checks nearest-rank percentile boundary
values and rejects empty samples and invalid percentile inputs.

## Evidence boundary

- The probe is deterministic and dependency-free.
- It is a new verification artifact; it has **not** been executed in this
  connector-only batch. No PASS, pytest, Ruff, or Actions result is claimed.
- Randomized differential coverage complements, but does not replace,
  application-level tests against real `ReasoningEngine.run()` data.
- No production runtime, API/schema, auth, workspace predicates, traversal
  limits, WAL settings, or CI workflows are changed.
