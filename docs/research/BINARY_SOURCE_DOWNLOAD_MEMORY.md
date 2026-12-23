# Binary source download memory amplification

## Question

What additional resident memory does a worker use when it retrieves one stored
binary source through the current base64-text representation, verifies its
SHA-256 digest, and retains the decoded bytes for an HTTP response?

## Source audit

The current path is:

1. `DocumentStore.get_source_file()` selects
   `document_sources.source_bytes_base64` as a SQLite TEXT value.
2. `base64.b64decode(..., validate=True)` creates a new bytes object.
3. The method hashes the decoded bytes and returns them in a dictionary.
4. `GET /v1/documents/{document_id}/source` passes the complete bytes object to
   Starlette `Response`; this is not a streaming response.

The stored base64 text and decoded bytes are both live while the integrity
check runs. SQLite's row/page-cache allocations also contribute to the observed
process memory. The source limit is 10 MiB, so the base64 representation alone
is approximately 13.33 MiB before the decoded 10 MiB payload is counted.

## Probe and method

Run:

```bash
python benchmarks/probe_binary_source_download_memory.py \
  --size-mib 10 --workers 1 2 4 --repeats 3
```

The probe creates a temporary SQLite table with the same relevant storage
shape (base64 TEXT plus SHA-256), then uses independent spawned Python workers.
Each worker reads the row, strictly decodes it, verifies the digest, and holds
both the encoded row value and decoded bytes at a synchronized RSS sampling
point. It reports per-worker RSS deltas and the sum of those deltas.

This is a synthetic read-path model, not an invocation of
`DocumentStore.get_source_file()`, the FastAPI endpoint, or an HTTP server.
RSS sums are not unique physical memory: shared pages may be counted in more
than one process. The probe does not sample PSS, ASGI buffering, response
transport buffers, or production worker topology.

## Observations

Linux, Python 3.13.5, 10 MiB source, three fresh-process repetitions:

| Concurrent workers | Median per-worker RSS delta | Median sum of worker RSS deltas |
|---:|---:|---:|
| 1 | 37.23 MiB | 37.23 MiB |
| 2 | 37.24 MiB | 74.47 MiB |
| 4 | 37.24 MiB | 148.96 MiB |

Every decoded payload passed exact length and SHA-256 verification. The
summed-RSS ranges were 37.23–37.24 MiB, 74.46–74.48 MiB, and 148.89–148.96 MiB
respectively.

Additional 1 MiB and 5 MiB runs showed median per-worker RSS deltas of 4.57
MiB and 18.91 MiB. The 1 MiB / four-worker case had a wider summed-RSS range
(17.54–18.28 MiB). These are environment-specific observations, not a
capacity guarantee.

## Interpretation

- The measured peak includes SQLite row/page-cache allocations, the base64
  text, decoded bytes, and interpreter/runtime effects. It must not be described
  as a pure 2.33x base64 multiplier.
- Four concurrent synthetic 10 MiB reads produced a 148.96 MiB sum of worker
  RSS deltas. This is an accounting sum, not a claim of 148.96 MiB unique
  physical memory or a production capacity limit.
- The current API returns a fully materialized bytes response. Download-side
  memory therefore deserves a separate budget from upload buffering and parser
  worker memory.

## Follow-up gates

Before changing production storage or response behavior:

1. Add a real-schema integration benchmark that invokes
   `DocumentStore.get_source_file()` with the actual authorship/visibility
   schema and representative stored sources.
2. Measure PSS and whole-service memory with the actual ASGI server and
   concurrent HTTP downloads; include response transport and worker topology.
3. Compare the current base64 TEXT representation with a BLOB or staged-file
   prototype while preserving SHA-256 verification, authorization, no-store
   behavior, and cleanup on disconnect.
4. Do not stream unverified bytes to a client. Any streaming design must define
   when integrity verification completes and how temporary resources are
   cleaned up after cancellation or disconnect.

## Scope

Research only. No production runtime, schema, API, authorization, tests,
dependencies, CI workflows, or operational settings changed. No deployment,
release, workflow dispatch, or merge was performed.
