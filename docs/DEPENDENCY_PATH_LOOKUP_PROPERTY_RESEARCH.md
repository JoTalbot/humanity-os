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

## Validation update — 2026-12-22

An independent Python analysis-runtime reproduction of the committed
generator/resolver logic passed all 500 deterministic differential cases and
the percentile boundary/error checks. This validates the algorithm and
fixture logic, but it is **not** an execution of the committed repository
script: the connector-only runtime did not provide a checkout to invoke it
directly. Repository pytest, Ruff, and exact-head GitHub Actions remain
unverified.

## Evidence boundary

- The probe is deterministic and dependency-free.
- Randomized differential coverage complements, but does not replace,
  application-level tests against real `ReasoningEngine.run()` data.
- The result establishes output equivalence for the generated fixtures only;
  it does not establish production latency or justify changing runtime code.
- No production runtime, API/schema, auth, workspace predicates, traversal
  limits, WAL settings, or CI workflows are changed.
