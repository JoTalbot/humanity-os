"""Research-only async upload spool lifecycle model.

This is a candidate primitive for experiments, not wired into the ASGI route.
"""
from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StagedUpload:
    path: Path
    size_bytes: int


@asynccontextmanager
async def staged_upload(
    chunks: AsyncIterable[bytes],
    *,
    directory: Path,
    max_bytes: int,
) -> AsyncIterator[StagedUpload]:
    """Spool a complete bounded stream and always unlink it on context exit.

    The completed path is yielded only after the stream is fully consumed,
    flushed, and fsynced. The caller owns the yielded path only for the
    duration of the context; it must not retain the path afterward.
    """
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive exact integer")
    if not directory.is_dir():
        raise ValueError("spool directory must already exist")

    descriptor, name = tempfile.mkstemp(prefix="humanity-upload-", dir=directory)
    path = Path(name)
    total = 0
    try:
        with os.fdopen(descriptor, "wb") as target:
            async for chunk in chunks:
                if not isinstance(chunk, bytes):
                    raise TypeError("upload chunks must be bytes")
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("upload exceeds byte limit")
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        yield StagedUpload(path=path, size_bytes=total)
    finally:
        path.unlink(missing_ok=True)
