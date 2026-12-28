"""Research-only process-local admission for bounded upload spool files."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from research_prototypes.asgi_upload_spool_lifecycle import (
    StagedUpload,
    staged_upload,
)


class SpoolBudgetExceeded(ValueError):
    """Raised when an upload would exceed the shared process-local spool budget."""


class UploadSpoolBudget:
    """A byte budget shared by upload tasks in one process/event loop.

    The budget counts bytes actually written to active spool files. It does
    not account for unrelated files, filesystem metadata, or other processes.
    """

    def __init__(self, max_reserved_bytes: int) -> None:
        if type(max_reserved_bytes) is not int or max_reserved_bytes <= 0:
            raise ValueError("max_reserved_bytes must be a positive exact integer")
        self.max_reserved_bytes = max_reserved_bytes
        self._reserved_bytes = 0
        self._lock = asyncio.Lock()

    async def _reserve(self, lease: UploadSpoolLease, amount: int) -> None:
        async with self._lock:
            if self._reserved_bytes + amount > self.max_reserved_bytes:
                raise SpoolBudgetExceeded("aggregate upload spool budget exceeded")
            # Update both counters in one non-awaiting critical section. If the
            # caller is cancelled at the await boundary, close() still sees it.
            self._reserved_bytes += amount
            lease._reserved_bytes += amount

    async def _release(self, lease: UploadSpoolLease) -> None:
        async with self._lock:
            amount = lease._reserved_bytes
            if amount > self._reserved_bytes:
                raise RuntimeError("spool budget release exceeds reserved bytes")
            self._reserved_bytes -= amount
            lease._reserved_bytes = 0

    async def reserved_bytes(self) -> int:
        """Return a consistent snapshot of currently reserved payload bytes."""
        async with self._lock:
            return self._reserved_bytes


@dataclass
class UploadSpoolLease:
    """Tracks the byte reservation owned by one in-flight upload."""

    budget: UploadSpoolBudget
    _reserved_bytes: int = 0
    _closed: bool = False

    async def grow(self, amount: int) -> None:
        if type(amount) is not int or amount < 0:
            raise ValueError("reservation growth must be a non-negative exact integer")
        if self._closed:
            raise RuntimeError("spool lease is closed")
        if amount:
            await self.budget._reserve(self, amount)

    async def close(self) -> None:
        if self._closed:
            return
        release_task = asyncio.create_task(self.budget._release(self))
        try:
            await asyncio.shield(release_task)
        except asyncio.CancelledError:
            # Do not let cancellation interrupt the capacity release itself.
            await release_task
            self._closed = True
            raise
        self._closed = True


@asynccontextmanager
async def budgeted_staged_upload(
    chunks: AsyncIterable[bytes],
    *,
    directory: Path,
    max_upload_bytes: int,
    budget: UploadSpoolBudget,
) -> AsyncIterator[StagedUpload]:
    """Stage one bounded upload while enforcing a shared aggregate byte cap.

    Each chunk is reserved before it is written. A budget rejection aborts
    this upload and the underlying staged_upload context removes its partial
    file. The lease is released on success, failure, or task cancellation.
    """
    if type(max_upload_bytes) is not int or max_upload_bytes <= 0:
        raise ValueError("max_upload_bytes must be a positive exact integer")

    lease = UploadSpoolLease(budget)
    total = 0

    async def metered_chunks() -> AsyncIterator[bytes]:
        nonlocal total
        async for chunk in chunks:
            if isinstance(chunk, bytes):
                next_total = total + len(chunk)
                if next_total > max_upload_bytes:
                    raise ValueError("upload exceeds per-upload byte limit")
                await lease.grow(len(chunk))
                total = next_total
            yield chunk

    try:
        async with staged_upload(
            metered_chunks(),
            directory=directory,
            max_bytes=max_upload_bytes,
        ) as upload:
            yield upload
    finally:
        await lease.close()
