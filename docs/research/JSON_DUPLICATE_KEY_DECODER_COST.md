# JSON duplicate-key scanner: key-decoder optimization probe

## Question

R288 measured a two-pass duplicate-member preflight and identified per-key \`JSON.parse\` calls as a likely CPU cost. Can a small decoder for already-isolated JSON string tokens reduce that cost without changing decoded-key equality?

## Prototype

\`benchmarks/probe_json_key_decoder.mjs\` compares three paths on the same deterministic documents:

1. Native \`JSON.parse\` only (baseline).
2. Duplicate-key preflight using \`JSON.parse(token)\` for each member name, followed by native parsing.
3. The same preflight using a small manual JSON string-token decoder, followed by native parsing.

The preflight decodes object member names only; string values are scanned for their closing quote and escapes but are not materialized by the key decoder. This avoids charging the key-decoder benchmark for work irrelevant to duplicate detection. The manual decoder has a no-escape fast path and handles JSON simple escapes plus four-hex-digit Unicode escapes. It deliberately preserves UTF-16 code units, including lone surrogates, because JavaScript string equality and the reference decoder do so. It does not normalize Unicode. The scanner still leaves complete JSON grammar and value validation to native \`JSON.parse\`.

The benchmark includes flat objects (100, 1,000 and 10,000 keys), escaped-equivalent key spellings, and a 32-level nested object. Correctness fixtures compare decoder output against native \`JSON.parse\`, reject duplicate decoded keys including escaped-equivalent names, and accept valid nested documents.

## Run

\`\`\`bash
node benchmarks/probe_json_key_decoder.mjs
pytest -q tests/test_json_key_decoder_probe.py
\`\`\`

Use \`--smoke\` for the short CI/test path. Default mode uses nine measured rounds after two warmups.

## Interpretation limits

This is a microbenchmark and a prototype decoder, not a production parser or security boundary. Timing is process-local and non-isolated; it does not establish end-to-end request latency, throughput under concurrency, memory limits, adversarial worst-case behavior, or performance across Node/V8 versions. A faster decoder is not sufficient evidence for adoption: the implementation must be fuzzed against the platform JSON string parser and tested on malformed escapes, controls, surrogate edge cases, and duplicate-key equivalence.

The scanner itself is research-only. No production parser, authentication, signature, Outbox, store, API, worker, provider, delivery, or runtime path is changed. R284 remains a separate unmerged prototype; this probe does not silently modify or approve it. T2 production Outbox acceptance remains BLOCKED.


## Preliminary local timing reproduction (2026-12-26)

A local Node.js 22.16.0 / V8 12.4.254.21 run reconstructed the checked-in benchmark's decoder/scanner and five workload definitions. It is an exploratory reproduction, **not** a direct execution of the repository checkout or an exact-head CI result. The 2,056 deterministic decoder differential fixtures passed in the reproduction.

| Workload | Native parse (ms) | JSON.parse/key preflight (ms) | Manual key decoder preflight (ms) | Manual vs reference |
|---|---:|---:|---:|---:|
| flat-100 | 0.005599 | 0.048092 | 0.042012 | 1.14x |
| flat-1000 | 0.105051 | 0.571164 | 0.515083 | 1.11x |
| flat-10000 | 1.635050 | 7.575590 | 6.659872 | 1.14x |
| escaped-flat-1000 | 0.130521 | 0.580934 | 0.768683 | 0.76x (slower) |
| nested-32 | 0.003862 | 0.013875 | 0.013802 | 1.01x |

Nine measured rounds, two warmups, median per-parse wall time; process-local and non-isolated. The manual decoder improves the three flat unescaped cases by only 11–14%, is effectively neutral for nested-32, and is 24% slower on escaped-flat-1000. The result does **not** justify replacing the native reference decoder generally. Escape-heavy keys appear to erase the gain; any future optimization should isolate the escaped-key path and repeat measurements by directly running the checked-in script on the exact PR HEAD under a controlled environment. No production adoption is recommended from these measurements.
