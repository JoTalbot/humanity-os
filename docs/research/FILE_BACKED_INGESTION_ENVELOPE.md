# File-backed document ingestion: resource-envelope probe

## Question

What changes in the retained resource envelope if a bounded upload is written to a
private temporary source file as chunks arrive, and the parser receives that path,
instead of retaining a chunk list, joining it into a full `bytes` object, and
having the parser stage another copy?

## Current source shape (main snapshot 2026-12-24)

- `POST /v1/documents/file` iterates `request.stream()`, appends every part to
  `body: list[bytes]`, then calls `b"".join(body)`. The list and joined payload
  remain in scope while `DocumentStore.create_binary()` runs.
- `DocumentStore.create_binary()` accepts only `bytes`, invokes the isolated
  parser, then base64-encodes the complete source into a TEXT column
  (`document_sources.source_bytes_base64`).
- `parse_document_isolated()` writes the bytes to its own temporary source file
  before launching the sandboxed worker. A file-backed ingress contract could
  hand the existing private file path to the worker and remove this staging copy.
- The current source cap is 10 MiB. A file-backed design must preserve this cap,
  private directory/file permissions, parser sandbox read-only access, digest
  validation, media-type checks, OCR opt-in, timeout/process-group cleanup,
  atomic DB persistence, and cleanup on every exit path.

## Prototype

Run:

```sh
python benchmarks/probe_file_backed_ingestion_envelope.py
python benchmarks/probe_file_backed_ingestion_envelope.py --size-mib 10 --concurrency 4
```

The stdlib-only probe compares two synthetic lifetimes in fresh child processes:

1. `buffered-list-join`: retain chunk objects + joined source bytes, stage a
   source file for the parser, and materialize the base64 TEXT value.
2. `file-backed`: write chunks directly to one temporary source file, model the
   parser reading that path, then materialize one full source read for the
   existing base64 TEXT persistence contract.

Both strategies verify source byte count, SHA-256, parser-path SHA-256, and
base64 encoded length. It reports tracemalloc peak, process high-water RSS delta,
temporary source bytes, and elapsed time. Each strategy/concurrency point runs in
a fresh interpreter to avoid cross-case high-water contamination.

## Local measurements

Linux / Python 3.13.5, 64 KiB chunks, fresh child interpreter per strategy:

| Scenario | Strategy | tracemalloc peak | RSS high-water delta | temp source bytes | elapsed |
|---|---|---:|---:|---:|---:|
| 8 MiB × 2 | buffered list + join | 64.05 MiB | 64.39 MiB | 16 MiB | 251.81 ms |
| 8 MiB × 2 | file-backed | 48.17 MiB | 48.48 MiB | 16 MiB | 155.30 ms |
| 10 MiB × 4 | buffered list + join | 146.75 MiB | 147.41 MiB | 40 MiB | 506.78 ms |
| 10 MiB × 4 | file-backed | 106.97 MiB | 107.56 MiB | 40 MiB | 208.84 ms |

All six integrity checks per worker passed in the first scenario; all twelve
passed in the second. Each worker verified source length, SHA-256, parser-path
SHA-256, and base64 encoded length (three grouped checks per worker). These are
single-run synthetic measurements; elapsed time is particularly sensitive to
scheduler/filesystem noise. The RSS values are process high-water deltas, not
live samples or production capacity estimates.

## Interpretation and limitations

- The file-backed scenario still materializes the complete source once for the
  current base64/TEXT persistence API. It is not zero-copy or streaming DB IO.
- The parser operation is represented by hashing the staged file; the probe does
  not launch bubblewrap, pypdf, python-docx, OCR, FastAPI/Starlette, or SQLite.
- Synthetic repeated-byte payloads and thread concurrency do not model request
  scheduling, worker processes, kernel page cache, real document entropy, parser
  expansion, or production deployment topology.
- RSS high-water deltas include interpreter, allocator, thread, and import costs;
  tracemalloc excludes native allocations and filesystem page cache.
- Temporary disk is reported as source-file bytes at the synchronized barrier,
  not filesystem block allocation, WAL, or cleanup crash residue.

## Design implications

A path-backed parser handoff can plausibly remove the ingress chunk-list + joined
bytes retention and avoid a second parser staging file. It does **not** remove the
full-source materialization required by the current base64 TEXT persistence path.
A genuine streaming persistence improvement likely requires a deliberate storage
contract change (for example a BLOB/incremental-write design), migration strategy,
source retrieval compatibility, digest verification, transaction/rollback
semantics, and disk quota policy. This probe is insufficient to select or ship
that design.

## Production acceptance gates

Before any adoption: bounded pre-body admission; per-request and aggregate
temporary-disk quotas; secure private temp directory and no-follow/path ownership
checks; exact source-size enforcement while streaming; parser sandbox mount/ACL
review; cancellation and subprocess process-group cleanup; deterministic cleanup
after success, parse error, timeout, caller cancellation, and abrupt termination;
content hash and media-type validation; atomic document/chunk/source/authorship
persistence; migration and source-download compatibility; exact-head CI and
independent review. No production change is proposed by this research PR.
