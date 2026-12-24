# Reasoning-context category retention under a character budget

## Question

When `_bounded_reasoning_context()` has to shrink a large reasoning graph, which semantic categories survive, and does the current fixed-order trimming preserve evidence alongside claims?

## Source audit

At the audited `main` HEAD, `src/humanity_os/answering.py` applies per-list caps, serializes the compact context, then removes items in this fixed order:

1. evidence;
2. relations;
3. claim assessments;
4. potential contradictions;
5. temporal claim differences;
6. declared dependency paths;
7. paths;
8. claims, while retaining at least one claim until the final fallback.

The list `contradiction_candidates` and top-level `limitations` are not included in this shrink loop. If the encoded object remains over budget after the visited lists are exhausted, a last-resort fallback discards all graph categories and emits one generic limitation. The resulting output is bounded, but category retention is not balanced.

The most important asymmetry is that evidence is removed before claims. A context can therefore retain claim statements while dropping the evidence objects that would let the model inspect their supporting material. At tighter budgets, the last-resort fallback removes all graph categories and retains only a generic limitation.

## Reproducible synthetic probe

Run:

```bash
python benchmarks/probe_reasoning_context_category_retention.py
```

The probe mirrors the current list caps, trim order, minimum-one-claim behavior, and last-resort fallback using deterministic synthetic JSON items. It reports serialized character count, retained item counts by category, and whether only a fallback limitation remains.

Default item sizes are deliberately heterogeneous (for example, 620 characters per evidence item and 520 per claim item) to exercise the current policy's order sensitivity. They are illustrative payload sizes, not measurements from actual HUMANITY OS graph records.

## Interpretation

- The trim loop optimizes for fitting the character budget, not preserving a minimum evidence-to-claim ratio.
- Evidence can reach zero while claim statements remain.
- Categories omitted from the shrink loop can force the last-resort fallback even after all shrinkable categories have been removed.
- In this fixture, a 24,000-character budget retains 4 claims, 50 contradiction candidates and 20 limitations, but zero evidence. At 18,000 characters and below, all graph categories are removed and only one fallback limitation remains.
- A round-robin or category-reserve policy may improve diversity, but should not be adopted from this synthetic probe alone. Any production change needs a real corpus, tokenizer-aware budgets, answer-quality evaluation, and explicit safety rules for retaining evidence provenance.

## Recommended follow-up

Prototype a category-aware packer with explicit minimum evidence/claim coverage and deterministic priority tiers. Evaluate it against representative reasoning runs using: (a) category retention, (b) serialized and tokenizer token budgets, (c) source/evidence coverage, and (d) answer-quality and citation regressions. Keep the current fail-safe fallback if the minimum trustworthy context cannot fit.

## Scope and limitations

- Research-only; no production behavior, schemas, APIs, tests, dependencies, or CI workflows changed.
- The probe uses only the Python standard library and temporary in-memory Python objects.
- It does not call a model or infer semantic quality from category counts.
- Character budgets are not equivalent to provider token budgets.
- No production latency, memory, or corpus claims are made.
