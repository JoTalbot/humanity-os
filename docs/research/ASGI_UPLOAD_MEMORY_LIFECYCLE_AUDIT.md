# ASGI binary-upload memory lifecycle audit

**Status: source-level lifecycle analysis only. No runtime RSS/PSS, cgroup, load, or capacity measurements were performed.**

## Scope

This note traces the current `POST /v1/documents/file` implementation through the isolated parser and SQLite persistence path. It complements the arithmetic payload model; it does not replace it or change production behavior.

## Observed lifecycle

The following sequence is confirmed by the current `main` source:

1. **ASGI receive and accumulation — parent process.** The route iterates `request.stream()`. For each yielded part it increments the cumulative byte count, rejects totals above `MAX_SOURCE_BYTES` (10 MiB), and only then appends the accepted part to a `list[bytes]`. The ASGI part has already been delivered to the application before this size check. A single oversized part can therefore exist before the route returns 413.
2. **Contiguous request body — parent process.** After the stream completes, `b"".join(body)` creates the contiguous `data` bytes object while the list of parts remains referenced by the local `body` variable. The route passes `data` to `DocumentStore.create_binary()`.
3. **Temporary source file — parent process / filesystem.** `parse_document_isolated()` writes the complete `data` bytes to a mode-0600 file inside a private temporary directory before starting the parser worker. This is an additional disk-backed copy. Its page-cache and cgroup accounting are not represented by Python payload arithmetic.
4. **Isolated parser — child process.** The bubblewrap worker reads up to 10 MiB + 1 byte from the temporary source file into its own `source` bytes object, then parses PDF/DOCX and constructs extracted text and source locators. The worker has explicit resource limits, including a 768 MiB address-space limit, a 12-second CPU soft limit, and an 8 MiB output-file limit. The parent retains its `data` object while `Popen.communicate()` waits for the worker.
5. **Worker response — child and parent.** The child serializes extracted text and locators to UTF-8 JSON and writes the response to stdout, redirected by the parent to a temporary output file. The parent reads at most 8 MiB + 1 byte into `payload`, validates it, and constructs a `ParsedDocument`. Child parser structures and parent response objects have different process ownership and are not captured by a parent-only payload estimate.
6. **Base64 persistence preparation — parent process.** After parsing returns, `create_binary()` calls `base64.b64encode(data).decode("ascii")` while the original `data` bytes remain live. The encoded bytes and decoded ASCII string can overlap transiently. The source file is then inserted into SQLite as `source_bytes_base64`, together with extracted text, chunks, and locators.
7. **Return value.** The store returns the created document through its read path. This response and the persistence phase are additional work beyond the request-body arithmetic model.

## What this means for R364

R364's `Σ(2*S_i + 2*B_i)` calculation remains a deliberately narrow **payload-only arithmetic model** for the route's chunk list, joined body, and Base64 representation assumptions. It is not disproved by this audit, but it is not a model of the complete ingestion lifecycle.

The following components are explicitly outside that arithmetic result and must remain separate measurement dimensions:

- parser child RSS/PSS and its extracted text / PDF or DOCX object graph;
- parent/child overlap while the worker is alive;
- the temporary source file and temporary worker-output file, including page-cache and cgroup effects;
- JSON worker response bytes, decoded strings, locators, document chunks, and SQLite bindings;
- SQLite page cache, WAL, and retained Base64 text;
- allocator retention after request completion;
- ASGI server buffers, reverse-proxy buffers, concurrent non-upload requests, and worker count;
- rejected oversized ASGI parts received before the route's cumulative-size check.

The worker's 768 MiB `RLIMIT_AS` is a per-worker virtual-address-space ceiling, not an observed RSS/PSS value and not a process-wide or concurrency budget. It must not be multiplied or interpreted as a guaranteed memory reservation.

## Measurement design required before capacity claims

A credible next experiment must run the actual Uvicorn server in a fresh server process and drive it from a separate client process. It must:

- generate valid PDF and DOCX fixtures at several sizes, including near the 10 MiB accepted limit;
- vary client chunk sizes and concurrency, while recording the actual ASGI part sizes observed by the application (do not assume the client chunk size is preserved);
- sample parent server RSS/PSS and the parser worker/bubblewrap process tree, not just the client or aggregate test process;
- record cgroup `memory.current`, peak memory where available, temporary-directory bytes, SQLite/WAL growth, worker count, and baseline before each run;
- separate warm-up from repeated measured trials and report median plus max/percentiles, failures, status codes, and parser timeouts;
- include cancellation/disconnect and oversized-request cases, with the caveat that a request rejected after receiving an oversized ASGI part has already incurred that part's allocation;
- preserve raw per-sample output and exact environment/runtime/library versions.

The current isolated parser uses a private temporary source file and a separate bubblewrap process. A TestClient-only or same-process ASGI benchmark would conflate client/server memory and would not measure the deployment topology. A parent-only RSS sampler would miss parser-worker memory. Neither is sufficient for a production concurrency recommendation.

## Conclusion

The immediate architectural finding is that the upload lifecycle has more simultaneous memory and storage domains than the R364 arithmetic budget: parent process, parser child, temporary files/page cache, and SQLite persistence. The current code has explicit per-file and worker limits, but the inspected sources do not establish a safe concurrent-upload limit. Do not infer one from the 195,734,208-byte four-upload arithmetic example or the worker's 768 MiB address-space limit.

No production source, API, schema, dependency, workflow, or runtime behavior was changed.
