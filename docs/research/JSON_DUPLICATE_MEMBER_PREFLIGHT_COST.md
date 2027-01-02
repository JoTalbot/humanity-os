# Duplicate-member preflight: performance cost probe

## Question

The R284 prototype performs a lexical walk before native `JSON.parse` so duplicate decoded object-member names are rejected before the parser applies last-value-wins behavior. This probe measures the cost of that two-pass design on deterministic synthetic inputs.

## Method

`benchmarks/probe_json_duplicate_member_overhead.mjs` compares native `JSON.parse` with the same preflight algorithm followed by `JSON.parse`. It reports median per-parse wall time over nine samples after three warmups. Cases cover flat objects with 100, 1,000 and 10,000 members plus a 32-level nested object. The benchmark emits runtime versions, UTF-8 input sizes, iteration counts, medians and ratios as JSON.

This is a process-local microbenchmark, not an isolated performance study. It does not measure peak memory, adversarial worst cases, GC effects across processes, parser throughput under concurrency, or end-to-end request latency. The scanner is reproduced in the benchmark so results are reproducible independently of the unmerged R284 branch; keep the algorithm synchronized manually when comparing future revisions.

## Observed sample

Environment: Node.js v22.16.0, V8 12.4.254.21-node.26, Linux container. One execution produced:

| Input | UTF-8 bytes | Native parse (ms) | Preflight + parse (ms) | Ratio |
|---|---:|---:|---:|---:|
| flat-100 | 1,381 | 0.005942 | 0.076560 | 12.89x |
| flat-1,000 | 15,781 | 0.188417 | 0.825150 | 4.38x |
| flat-10,000 | 177,781 | 3.457537 | 27.279692 | 7.89x |
| nested-32 | 407 | 0.004014 | 0.018173 | 4.53x |

These are illustrative single-machine measurements, not acceptance thresholds. Small-input ratios are especially noisy because absolute times are tiny. The sample nevertheless shows that the straightforward preflight can add material CPU cost, especially for wide objects, where each key is separately decoded with `JSON.parse` and stored in a per-object `Set`.

## Engineering implications

- Do not infer production suitability from functional correctness alone; include representative payload-size and concurrency budgets.
- Before adoption, benchmark an optimized tokenizer that decodes member names without invoking `JSON.parse` once per key, while retaining native `JSON.parse` as the full grammar/value parser.
- Define explicit ingress byte/depth/member-count limits at the owning API boundary. This probe does not implement those limits.
- Preserve fail-closed behavior: a faster scanner is unacceptable if it changes decoded-key equality or lets malformed input reach authentication/canonicalization.
- The R284 prototype remains research-only. No production authentication, signature, Outbox or delivery path is changed or approved by this benchmark.

## Run

```bash
node benchmarks/probe_json_duplicate_member_overhead.mjs
pytest -q tests/test_json_duplicate_member_overhead.py
```
