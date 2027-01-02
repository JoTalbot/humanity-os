from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from research_prototypes.upload_spool_budget import (
    SpoolBudgetExceeded,
    UploadSpoolBudget,
    budgeted_staged_upload,
)


async def chunks(*values: bytes):
    for value in values:
        yield value


def test_budget_tracks_actual_bytes_and_releases_after_success(tmp_path: Path) -> None:
    async def scenario() -> None:
        budget = UploadSpoolBudget(10)
        async with budgeted_staged_upload(
            chunks(b"abc", b"defg"),
            directory=tmp_path,
            max_upload_bytes=8,
            budget=budget,
        ) as upload:
            assert upload.path.read_bytes() == b"abcdefg"
            assert upload.size_bytes == 7
            assert await budget.reserved_bytes() == 7
        assert await budget.reserved_bytes() == 0
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_aggregate_budget_rejects_second_upload_without_leaking_reservation(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        budget = UploadSpoolBudget(7)
        first_entered = asyncio.Event()
        release_first = asyncio.Event()

        async def first_upload() -> None:
            async with budgeted_staged_upload(
                chunks(b"1234"),
                directory=tmp_path,
                max_upload_bytes=8,
                budget=budget,
            ):
                first_entered.set()
                await release_first.wait()

        task = asyncio.create_task(first_upload())
        await asyncio.wait_for(first_entered.wait(), timeout=2)
        assert await budget.reserved_bytes() == 4

        with pytest.raises(SpoolBudgetExceeded, match="aggregate"):
            async with budgeted_staged_upload(
                chunks(b"5678"),
                directory=tmp_path,
                max_upload_bytes=8,
                budget=budget,
            ):
                pytest.fail("over-budget upload must not be yielded")

        assert await budget.reserved_bytes() == 4
        assert len(list(tmp_path.iterdir())) == 1
        release_first.set()
        await task
        assert await budget.reserved_bytes() == 0
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_cancellation_releases_budget_and_removes_partial_file(tmp_path: Path) -> None:
    async def scenario() -> None:
        budget = UploadSpoolBudget(16)
        first_chunk_written = asyncio.Event()

        async def blocked_chunks():
            yield b"partial"
            first_chunk_written.set()
            await asyncio.Event().wait()

        async def consume() -> None:
            async with budgeted_staged_upload(
                blocked_chunks(),
                directory=tmp_path,
                max_upload_bytes=16,
                budget=budget,
            ):
                pytest.fail("incomplete stream must not be yielded")

        task = asyncio.create_task(consume())
        await asyncio.wait_for(first_chunk_written.wait(), timeout=2)
        assert await budget.reserved_bytes() == 7
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert await budget.reserved_bytes() == 0
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_per_upload_limit_releases_partial_reservation(tmp_path: Path) -> None:
    async def scenario() -> None:
        budget = UploadSpoolBudget(16)
        with pytest.raises(ValueError, match="per-upload"):
            async with budgeted_staged_upload(
                chunks(b"1234"),
                directory=tmp_path,
                max_upload_bytes=3,
                budget=budget,
            ):
                pytest.fail("oversized upload must not be yielded")
        assert await budget.reserved_bytes() == 0
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_invalid_chunk_releases_prior_reservation(tmp_path: Path) -> None:
    async def invalid_chunks():
        yield b"prefix"
        yield bytearray(b"not-bytes")  # type: ignore[misc]

    async def scenario() -> None:
        budget = UploadSpoolBudget(16)
        with pytest.raises(TypeError, match="must be bytes"):
            async with budgeted_staged_upload(
                invalid_chunks(),
                directory=tmp_path,
                max_upload_bytes=16,
                budget=budget,
            ):
                pytest.fail("invalid stream must not be yielded")
        assert await budget.reserved_bytes() == 0
        assert list(tmp_path.iterdir()) == []

    asyncio.run(scenario())


def test_invalid_budget_configuration_is_rejected() -> None:
    for value in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive exact integer"):
            UploadSpoolBudget(value)  # type: ignore[arg-type]
