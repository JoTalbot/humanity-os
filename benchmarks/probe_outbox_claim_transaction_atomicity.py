"""Synthetic SQLite probe for atomic Outbox claim identity binding."""

import argparse
import hashlib
import json
import re
import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from threading import Barrier


_HEX_256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ClaimEnvelope:
    event_id: str
    attempt_id: str
    operation_id: str
    workspace_id: str
    payload_sha256: str

    def canonical_bytes(self) -> bytes:
        values = {
            "attempt_id": self.attempt_id, "event_id": self.event_id,
            "operation_id": self.operation_id, "payload_sha256": self.payload_sha256,
            "workspace_id": self.workspace_id,
        }
        return json.dumps(
            values, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def is_well_formed(self) -> bool:
        values = (
            self.event_id,
            self.attempt_id,
            self.operation_id,
            self.workspace_id,
            self.payload_sha256,
        )
        if any(type(value) is not str or not value for value in values):
            return False
        try:
            for value in values:
                value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return bool(_HEX_256.fullmatch(self.payload_sha256))


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize(path: Path) -> None:
    with closing(connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS claim_events (
                event_id TEXT PRIMARY KEY,
                attempt_id TEXT NOT NULL UNIQUE,
                fingerprint TEXT NOT NULL,
                envelope BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS attempts (
                attempt_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL UNIQUE REFERENCES claim_events(event_id),
                state TEXT NOT NULL CHECK (state = 'claimed')
            );
        """)


def claim(path: Path, envelope: ClaimEnvelope, *, authorized: bool = True) -> str:
    if not authorized:
        return "not_authorized"
    if not isinstance(envelope, ClaimEnvelope) or not envelope.is_well_formed():
        return "malformed"
    fingerprint = envelope.fingerprint()
    with closing(connect(path)) as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT fingerprint FROM claim_events WHERE event_id = ?",
                (envelope.event_id,),
            ).fetchone()
            if existing is not None:
                connection.commit()
                return "idempotent" if existing[0] == fingerprint else "event_equivocation"
            prior = connection.execute(
                "SELECT event_id FROM claim_events WHERE attempt_id = ?",
                (envelope.attempt_id,),
            ).fetchone()
            if prior is not None:
                connection.commit()
                return "attempt_already_bound"
            connection.execute(
                "INSERT INTO claim_events VALUES (?, ?, ?, ?)",
                (envelope.event_id, envelope.attempt_id, fingerprint, envelope.canonical_bytes()),
            )
            connection.execute(
                "INSERT INTO attempts VALUES (?, ?, 'claimed')",
                (envelope.attempt_id, envelope.event_id),
            )
            connection.commit()
            return "accepted"
        except sqlite3.IntegrityError:
            connection.rollback()
            return "uniqueness_conflict"
        except Exception:
            connection.rollback()
            raise


def run_probe(path: Path, workers: int = 12) -> dict[str, int]:
    initialize(path)
    barrier = Barrier(workers)
    event = ClaimEnvelope("evt-exact", "attempt-exact", "op-1", "ws-1", "a" * 64)

    def exact(_: int) -> str:
        barrier.wait()
        return claim(path, event)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(exact, range(workers)))
    return {
        "workers": workers,
        "accepted": results.count("accepted"),
        "idempotent": results.count("idempotent"),
        "unexpected": sum(value not in {"accepted", "idempotent"} for value in results),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    print(json.dumps(run_probe(args.database, args.workers), indent=2, sort_keys=True))
