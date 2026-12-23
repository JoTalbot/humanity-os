# Research: compare upload buffering with a spooled-file prototype

## Question

Can a file-backed upload buffer reduce Python-heap amplification before parser admission, without claiming that it is a drop-in production replacement?

## Method

Run:

```sh
python benchmarks/benchmark_document_upload_spooling.py
```

The standard-library probe compares three strategies for the same deterministic byte stream:

1. `list+join`: mirrors the current route's retained chunk list plus joined bytes.
2. `bytearray+bytes`: grows one bytearray, then converts it to the immutable bytes object expected by the current store API.
3. `SpooledTemporaryFile`: writes chunks incrementally and rolls to a temporary file after the configured memory threshold (default 1 MiB).

Every strategy verifies exact byte count and SHA-256. The probe reports Python-tracked peak allocation and elapsed wall time. It executes one strategy at a time in one process.

## Executed local observation

The committed script was executed in the local Linux container with Python 3.13, 10 MiB source, 64 KiB chunks, and 1 MiB spool threshold. One run per strategy:

| Strategy | tracemalloc peak | Elapsed | Content |
|---|---:|---:|---|
| list + join | 20.02 MiB | 73.53 ms | SHA-256 matched |
| bytearray + bytes | 20.90 MiB | 15.41 ms | SHA-256 matched |
| SpooledTemporaryFile | 1.26 MiB | 16.88 ms | SHA-256 matched; rolled to disk |

A second 2 MiB smoke run also verified byte counts and matching digests for all three strategies. These are single-run exploratory measurements, not statistically stable performance results. Timings are sensitive to filesystem cache, temporary-directory placement, allocator state, and runtime noise. The lower Python-heap peak for the spooled strategy is the main observation; it does not represent total process RSS or disk pressure.

## Interpretation

- Replacing the chunk list with a bytearray does not solve peak memory if the current API still requires conversion to a second immutable bytes object.
- A spooled/file-backed interface can keep Python-tracked upload buffering near the configured in-memory threshold, at the cost of temporary-file I/O and disk capacity.
- The current `DocumentStore.create_binary(bytes)` / isolated parser contract accepts the complete bytes payload. Therefore this probe is not an implementation path that can be adopted without an API and parser-interface redesign.
- Upload admission, parser admission, and parser-process resource limits remain separate controls. Spooling alone does not limit concurrent uploads, temporary disk use, or slow-client occupancy.

## Production adoption gates

Before considering a production change:

1. Introduce an explicit file-backed parser input contract with ownership/lifetime rules; do not silently change the bytes API.
2. Enforce a hard aggregate temporary-disk budget, per-upload size limit, bounded concurrent upload admission, and upload/read deadline.
3. Close and unlink temporary files on success, parser error, client disconnect, timeout, cancellation, and application shutdown.
4. Preserve SHA-256 verification, private file permissions, sandbox mount restrictions, process-group cleanup, and atomic document persistence.
5. Add ASGI-level concurrent/slow/disconnected upload tests and process-RSS + temporary-disk measurements across supported server worker counts.
6. Compare representative PDF/DOCX/OCR workloads, not only repeated synthetic bytes.

## Validation and limitations

- Committed script: `python -m py_compile` PASS.
- Default 10 MiB run: PASS; all strategies produced identical SHA-256 and exact byte count.
- Reduced 2 MiB smoke run: PASS; all strategies produced identical SHA-256 and exact byte count.
- Ruff is not installed in the local container; no local Ruff result is claimed. Exact-head GitHub Actions remains the authoritative repository lint/package gate.
- This does not exercise FastAPI/ASGI, the real parser, bubblewrap, OCR, SQLite, multi-process server concurrency, or production storage. It does not establish an OOM, a safe concurrency limit, or a production performance improvement.

No production code, API, schema, dependencies, tests, auth/ACL, CI workflow, or runtime policy is changed.
