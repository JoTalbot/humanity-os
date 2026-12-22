"""Deterministic regression checks for the standalone SQLite research probe."""
from __future__ import annotations

import threading

import pytest

from benchmarks.prototype_sqlite_concurrent_readers_writers import (
    concurrent_round,
    percentile,
    setup,
)


def test_percentile_uses_nearest_rank_for_small_samples() -> None:
    values = list(range(1, 31))
    assert percentile(values, 0.50) == 15
    assert percentile(values, 0.95) == 29
    assert percentile(values, 0.99) == 30


@pytest.mark.parametrize("fraction", [0, -0.1, 1.01])
def test_percentile_rejects_invalid_fraction(fraction: float) -> None:
    with pytest.raises(ValueError):
        percentile([1.0, 2.0], fraction)


def test_percentile_rejects_empty_samples() -> None:
    with pytest.raises(ValueError):
        percentile([], 0.95)


def test_reader_setup_failure_breaks_barrier_and_releases_workers(tmp_path) -> None:
    database = tmp_path / "probe.sqlite3"
    setup(database, "WAL")
    fail_once = threading.Event()

    def injected_reader_connect(path):
        if not fail_once.is_set():
            fail_once.set()
            raise OSError("injected reader setup fault")
        import sqlite3

        connection = sqlite3.connect(path, timeout=2.0)
        connection.execute("PRAGMA busy_timeout = 2000")
        return connection

    with pytest.raises(RuntimeError, match="injected reader setup fault"):
        concurrent_round(database, reader_connect=injected_reader_connect)

    assert not any(
        thread.is_alive()
        for thread in threading.enumerate()
        if thread.name.startswith("sqlite-probe-")
    )
