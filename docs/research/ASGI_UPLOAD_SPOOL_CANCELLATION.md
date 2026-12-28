# ASGI upload spool cancellation and cleanup probe

**Status:** research-only lifecycle prototype; not wired into production.  
**Date:** 2026-12-28  
**Owner:** Agent 5

## Research question

The existing upload-body buffering research identified cancellation/disconnect cleanup and temporary-disk quotas as requirements for any future stream-to-file design. This probe isolates the resource lifecycle: if an upload is cancelled while chunks are arriving, rejected for size/type, or fails during downstream consumption, does a staged file remain behind?

## Prototype

`research_prototypes/asgi_upload_spool_lifecycle.py` models a candidate async context manager:

- creates a private temporary file in a caller-provided directory;
- accepts only bytes chunks and enforces an exact positive integer byte limit;
- does not expose a path to the consumer until the entire stream is consumed, flushed, and fsynced;
- removes the staged file on normal exit, task cancellation, input failure, size rejection, or consumer exception.

The tests exercise cancellation while awaiting the next chunk and cancellation after the complete staged path has been yielded to simulated parser work. They also cover size/type rejection, mode 0600, and cleanup after a downstream exception.

## Result and interpretation

The intended lifecycle invariant is that a partially received upload is never handed to a parser, and a staged path is scoped to the consumer context. Cooperative asyncio cancellation unwinds the async context manager and removes the file in the tested paths.

This is a resource-lifecycle model, not a FastAPI/Starlette integration test. It does not establish how Uvicorn, reverse proxies, client disconnects, multipart parsers, or the current route propagate cancellation. It also does not cover abrupt process termination: Python `finally` blocks do not run after `SIGKILL` or power loss, so a production spool directory needs startup/periodic orphan cleanup with ownership, age, and active-writer safeguards.

## Operational requirements not solved here

- Enforce per-upload and aggregate temporary-disk quotas, including concurrent workers.
- Keep staging on a filesystem with adequate free-space monitoring and restrictive permissions.
- Bound chunk sizes at the ASGI/server/proxy layers; route accounting cannot prevent an oversized chunk from already being allocated.
- Ensure the parser consumes the staged file before context exit and never retains a path or open descriptor afterward.
- Define disconnect/cancellation semantics for parser subprocesses and wait for child termination before unlinking on platforms that prohibit deleting open files.
- Reconcile orphan cleanup with active uploads across processes; a simple age-only sweep can delete a slow but live upload.
- Test the actual supported deployment topology before replacing the current in-memory route.

## Evidence boundary

The focused tests use deterministic async generators and a local temporary directory. They do not measure RSS, disk throughput, parser memory, SQLite/WAL effects, multi-worker contention, Windows handle semantics, or abrupt process death. No production upload contract, runtime code, or deployment setting is changed.

## Reproduction

```bash
pytest -q tests/test_asgi_upload_spool_lifecycle.py
```
