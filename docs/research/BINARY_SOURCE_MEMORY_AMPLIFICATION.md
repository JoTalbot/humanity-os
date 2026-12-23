# Binary source memory amplification: research probe

## Question

What additional process memory can be retained when a binary document upload keeps the original bytes, creates the base64 representation used by `document_sources.source_bytes_base64`, and also retains extracted text/chunks?

## Source-level observations (main HEAD `3ba0876864407d2e29c70f902bdeb2671a9bdb4b`)

- `DocumentStore.create_binary()` receives the complete `bytes` object and passes it to `parse_document_isolated()`.
- The parser writes the source bytes to a temporary file, then reads the bounded worker response from a temporary output file. The parent validates/decodes that response.
- Persistence creates a base64 byte object and then an ASCII `str` via `base64.b64encode(data).decode("ascii")`, which is bound as SQLite text.
- Extracted text and a list of overlapping chunk strings are also live during persistence. The method then calls `get()` after the transaction, so returned metadata/chunks are materialized again.
- The source cap is 10 MiB and worker output cap is 8 MiB. These are per-upload bounds, not aggregate concurrent-upload limits.

## Prototype

`benchmarks/benchmark_binary_source_memory.py` runs each scenario in a fresh interpreter and holds concurrent synthetic upload payloads at a barrier. It retains:
- original source bytes;
- decoded base64 text (the transient base64 byte buffer is created during encoding and then released);
- extracted text;
- overlapping chunk strings.

It checks source length, encoded length, and SHA-256, then reports process high-water RSS delta. Use `--size-mib`, `--extracted-mib`, and `--concurrency` to vary the envelope.

## Smoke validation

- Executed the checked-in probe logic in a local Python 3.13 process at 2 MiB source × 2 concurrent uploads and 1 MiB extracted text per upload. Integrity checks passed; reported high-water RSS delta was 19.25 MiB.\n- This is one small smoke sample only. It is not a stable benchmark, production capacity estimate, or comparison against a real ASGI upload.\n\n
## Interpretation limits

- This isolates Python object retention and concurrency, not the full FastAPI/Starlette request-body lifecycle, parser child RSS, SQLite page cache, filesystem cache, OCR, or production worker topology.
- `ru_maxrss` is a process high-water mark, not a live RSS sampler. Baseline subtraction is approximate and allocator/interpreter/thread overhead is included.
- Synthetic repeated-byte payloads are not representative of real document entropy; no compression ratio, database file growth, or WAL behavior is inferred.
- The probe deliberately does not estimate a safe concurrency limit. Deployment worker count, request buffering, parser admission, temp-disk quotas, and cleanup must be measured together before any production policy is chosen.

## Decision

Treat source-size limits as per-request validation only. Before adopting a production memory budget, measure actual ASGI request buffering and parser completion with multiple server processes, and include aggregate temporary-disk and SQLite/WAL headroom. Do not replace the existing source persistence path based on this synthetic probe alone.
