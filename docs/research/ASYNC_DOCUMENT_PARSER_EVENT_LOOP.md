# Research: synchronous document parsing inside an async route

## Executive finding

The binary-document upload endpoint is declared with `async def`, but after
streaming and collecting the request body it calls
`documents.create_binary(...)` directly. That method synchronously calls
`parse_document_isolated(...)`, which launches a child with
`subprocess.Popen` and waits using `process.communicate(timeout=15)`.

This is a concrete event-loop blocking call chain:

1. `src/humanity_os/app.py`: `async def create_binary_document` streams the
   body and then directly invokes `documents.create_binary`.
2. `src/humanity_os/documents.py`: `DocumentStore.create_binary` calls
   `parse_document_isolated` before persisting the parsed document.
3. `src/humanity_os/isolated_document_parser.py`:
   `parse_document_isolated` uses `Popen.communicate(timeout=...)` and
   performs synchronous file and subprocess operations.

Python does not automatically move a synchronous function called from an
`async def` handler to a worker thread. While this call is waiting, the ASGI
event loop cannot run other coroutines assigned to that same event loop.
Depending on server worker count and traffic, unrelated async requests,
timeouts, streaming responses, and graceful shutdown coordination may be
delayed. The parser's 15-second timeout bounds one wait, but does not make it
non-blocking.

## Evidence and limits

- Static source inspection on the repository default branch, commit
  `7ab4ea8cbd58aec9872331e5f38c5a961dd124f5`.
- Upload handler: `src/humanity_os/app.py`, route
  `POST /v1/documents/file`.
- Synchronous parser/store path: `src/humanity_os/documents.py`,
  `DocumentStore.create_binary`.
- Child process wait: `src/humanity_os/isolated_document_parser.py`,
  `parse_document_isolated`.
- No production request, FastAPI server, bubblewrap worker, or untrusted file
  was executed for this research. No production latency or user-visible outage
  is claimed.

## Prototype

Run the standard-library-only scheduling probe:

```sh
python benchmarks/probe_async_parser_event_loop.py
```

It compares a synchronous `time.sleep` scheduling stand-in performed inline
in an async coroutine with the same blocking operation moved to
`asyncio.to_thread`. The sleep represents the event-loop occupancy of a
synchronous subprocess wait; it is not a parser or subprocess benchmark. A
periodic heartbeat records event-loop scheduling delay. The probe does not
import the application or simulate parser CPU/memory use; it isolates the
scheduling mechanism only.

One local Python execution with a 200 ms stand-in and 5 ms heartbeat measured:
inline maximum heartbeat delay 195.226 ms; thread-offloaded maximum delay
1.156 ms. These are a single synthetic observation in this execution
environment, not production latency or a general benchmark result.

## Design implications to validate before implementation

1. Offload the blocking parse-and-persist call from the ASGI event loop using
   the project's supported AnyIO/Starlette thread-pool mechanism, or make the
   entire operation genuinely asynchronous.
2. Add explicit bounded parser admission. Thread offloading alone can permit
   many concurrent 768 MiB workers; the existing per-worker RLIMIT values are
   not a host-wide aggregate budget.
3. Define cancellation behavior. Cancelling an HTTP request does not
   automatically stop a synchronous function already running in a thread.
   Preserve explicit child-process-group termination and reaping on timeout,
   cancellation, and exceptional exits.
4. Keep SQLite writes atomic and preserve the current fail-closed behavior if
   sandbox creation fails. Do not add an unsandboxed fallback.
5. Add an integration test with a deliberately delayed parser stub and a
   concurrent lightweight endpoint/heartbeat. Assert the lightweight request
   remains responsive while parsing is in progress; separately test bounded
   admission and cancellation cleanup.

## Recommendation

Treat this as a high-confidence architectural risk from the call structure,
not yet a reproduced production incident. Prototype the offload plus bounded
admission design in an isolated branch, then validate with ASGI-level tests
before changing production behavior. Coordinate with the parser cancellation
research (PR #1307) because cancellation semantics and process cleanup must be
designed together.
