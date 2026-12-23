# Research: binary upload buffering precedes parser admission

## Executive finding

The binary upload route currently buffers the complete request before calling DocumentStore.create_binary(). The route appends every ASGI body chunk to a Python list, then constructs a second full-size bytes object with b"".join(body). The original list remains in the route's local scope while parsing and persistence run.

The source limit is 10 MiB per upload. At the limit, the route can therefore retain approximately 20 MiB of source payload per request during parsing, before Python object overhead, extracted text, SQLite serialization, and the parser subprocess are counted.

This matters to the parser admission work in PRs #1575 and #1587: admission that begins only after body collection bounds parser workers and accepted parser waiters, but does not bound requests that are still uploading or have already buffered their bodies while waiting to enter parser admission.

## Source evidence

Inspected current main at 10a65c9059b2e97defbefd1ff4579ca1b8ea149b:

- src/humanity_os/app.py, create_binary_document() for POST /v1/documents/file: body is a list of bytes, each streamed part is appended, MAX_SOURCE_BYTES is enforced, then b"".join(body) is passed to the store.
- src/humanity_os/documents.py, DocumentStore.create_binary(): accepts the full bytes object and calls parse_document_isolated() synchronously before persistence.
- src/humanity_os/document_parsers.py: MAX_SOURCE_BYTES is 10 MiB.
- src/humanity_os/isolated_document_parser.py: writes the full bytes object to a temporary source file before starting the isolated worker.

This is a source-level memory-amplification risk, not a demonstrated production OOM or denial-of-service incident.

## Synthetic probe

Run:

    python benchmarks/probe_document_upload_buffer_memory.py

The standard-library probe mirrors the route's exact accumulation shape: 64 KiB byte chunks retained in a list, followed by bytes.join(), with both objects kept alive to model the route's local scope during parsing. It checks payload lengths and SHA-256, then reports Python tracemalloc current/peak allocation for 1, 2, 4, and 8 simultaneously retained uploads.

The measured probe is deliberately limited to Python-tracked allocations. It does not include ASGI/server buffers, allocator fragmentation, native parser libraries, extracted text, SQLite, child-process RSS, or kernel memory. It is not a production load test.


## Equivalent local observation

The equivalent probe logic was executed with Python 3.13 and 10 MiB payloads
split into 64 KiB chunks. The observed Python-tracked peak was:

| Retained uploads | Source payload total | Traced peak | Peak / source |
|---:|---:|---:|---:|
| 1 | 10 MiB | 20.02 MiB | 2.002× |
| 2 | 20 MiB | 40.03 MiB | 2.001× |
| 4 | 40 MiB | 80.04 MiB | 2.001× |
| 8 | 80 MiB | 160.06 MiB | 2.001× |

These figures came from the equivalent in-memory logic, not from executing
the checked-in script as a file. They confirm the expected two-copy payload
shape in this controlled model only; they are not host RSS measurements.

## Architectural implication

Parser admission and upload buffering are separate resource budgets:

1. Upload/body budget: bound concurrent body collection and/or total buffered source bytes before the body is fully accumulated.
2. Parser budget: bound active parser workers and accepted parser waiters, retaining each worker slot until the actual thread/process cleanup completes.
3. Process budget: account for per-worker CPU/address-space/file limits and aggregate host memory across ASGI worker processes.

A semaphore acquired only immediately before asyncio.to_thread() cannot protect the first budget. Acquiring a slot before reading the body avoids that gap but lets slow clients occupy scarce parser slots. A better production design should explicitly separate upload admission from parser admission, apply a bounded upload/read deadline, and consider a spooled-file or file-backed parser interface so the complete source need not exist as both a chunk list and a joined byte string.

No production choice is made here. Any file-backed path must preserve the current 10 MiB limit, SHA-256 verification, private temporary-file handling, sandbox mounts, timeout/process-group cleanup, and atomic persistence.

## Adoption gates

Before changing production behavior:

- Add ASGI-level concurrent upload tests that hold several bodies open before parser admission and verify the configured aggregate buffer budget.
- Verify a slow or disconnected client releases upload capacity and temporary files on every exit path.
- Verify parser admission remains held until the underlying blocking worker and child process have terminated and been reaped.
- Measure process RSS (not only tracemalloc) with representative PDF/DOCX inputs, including OCR, across the supported ASGI worker count.
- Preserve fail-closed sandbox behavior and ensure no partial document is visible after cancellation, timeout, or parser failure.

## Recommendation

Treat the body-buffer budget as a separate required dimension of the parser admission design. Do not claim that bounded parser concurrency alone bounds upload memory. Keep this as research until ASGI and process-RSS evidence supports a production capacity policy.

## Evidence boundary

Research-only source audit plus a synthetic Python heap probe. No production runtime, tests, dependencies, API, schema, auth/ACL, CI workflow, or provider was changed or exercised.
