# ASGI upload live-representation budget model

**Status: source-derived arithmetic model only. Not an RSS measurement, benchmark, or production capacity estimate.**

## Question

How many payload bytes can be simultaneously represented during the current binary upload path, before counting parser, allocator, SQLite, and server overhead?

## Source facts inspected on main

- `src/humanity_os/app.py` streams request parts into `body: list[bytes]`, counts their lengths, and calls `b"".join(body)` after enforcing `MAX_SOURCE_BYTES`.
- The route does not enforce a maximum size for an individual ASGI stream part. The 64 KiB value in this model is an explicit assumption for a conditional chunk-count estimate, not an ASGI/Uvicorn guarantee or application limit.
- `src/humanity_os/documents.py` receives the joined `bytes` object and evaluates `base64.b64encode(data).decode("ascii")` for the `document_sources.source_bytes_base64` insert.
- The route's `body` list remains live while the awaited/synchronous `create_binary` call executes. Thus the original chunks can coexist with the joined body and later encoded representations.

## Model

Let (S) be source bytes and (B = 4 \lceil S/3 \rceil) be Base64 output characters.

- Before joining: approximately (S) payload bytes across chunk objects.
- During join: approximately (S) chunk payload + (S) joined payload = (2S).
- During Base64 encoding/decoding: approximately (S) chunks + (S) joined bytes + (B) temporary Base64 bytes + (B) ASCII string payload = (2S + 2B).

For the 10 MiB source limit, the arithmetic model gives:
- Base64 length: 13,981,016 bytes/characters.
- Join phase payload-only live bytes: 20 MiB.
- Base64 conversion phase payload-only live bytes: 48,933,552 bytes (about 46.67 MiB).

The script `benchmarks/model_asgi_upload_live_bytes.py` makes this calculation reproducible. Its chunk-count field is explicitly conditional on every yielded part being no larger than the supplied `--chunk-bytes` assumption; it is not an upper bound guaranteed by the current route.

## Interpretation limits

This is a deliberately narrow payload-liveness model. It excludes Python object/list/allocator overhead, ASGI/Uvicorn buffers, request headers, parsed PDF/DOCX structures, extracted text, chunk records, SQLite binding/page cache/WAL, return-value construction, and concurrent requests. The exact overlap and allocator retention must be measured in fresh server processes before drawing memory conclusions. The Base64 temporary/str overlap is a CPython implementation-level expectation, not a portable language guarantee.

Do not multiply this number into a production capacity claim. A concurrency budget requires measured per-request peak deltas under representative payloads, chunk sizes, parser paths, and persistence behavior, plus process/cgroup attribution.

## Prototype and validation

The model is pure arithmetic and has focused tests for the 10 MiB boundary, partial final chunks, and invalid/boolean inputs. No runtime upload, RSS/PSS, parser, SQLite, or load experiment was performed in this batch. Repository pytest/Ruff and exact-head CI are not claimed.

## Adoption gate

Use this model to prioritize a follow-up experiment comparing:
1. current list-of-chunks plus join;
2. a single pre-sized mutable buffer;
3. bounded spooling to a temporary file followed by parser input.

Any production change must preserve the 10 MiB rejection behavior, media-type validation, parser isolation, source digest, authorship transaction, and cleanup semantics. No implementation recommendation is made from arithmetic alone.
