"""Measure SQLite WAL reader/writer behavior during a full admission audit.

This is a disposable research model, not a production admission implementation.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE ledger_generation (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation INTEGER NOT NULL CHECK (generation >= 0)
);
INSERT INTO ledger_generation(singleton, generation) VALUES (1, 0);
CREATE TABLE ledger_entry (
    id INTEGER PRIMARY KEY,
    primary_value TEXT NOT NULL,
    shadow_value TEXT NOT NULL
);
"""


def _validate_options(rows: int, hold_ms: int, busy_timeout_ms: int) -> None:
    if type(rows) is not int or not 1 <= rows <= 100_000:
        raise ValueError("rows must be an integer in [1, 100000]")
    if type(hold_ms) is not int or not 0 <= hold_ms <= 5_000:
        raise ValueError("hold_ms must be an integer in [0, 5000]")
    if type(busy_timeout_ms) is not int or not 1 <= busy_timeout_ms <= 10_000:
        raise ValueError("busy_timeout_ms must be an integer in [1, 10000]")


def _connect(database: Path, *, timeout_ms: int = 5_000) -> sqlite3.Connection:
    connection = sqlite3.connect(database, timeout=timeout_ms / 1_000)
    connection.execute(f"PRAGMA busy_timeout = {timeout_ms}")
    return connection


def run_probe(
    *, rows: int = 1_000, hold_ms: int = 100, busy_timeout_ms: int = 50
) -> dict[str, Any]:
    """Hold the audit writer lock while independently sampling a reader and writer."""
    _validate_options(rows, hold_ms, busy_timeout_ms)
    with tempfile.TemporaryDirectory(prefix="admission-audit-contention-") as directory:
        database = Path(directory) / "ledger.sqlite"
        with closing(_connect(database)) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            connection.executemany(
                "INSERT INTO ledger_entry(id, primary_value, shadow_value) VALUES (?, ?, ?)",
                ((index, f"value-{index}", f"value-{index}") for index in range(1, rows + 1)),
            )
            connection.commit()

        audit_ready = threading.Event()
        writer_attempting = threading.Event()
        audit_errors: list[sqlite3.Error | AssertionError | RuntimeError] = []
        audit_metrics: dict[str, float | int] = {}

        def hold_audit_writer() -> None:
            connection = _connect(database)
            started = time.perf_counter()
            try:
                connection.execute("BEGIN IMMEDIATE")
                scan_started = time.perf_counter()
                ledger_rows = connection.execute(
                    "SELECT id, primary_value, shadow_value FROM ledger_entry ORDER BY id"
                ).fetchall()
                if any(primary != shadow for _, primary, shadow in ledger_rows):
                    raise AssertionError("audit detected a ledger mismatch")
                audit_metrics["scan_ms"] = (time.perf_counter() - scan_started) * 1_000
                audit_metrics["audited_rows"] = len(ledger_rows)
                audit_ready.set()
                if not writer_attempting.wait(timeout=5):
                    raise RuntimeError("competing writer did not reach BEGIN IMMEDIATE")
                # Start the controlled hold only after the competing writer is
                # poised to contend; reader sampling time is excluded.
                time.sleep(hold_ms / 1_000)
                connection.commit()
                audit_metrics["writer_lock_ms"] = (time.perf_counter() - started) * 1_000
            except (sqlite3.Error, AssertionError, RuntimeError) as error:
                audit_errors.append(error)
                audit_ready.set()
                connection.rollback()
            finally:
                connection.close()

        audit_thread = threading.Thread(target=hold_audit_writer, daemon=True)
        audit_thread.start()
        if not audit_ready.wait(timeout=5):
            raise RuntimeError("audit did not reach its locked scan phase")
        if audit_errors:
            audit_thread.join(timeout=5)
            raise RuntimeError("audit probe failed") from audit_errors[0]

        reader = _connect(database)
        reader_started_at = time.perf_counter()
        try:
            reader_count = int(
                reader.execute("SELECT COUNT(*) FROM ledger_entry").fetchone()[0]
            )
        finally:
            reader.close()
        reader_ms = (time.perf_counter() - reader_started_at) * 1_000

        writer = _connect(database, timeout_ms=busy_timeout_ms)
        writer_started_at = time.perf_counter()

        def signal_writer_attempt(statement: str) -> None:
            if statement.strip().upper() == "BEGIN IMMEDIATE":
                writer_attempting.set()

        writer.set_trace_callback(signal_writer_attempt)
        try:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute(
                "UPDATE ledger_entry SET primary_value = ?, shadow_value = ? WHERE id = 1",
                ("writer-update", "writer-update"),
            )
            writer.execute(
                "UPDATE ledger_generation SET generation = generation + 1 WHERE singleton = 1"
            )
            writer.commit()
            writer_outcome = "committed"
        except sqlite3.OperationalError as error:
            writer.rollback()
            if "locked" not in str(error).lower():
                raise
            writer_outcome = "busy"
        finally:
            writer.close()
        writer_wait_ms = (time.perf_counter() - writer_started_at) * 1_000

        audit_thread.join(timeout=5)
        if audit_thread.is_alive():
            raise RuntimeError("audit thread did not finish")
        if audit_errors:
            raise RuntimeError("audit probe failed") from audit_errors[0]
        if reader_count != rows:
            raise AssertionError("WAL reader did not observe the complete ledger")

        return {
            "sqlite_version": sqlite3.sqlite_version,
            "rows": rows,
            "hold_ms": hold_ms,
            "busy_timeout_ms": busy_timeout_ms,
            "audited_rows": int(audit_metrics["audited_rows"]),
            "audit_scan_ms": round(float(audit_metrics["scan_ms"]), 3),
            "audit_writer_lock_ms": round(float(audit_metrics["writer_lock_ms"]), 3),
            "reader_rows": reader_count,
            "reader_ms": round(reader_ms, 3),
            "writer_outcome": writer_outcome,
            "writer_wait_ms": round(writer_wait_ms, 3),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000)
    parser.add_argument("--hold-ms", type=int, default=100)
    parser.add_argument("--busy-timeout-ms", type=int, default=50)
    args = parser.parse_args()
    try:
        result = run_probe(
            rows=args.rows, hold_ms=args.hold_ms, busy_timeout_ms=args.busy_timeout_ms
        )
    except (OSError, sqlite3.Error, ValueError, RuntimeError, AssertionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
