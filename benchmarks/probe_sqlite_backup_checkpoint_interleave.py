"""Interleave a WAL writer and PASSIVE checkpoint with an online backup.

Research-only local-filesystem probe; not a production backup or SLO test.
Run: python benchmarks/probe_sqlite_backup_checkpoint_interleave.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from typing import Any


def _records_digest(connection: sqlite3.Connection) -> str:
    """Hash ordered record identity and payload with unambiguous framing."""
    digest = hashlib.sha256(b"humanity-os-sqlite-records-v1\0")
    cursor = connection.execute(
        "SELECT batch_id, ordinal, payload FROM records ORDER BY batch_id, ordinal"
    )
    while rows := cursor.fetchmany(256):
        for batch_id, ordinal, payload in rows:
            # SQLite's dynamic typing can store REAL/BLOB values despite the
            # declared column affinities. Never truncate identifiers or hash
            # a different storage class under the same framed representation.
            if type(batch_id) is not int or type(ordinal) is not int:
                raise ValueError("invalid_record_identifier")
            if type(payload) is not str:
                raise ValueError("invalid_record_payload")
            if not (-(1 << 63) <= batch_id < (1 << 63)) or not (
                -(1 << 63) <= ordinal < (1 << 63)
            ):
                raise ValueError("record_identifier_out_of_range")
            payload_bytes = payload.encode("utf-8")
            digest.update(batch_id.to_bytes(8, "big", signed=True))
            digest.update(ordinal.to_bytes(8, "big", signed=True))
            digest.update(len(payload_bytes).to_bytes(8, "big"))
            digest.update(payload_bytes)
    return digest.hexdigest()


def run_probe(
    *,
    seed_rows: int = 1_200,
    writer_rows: int = 100,
    payload_bytes: int = 2_048,
    pages_per_step: int = 1,
) -> dict[str, Any]:
    for name, value in (
        ("seed_rows", seed_rows),
        ("writer_rows", writer_rows),
        ("payload_bytes", payload_bytes),
        ("pages_per_step", pages_per_step),
    ):
        if type(value) is not int or value < 1:
            raise ValueError(f"invalid_{name}")

    with tempfile.TemporaryDirectory(prefix="humanity-os-backup-checkpoint-") as directory:
        root = Path(directory)
        source_path = root / "source.sqlite"
        backup_path = root / "backup.sqlite"
        seed_payload = "s" * payload_bytes
        writer_payload = "w" * payload_bytes

        with closing(sqlite3.connect(source_path)) as setup:
            mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise AssertionError(f"WAL mode unavailable: {mode}")
            setup.execute("PRAGMA wal_autocheckpoint=0")
            setup.execute("PRAGMA foreign_keys=ON")
            setup.executescript(
                """
                CREATE TABLE generation (
                    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                    value INTEGER NOT NULL CHECK(value >= 0)
                );
                INSERT INTO generation VALUES (1, 0);
                CREATE TABLE batches (
                    batch_id INTEGER PRIMARY KEY,
                    expected_rows INTEGER NOT NULL CHECK(expected_rows > 0)
                );
                CREATE TABLE records (
                    batch_id INTEGER NOT NULL REFERENCES batches(batch_id),
                    ordinal INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(batch_id, ordinal)
                );
                """
            )
            setup.execute("INSERT INTO batches VALUES (0, ?)", (seed_rows,))
            setup.executemany(
                "INSERT INTO records VALUES (0, ?, ?)",
                ((index, seed_payload) for index in range(seed_rows)),
            )
            setup.commit()

        with (
            closing(sqlite3.connect(source_path, timeout=10)) as source,
            closing(sqlite3.connect(source_path, timeout=10)) as writer,
            closing(sqlite3.connect(source_path, timeout=10)) as checkpointer,
            closing(sqlite3.connect(backup_path, timeout=10)) as target,
        ):
            for connection in (source, writer, checkpointer):
                connection.execute("PRAGMA busy_timeout=10000")
            writer.execute("PRAGMA foreign_keys=ON")
            observations: list[dict[str, Any]] = []
            writer_committed = False
            initial_total: int | None = None

            def progress(status: int, remaining: int, total: int) -> None:
                nonlocal writer_committed, initial_total
                if initial_total is None:
                    initial_total = total
                event: dict[str, Any] = {
                    "status": status,
                    "remaining": remaining,
                    "total": total,
                }
                if not writer_committed:
                    writer.execute("BEGIN IMMEDIATE")
                    try:
                        writer.execute("INSERT INTO batches VALUES (1, ?)", (writer_rows,))
                        writer.executemany(
                            "INSERT INTO records VALUES (1, ?, ?)",
                            ((index, writer_payload) for index in range(writer_rows)),
                        )
                        writer.execute("UPDATE generation SET value=1 WHERE singleton=1")
                        writer.commit()
                        writer_committed = True
                    except Exception:
                        writer.rollback()
                        raise
                    checkpoint = checkpointer.execute(
                        "PRAGMA wal_checkpoint(PASSIVE)"
                    ).fetchone()
                    if checkpoint is None:
                        raise AssertionError("passive_checkpoint_returned_no_row")
                    event["checkpoint"] = {
                        "busy": checkpoint[0],
                        "log_frames": checkpoint[1],
                        "checkpointed_frames": checkpoint[2],
                    }
                observations.append(event)

            source.backup(target, pages=pages_per_step, progress=progress, sleep=0.001)
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = target.execute("PRAGMA foreign_key_check").fetchall()
            markers = dict(target.execute("SELECT batch_id, expected_rows FROM batches"))
            counts = dict(
                target.execute("SELECT batch_id, COUNT(*) FROM records GROUP BY batch_id")
            )
            generation = target.execute(
                "SELECT value FROM generation WHERE singleton=1"
            ).fetchone()[0]
            source_rows = source.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            backup_rows = target.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            source_digest = _records_digest(source)
            backup_digest = _records_digest(target)
            wal_path = Path(f"{source_path}-wal")
            wal_bytes_after = wal_path.stat().st_size if wal_path.exists() else 0

        if not writer_committed or not observations:
            raise AssertionError("writer_checkpoint_interleave_not_exercised")
        if integrity != "ok":
            raise AssertionError(f"backup_integrity_check_failed:{integrity}")
        if foreign_key_errors:
            raise AssertionError(f"backup_foreign_key_check_failed:{foreign_key_errors[:3]}")
        if markers.keys() != counts.keys():
            raise AssertionError("backup_batch_marker_mismatch")
        if any(counts[key] != expected for key, expected in markers.items()):
            raise AssertionError("backup_contains_partial_batch")
        if generation != int(1 in markers):
            raise AssertionError("backup_generation_and_batch_disagree")
        if source_rows != backup_rows:
            raise AssertionError("backup_does_not_match_final_source_snapshot")
        if source_digest != backup_digest:
            raise AssertionError("backup_record_content_digest_mismatch")

        checkpoint_event = next(event for event in observations if "checkpoint" in event)
        checkpoint = checkpoint_event["checkpoint"]
        if checkpoint["busy"] != 0:
            raise AssertionError(f"PASSIVE checkpoint unexpectedly reported busy: {checkpoint}")
        total_values = [event["total"] for event in observations]
        remaining_values = [event["remaining"] for event in observations]
        restart_signal = max(total_values) > (initial_total or 0) or any(
            later > earlier for earlier, later in pairwise(remaining_values)
        )

        return {
            "result": "PASS",
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": "WAL",
            "seed_rows": seed_rows,
            "writer_rows": writer_rows,
            "payload_bytes": payload_bytes,
            "pages_per_step": pages_per_step,
            "backup_callbacks": len(observations),
            "initial_page_count": initial_total,
            "max_page_count": max(total_values),
            "backup_restart_or_rebase_signal": restart_signal,
            "writer_committed_during_backup": writer_committed,
            "passive_checkpoint_during_backup": checkpoint,
            "wal_bytes_after_interleave": wal_bytes_after,
            "backup_rows": backup_rows,
            "source_rows": source_rows,
            "record_digest_algorithm": "sha256-framed-v1",
            "source_record_digest": source_digest,
            "backup_record_digest": backup_digest,
            "record_content_matches": source_digest == backup_digest,
            "backup_generation": generation,
            "backup_integrity_check": integrity,
            "backup_foreign_key_errors": len(foreign_key_errors),
            "transaction_boundary_invariant": True,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-rows", type=int, default=1_200)
    parser.add_argument("--writer-rows", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=2_048)
    parser.add_argument("--pages-per-step", type=int, default=1)
    args = parser.parse_args()
    try:
        result = run_probe(
            seed_rows=args.seed_rows,
            writer_rows=args.writer_rows,
            payload_bytes=args.payload_bytes,
            pages_per_step=args.pages_per_step,
        )
    except (AssertionError, OSError, sqlite3.Error, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
