# ASGI whole-body response retention under downstream backpressure

## Question

Does the current document-source endpoint expose a streaming response boundary, or
does it hand the complete source bytes to Starlette as one response body?

## Source inspection (current main)

At the current source path, `GET /v1/documents/{document_id}/source` calls
`DocumentStore.get_source_file()`, then returns Starlette `Response(content=source["content"])`.
The store selects the full base64 TEXT value, decodes it, verifies SHA-256, and
returns a complete `bytes` object. This means the route is not a streaming
producer: the complete decoded source exists before response transmission begins.

This is a source-level lifecycle observation, not a measurement of Uvicorn,
kernel socket buffers, TLS buffers, proxy buffering, or actual client throughput.

## Prototype

Run:

```bash
python benchmarks/probe_asgi_response_backpressure.py --workers 4 --payload-mib 4
```

The standard-library probe models the ASGI whole-body send contract: each worker
retains a complete response body while its downstream `send` coroutine is
blocked. It verifies exact byte counts and distinct SHA-256 values before
releasing the barrier. It deliberately does not claim to be a Starlette,
Uvicorn, network, or production endpoint benchmark.

## Interpretation

For N concurrent responses of B bytes, the application-level complete-body
payload residency at this boundary is at least N × B bytes while each send is
blocked, excluding the store's base64 string, decoded copy, Python object
overhead, ASGI server buffers, and transport buffers. The prototype makes this
retention condition explicit; it does not estimate total RSS or PSS.

A future production-shaped experiment should:
1. seed real binary source rows through the production schema and authorization path;
2. launch the actual FastAPI app under Uvicorn in a separate process;
3. use slow loopback clients and sample server RSS/PSS while downloads are in flight;
4. verify status, headers, byte count, and SHA-256 for every response;
5. compare the current Response path with a carefully designed streaming/file-backed
   alternative without weakening no-store, nosniff, workspace authorization, or
   integrity verification.

No streaming migration is recommended from this probe alone. A safe implementation
would need to preserve integrity validation before bytes are released, define
file/temporary-storage cleanup on disconnect, and bound concurrent downloads.

## Evidence boundary

- Source inspected on main; route passes the complete verified bytes to Starlette Response.
- The checked-in prototype models blocked ASGI send and exact payload integrity.
- No live server, HTTP socket, TLS, reverse proxy, PSS, production database, or
  real concurrent client experiment is included.
- No production runtime, schema, API, auth/ACL, workspace policy, tests, dependencies,
  CI workflows, or defaults are changed.
