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


## Hybrid decoder follow-up (R307, 2026-12-26)

The benchmark now includes a third preflight variant. The scanner records whether each object member-name token contained an escape while it is already locating the token boundary. The hybrid decoder uses the manual no-escape fast path when that flag is false and delegates escaped tokens to native `JSON.parse`. This avoids both the manual decoder's slower escape loop and a second scan of the token. String values remain structurally skipped; the final document is still validated by native `JSON.parse`.

### Exploratory reproduction

A local Node.js 22.16.0 / V8 12.4.254.21 reconstruction of the scanner and workload definitions was run in three separate processes. Each process used three warmups and eleven measured rounds; the table reports the median of the three process medians (ms/parse). This is not direct execution of the repository script, a controlled benchmark environment, or exact-head CI evidence.

| Workload | JSON.parse/key reference | Manual decoder | Hybrid decoder | Hybrid vs reference |
|---|---:|---:|---:|---:|
| flat-100 | 0.063113 | 0.043048 | 0.044918 | 1.41x |
| flat-1000 | 0.640782 | 0.626652 | 0.546711 | 1.17x |
| flat-10000 | 10.738397 | 9.356133 | 9.578110 | 1.12x |
| escaped-flat-1000 | 0.693469 | 0.891730 | 0.765546 | 0.91x |
| nested-32 | 0.017391 | 0.015199 | 0.015938 | 1.09x |

The hybrid variant removes most of the escape-heavy penalty observed with the manual decoder (roughly 9% slower than the reference in this noisy reproduction, versus the prior 24% regression), while retaining modest gains in the flat and nested cases. These figures are exploratory only; the escape-heavy result is effectively near parity and does not establish a general performance win. The direct repository benchmark, exact-head CI, and a controlled repeated run remain required. No production adoption is recommended.

### Correctness boundary

- The scanner's existing token walk supplies the escape flag; it does not infer correctness from a partial parse.
- The hybrid path delegates escaped key decoding to native `JSON.parse`; the manual path is used only for keys known by the scanner to contain no escapes.
- The 2,056 existing deterministic token fixtures are now checked against both manual and hybrid decoders.
- Root/nested escaped-equivalent duplicate-key fixtures and valid nested documents are checked against both scanner variants.
- The native full-document `JSON.parse` remains the final grammar/value validator. This is still a research prototype, not a production parser or security boundary.

## Scanner cursor optimization follow-up (R311)

A source audit found a second cost in the duplicate-key scanner, independent of the member-name decoder: every primitive JSON value built `source.slice(index)` before trying the literal and number regular expressions. On large flat objects this creates a suffix string/view per scalar and adds avoidable per-value work to the scanner benchmark. The scanner now uses precompiled sticky regular expressions with `lastIndex` set to the current cursor, matching directly against the original source.

The correctness fixture set now also checks eight valid primitive tokens (`true`, `false`, `null`, integer, decimal, and exponent forms) and six malformed tokens (`truely`, leading-zero integer, incomplete fraction/exponent, repeated sign, and `NaN`). The final native `JSON.parse` remains the full grammar validator; the scanner is not promoted to a parser or trust boundary.

### Exploratory scanner-only measurement

A local Node 22.16.0 microprobe scanned a synthetic flat object with 10,000 numeric members. Seven samples each performed 20 scans; median per scan was 1.200 ms for suffix-based matching and 0.977 ms for sticky matching (about 1.23x in this isolated probe). This is a small scanner-only reproduction, not the checked-in end-to-end benchmark, a controlled performance study, or exact-head CI evidence. The direct repository benchmark and exact-final-head CI remain required before drawing conclusions about the full duplicate-key preflight.

No production parser, authentication, Outbox, store, API, worker, provider, delivery, or runtime path is changed. No general production adoption is recommended from this probe.


## Scanner nesting ceiling follow-up (R312)

The scanner benchmark now enforces the same explicit 128-container ceiling used by the separate R284 duplicate-member prototype. The root container counts as depth 1; exactly 128 nested arrays/objects are accepted, while a 129th container is rejected before descending further. The boundary is exercised against the reference, manual, and hybrid key decoders. Native `JSON.parse` is separately shown to accept the 129-level fixture, making clear that this is an explicit preflight resource policy rather than a claim about native parser grammar.

This also prevents the recursive research scanner from relying on the JavaScript engine's call-stack exhaustion as its only deep-input limit. The fixed benchmark workloads remain unchanged; no production parser, transport, or authentication path is modified.


### Native parser mixed-container boundary assertion (R313)

The checked-in benchmark now explicitly passes both arrays-only and alternating array/object documents at depths 128 and 129 through native `JSON.parse`. The research scanner still accepts depth 128 and rejects 129 for all three decoder variants. This makes the distinction between the scanner's resource ceiling and native JSON grammar executable for both nesting shapes, rather than relying on the earlier isolated reproduction for mixed containers.


## Adversarial width and key-retention workloads (R315, 2026-12-26)

The default benchmark now supplements the five short smoke workloads with two stress shapes:

- `wide-50000`: one object with 50,000 distinct short member names. This increases the duplicate-detection Set cardinality and total retained-key count without relying on wall-clock thresholds.
- `long-prefix-1000`: 1,000 distinct keys sharing a 256-code-unit prefix. This exercises long-key hashing/equality and retained key material while keeping object width bounded.

Each result reports deterministic structural metadata: member count, maximum decoded key length in UTF-16 code units, and total decoded key code units. The short `--smoke` path intentionally retains the original five workloads so CI remains bounded; it asserts the metadata fields are present and internally consistent. The full default run reports timings for seven valid-input workloads plus two duplicate-rejection workloads.

These cases are diagnostic stress inputs, not production traffic distributions. They do not establish a safe maximum object width, memory ceiling, or latency SLO. No hard timing threshold is introduced because process-local microbenchmark noise would make such a gate misleading. A controlled RSS/concurrency study and exact-head CI remain separate evidence requirements. The scanner remains research-only and native `JSON.parse` remains the final grammar/value validator.


### R315 review follow-up: workload inventory contract

Agent 8's independent review found that the short smoke test did not assert the two default-only stress workloads existed. The benchmark now exposes `--list-workloads`, which emits only deterministic workload metadata and exits before timing loops. A focused pytest checks the exact seven-workload inventory, the 50,000-member wide case, and the 265-code-unit maximum key in the long-prefix case. This protects the R315 workload contract without running the expensive full benchmark or introducing timing thresholds.


## Duplicate-position rejection workloads (R316, 2026-12-26)

The default benchmark now also measures duplicate-key preflight rejection at two positions in otherwise 50,000-member objects:

- `duplicate-early-50000`: the second member repeats the first key, exercising fail-fast rejection with most of the input remaining unread.
- `duplicate-late-50000`: the final member repeats the first key, forcing the scanner to traverse and retain the preceding unique keys before rejection.

Both inputs contain exactly 50,000 object members. Their rejection timings are reported separately for reference, manual, and hybrid preflight decoders. Native `JSON.parse` is intentionally not presented as a comparable duplicate-rejection baseline because it accepts duplicate object names and keeps the last value. The short `--smoke` path remains unchanged; `--list-workloads` exposes the two cases and their expected duplicate positions without timing.

These are synthetic fail-fast/late-fail probes. Results are process-local measurements, not controlled memory/RSS evidence, production traffic distributions, or latency guarantees. No production adoption or safe object-size limit is inferred.


Each duplicate-position fixture is first checked against all three preflight decoder variants (each must reject with a duplicate-member error) and native `JSON.parse` (must accept the syntactically valid document). The report exposes `duplicate_position_fixtures` (eight assertions for the two full-run cases); the bounded smoke run reports zero because it intentionally omits these expensive cases.


## Retained-key memory snapshot (R317, 2026-12-26)

The benchmark adds an opt-in process-memory probe for the hybrid preflight over a 50,000-member flat object:

```bash
node --expose-gc benchmarks/probe_json_key_decoder.mjs --memory
```

The input string is built before the baseline snapshot. Explicit garbage collection runs before that baseline and again after the scanner returns. An optional scanner callback samples `process.memoryUsage()` at the root object's closing brace, while the duplicate-detection `Set` is still live. The report includes baseline and in-scan `heapUsed`/RSS, their deltas, and post-scan-GC values. The normal timing path is unchanged unless `--memory` is supplied.

This is deliberately a **single in-process snapshot**, not peak RSS, allocator-independent retained-size accounting, a concurrent-load result, or a production memory bound. RSS may not fall after collection because V8 and the operating system manage arenas and pages independently of JavaScript object reachability. Results are diagnostic and should be compared only across repeated runs on the same Node/V8 and host configuration. The benchmark now also emits the R316 `duplicate_rejection_results` array and its eight full-run correctness assertions in the machine-readable report; smoke mode reports an empty result array and zero stress fixtures.

No production parser/runtime/Outbox/provider/delivery changes are made. T2 production Outbox acceptance remains BLOCKED.


## Comparative retained-key memory snapshots (R318, 2026-12-26)

The opt-in `--memory` mode now samples all three preflight variants over the same deterministic 50,000-member object: reference (`JSON.parse` per key), manual key decoder, and hybrid decoder. For each variant it explicitly collects before recording the baseline, samples `process.memoryUsage()` at the root object's closing brace while the duplicate-detection `Set` remains live, then collects again and records the post-scan snapshot.

The variants run sequentially in one process. This makes the comparison reproducible with one command and exposes the per-variant snapshot structure to a focused test, but it is **not** an isolated-process experiment: V8 allocator arenas, JIT state, heap growth and RSS high-water behavior can carry across variants. Order effects are possible. Compare repeated runs on the same Node/V8 and host; do not interpret RSS deltas as retained object size or peak memory. A follow-up controlled experiment would run each variant in a fresh child process and repeat/order-randomize trials.

Run with:

```bash
node --expose-gc benchmarks/probe_json_key_decoder.mjs --memory
pytest -q tests/test_json_key_decoder_probe.py
```

The smoke test checks that all three decoder variants report a live-set snapshot and post-GC values. It intentionally asserts no memory thresholds. This remains synthetic diagnostic research, not a production memory bound, concurrency result, or adoption decision.


## Isolated-process retained-key memory comparison (R319, 2026-12-26)

The opt-in `--memory` mode now launches a fresh Node/V8 child process for each decoder and trial. It performs five trials per variant (15 child processes total); trial order rotates and reverses on alternating trials. Each child builds the same 50,000-member input, explicitly collects before baseline, samples memory while the root duplicate-detection Set is live, collects after the scan, emits one JSON record, and exits before another variant starts.

Run with:

```bash
node --expose-gc benchmarks/probe_json_key_decoder.mjs --memory
pytest -q tests/test_json_key_decoder_probe.py
```

The report preserves each trial, per-variant medians, Node/V8 versions, and the actual trial order. This reduces cross-variant contamination from shared-process JIT state, heap growth, and allocator arenas. It does not eliminate host noise, GC variability, OS page accounting, or RSS high-water effects. RSS snapshots are not peak RSS or allocator-independent retained-size measurements. The experiment is single-process-at-a-time synthetic load, not concurrent-load evidence, a production memory bound, or an adoption decision. No timing or memory thresholds are asserted.


## Isolated memory report-contract assertions (R320, 2026-12-26)

Agent 8's independent R316 review identified that the memory-probe smoke test checked decoder variants and positive live/post-GC measurements, but did not protect the baseline and delta fields or their arithmetic. The focused test now validates, for every trial and decoder:

- all eight baseline, in-scan, delta, and post-GC heap/RSS fields are present and positive;
- `heap_used_delta_bytes` equals in-scan heapUsed minus baseline heapUsed;
- `rss_delta_bytes` equals in-scan RSS minus baseline RSS;
- each reported per-decoder median equals the middle sorted value of the five emitted trial measurements, for every metric.

This tests report consistency, not a memory threshold or the accuracy of the operating system/V8 memory accounting. The five-trial isolated-process design and its caveats remain unchanged. No benchmark runtime, production parser, Outbox, provider, delivery, or deployment behavior is changed.

The repository pytest/Ruff and `--memory` experiment have not been executed in this connector-backed batch. Exact-final-head Actions must validate the final branch SHA; no CI pass is claimed.


## Bounded memory workers and deterministic trial-order contract (R323, 2026-12-26)

The isolated-process memory mode now gives every child process a 30-second wall-clock timeout. A stalled worker is terminated by Node's synchronous child-process timeout and reported with its decoder, trial index, timeout budget, and spawn error code/message instead of blocking the entire experiment indefinitely.

The report includes `child_timeout_ms`. The focused pytest asserts the complete five-trial order (including the alternating rotations and reversals), rather than merely checking that five order entries exist. A dedicated `--memory-timeout-probe` path starts a deliberately long-lived child with a 25 ms timeout and requires the expected `ETIMEDOUT` result; this protects the timeout handling without waiting for the 30-second experiment budget. The timeout-probe mode performs the small decoder-semantics check and initializes the five-entry bounded case list before branching. It exits before constructing the default-only stress workloads or running benchmark measurements, so it does not generate or scan the 50,000-member stress inputs.

Run:

```bash
node benchmarks/probe_json_key_decoder.mjs --memory-timeout-probe
pytest -q tests/test_json_key_decoder_probe.py
node --expose-gc benchmarks/probe_json_key_decoder.mjs --memory
```

The timeout is a liveness guard, not a performance threshold. The memory experiment remains synthetic, sequential across isolated child processes, and subject to V8/OS snapshot limitations. It is not peak RSS, concurrent-load evidence, a production memory bound, or an adoption decision. No production parser/runtime/Outbox/provider/delivery behavior is changed.
