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

The equivalent probe logic was executed with Python 3.13 and 10 MiB payloads split into 64 KiB chunks. The observed Python-tracked peak was:

| Retained uploads | Source payload total | Traced peak | Peak / source |
|---:|---:|---:|---:|
| 1 | 10 MiB | 20.02 MiB | 2.002× |
| 2 | 20 MiB | 40.03 MiB | 2.001× |
| 4 | 40 MiB | 80.04 MiB | 2.001× |
| 8 | 80 MiB | 160.06 MiB | 2.001× |

These figures came from the equivalent in-memory logic, not from executing the checked-in script as a file. They confirm the expected two-copy payload shape in this controlled model only; they are not host RSS measurements.

## Strategy comparison prototype

Run:

    python benchmarks/compare_document_upload_buffers.py

The comparison prototype checks four shapes at 10 MiB per upload, 64 KiB chunks, and concurrency 1/2/4/8:

- list_plus_join: current route shape, retaining the chunk list and joined bytes.
- bytearray_buffer_only: one growable buffer, but not directly compatible with the current parser API.
- bytearray_plus_required_bytes_copy: models the extra bytes conversion required by the current parse_document_isolated(data: bytes) contract.
- spooled_file_1m_threshold: SpooledTemporaryFile with a 1 MiB in-memory threshold, retaining a file-backed source and hashing it in bounded reads.

Python 3.13.5 local tracemalloc observations for 10 MiB inputs:

| Strategy | 1 upload peak | 2 uploads peak | 4 uploads peak | 8 uploads peak |
|---|---:|---:|---:|---:|
| list + join | 20.02 MiB | 40.03 MiB | 80.04 MiB | 160.06 MiB |
| bytearray only | 11.02 MiB | 21.92 MiB | 43.72 MiB | 87.31 MiB |
| bytearray + required bytes copy | 20.90 MiB | 41.80 MiB | 83.59 MiB | 167.19 MiB |
| spooled file, 1 MiB threshold | 1.26 MiB | 1.27 MiB | 1.28 MiB | 1.30 MiB |

The script verifies source length and SHA-256 for every retained payload. Spool files are closed by an ExitStack after each measurement.

Interpretation limits: tracemalloc reports Python-tracked heap, not process RSS, disk I/O, filesystem page cache, ASGI buffering, parser allocations, or database allocations. The spool strategy trades Python heap for temporary-disk usage and I/O. The bytearray-only result is not a drop-in improvement because the current parser requires immutable bytes; materializing that bytes object recreates a second full payload copy and slightly exceeds the current list-plus-join peak in this model. No production runtime, ASGI workload, OCR, or parser subprocess was exercised.

## Additional source finding: persistence materializes base64

DocumentStore.create_binary() currently calls base64.b64encode(data).decode("ascii") before inserting document_sources.source_bytes_base64. This creates a base64 representation approximately 4/3 the source size, in addition to the in-memory source bytes and extracted text. The database stores base64 text rather than a BLOB. This is a separate persistence-stage allocation and storage amplification, not included in the upload-buffer measurements above.

A file-backed upload alone therefore does not guarantee end-to-end streaming memory: the parser interface currently accepts bytes, worker validation hashes the in-memory source, and persistence base64-encodes the complete source. A future design must carry source length and SHA-256 as streaming metadata, copy the file into the private sandbox input in bounded blocks, and decide whether the database should retain a BLOB or whether a separately managed private source object is preferable. That decision has migration, backup/export, retention, and atomicity implications.

## Architectural implication

Parser admission and upload buffering are separate resource budgets:

1. Upload/body budget: bound concurrent body collection and/or total buffered source bytes before the body is fully accumulated.
2. Parser budget: bound active parser workers and accepted parser waiters, retaining each worker slot until the actual thread/process cleanup completes.
3. Process budget: account for per-worker CPU/address-space/file limits and aggregate host memory across ASGI worker processes.
4. Persistence budget: account for source retention format, base64 expansion, SQLite transaction memory, WAL growth, and backup/export behavior.

A semaphore acquired only immediately before asyncio.to_thread() cannot protect the first budget. Acquiring a slot before reading the body avoids that gap but lets slow clients occupy scarce parser slots. A better production design should explicitly separate upload admission from parser admission, apply a bounded upload/read deadline, and consider a spooled-file or file-backed parser interface so the complete source need not exist as both a chunk list and a joined byte string.

No production choice is made here. Any file-backed path must preserve the current 10 MiB limit, SHA-256 verification, private temporary-file handling, sandbox mounts, timeout/process-group cleanup, and atomic persistence.

## Adoption gates

Before changing production behavior:

- Add ASGI-level concurrent upload tests that hold several bodies open before parser admission and verify the configured aggregate buffer budget.
- Verify a slow or disconnected client releases upload capacity and temporary files on every exit path.
- Verify parser admission remains held until the underlying blocking worker and child process have terminated and been reaped.
- Measure process RSS (not only tracemalloc) with representative PDF/DOCX inputs, including OCR, across the supported ASGI worker count.
- Verify spool disk quota, directory permissions, cleanup after cancellation/timeout, and behavior when temporary storage is full.
- Preserve fail-closed sandbox behavior and ensure no partial document is visible after cancellation, timeout, or parser failure.
- Define migration/backup/export semantics before changing source_bytes_base64 to BLOB or external file-backed storage.

## Recommendation

Treat upload/body, parser, process, and persistence as separate resource budgets. Do not claim that bounded parser concurrency alone bounds upload memory. The prototype supports investigating a bounded spool-to-file ingestion path, but production adoption remains gated on ASGI cancellation tests, disk-budget controls, end-to-end file-backed parser/persistence contracts, and process-RSS measurements.

## Evidence boundary

Research-only source audit plus synthetic Python heap probes. No production runtime, tests, dependencies, API, schema, auth/ACL, CI workflow, or provider was changed or exercised.


## References

- Python 3.13 tempfile documentation: SpooledTemporaryFile retains data in memory until max_size is exceeded or fileno() is called, then rolls over to disk. https://docs.python.org/3.13/library/tempfile.html
