from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from research_prototypes.asgi_upload_spool_lifecycle import staged_upload


async def chunks(*values: bytes):
    for value in values:
        yield value


def test_spool_is_complete_inside_context_and_removed_after_success(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with staged_upload(
            chunks(b"alpha", b"-", b"omega"),
            directory=tmp_path,
            max_bytes=32,
        ) as upload:
            assert upload.size_bytes == 11
            assert upload.path.read_bytes() == b"alpha-omega"
            assert upload.path.stat().st_mode & 0o777 == 0o600
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_over_limit_stream_removes_partial_spool(tmp_path: Path) -> None:
    async def scenario() -> None:
        with pytest.raises(ValueError, match="byte limit"):
            async with staged_upload(
                chunks(b"1234", b"5678"),
                directory=tmp_path,
                max_bytes=7,
            ):
                pytest.fail("partial upload must never be yielded")
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_invalid_chunk_removes_partial_spool(tmp_path: Path) -> None:
    async def invalid_chunks():
        yield b"valid-prefix"
        yield bytearray(b"not-bytes")  # type: ignore[misc]

    async def scenario() -> None:
        with pytest.raises(TypeError, match="must be bytes"):
            async with staged_upload(
                invalid_chunks(),
                directory=tmp_path,
                max_bytes=64,
            ):
                pytest.fail("invalid upload must never be yielded")
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_cancellation_while_waiting_for_next_chunk_removes_partial_spool(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        waiting = asyncio.Event()

        async def blocked_chunks():
            yield b"partial"
            waiting.set()
            await asyncio.Event().wait()

        async def consume() -> None:
            async with staged_upload(
                blocked_chunks(),
                directory=tmp_path,
                max_bytes=64,
            ):
                pytest.fail("incomplete stream must never be yielded")

        task = asyncio.create_task(consume())
        await asyncio.wait_for(waiting.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_cancellation_during_consumer_work_removes_completed_spool(tmp_path: Path) -> None:
    async def scenario() -> None:
        entered = asyncio.Event()

        async def consume() -> None:
            async with staged_upload(
                chunks(b"complete"),
                directory=tmp_path,
                max_bytes=64,
            ) as upload:
                assert upload.path.read_bytes() == b"complete"
                entered.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_consumer_exception_removes_completed_spool(tmp_path: Path) -> None:
    async def scenario() -> None:
        with pytest.raises(RuntimeError, match="parser failed"):
            async with staged_upload(
                chunks(b"complete"),
                directory=tmp_path,
                max_bytes=64,
            ):
                raise RuntimeError("parser failed")
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_invalid_limits_fail_before_creating_a_file(tmp_path: Path) -> None:
    async def scenario() -> None:
        for value in (0, -1, True, 1.5):
            with pytest.raises(ValueError, match="exact integer"):
                async with staged_upload(
                    chunks(b"unused"),
                    directory=tmp_path,
                    max_bytes=value,  # type: ignore[arg-type]
                ):
                    pytest.fail("invalid limit must not yield")
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())
