"""Synthetic SQLite probe for the unified eight-field Outbox claim envelope."""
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
_MAX_SAFE_INTEGER = (1 << 53) - 1


@dataclass(frozen=True)
class ClaimEnvelope:
    event_id: str
    attempt_id: str
    operation_id: str
    operation_version: int
    workspace_id: str
    payload_sha256: str
    authorization_revision: str
    claim_token_digest: str

    def values(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "attempt_id": self.attempt_id,
            "operation_id": self.operation_id,
            "operation_version": self.operation_version,
            "workspace_id": self.workspace_id,
            "payload_sha256": self.payload_sha256,
            "authorization_revision": self.authorization_revision,
            "claim_token_digest": self.claim_token_digest,
        }

    def is_well_formed(self) -> bool:
        strings = (
            self.event_id, self.attempt_id, self.operation_id, self.workspace_id,
            self.payload_sha256, self.authorization_revision, self.claim_token_digest,
        )
        if any(type(value) is not str or not value for value in strings):
            return False
        try:
            for value in strings:
                value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        if type(self.operation_version) is not int or not (
            1 <= self.operation_version <= _MAX_SAFE_INTEGER
        ):
            return False
        return bool(
            _HEX_256.fullmatch(self.payload_sha256)
            and _HEX_256.fullmatch(self.claim_token_digest)
        )

    def canonical_bytes(self) -> bytes:
        return json.dumps(
            self.values(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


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
                operation_id TEXT NOT NULL,
                operation_version INTEGER NOT NULL,
                workspace_id TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                authorization_revision TEXT NOT NULL,
                claim_token_digest TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                canonical_envelope BLOB NOT NULL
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
    canonical = envelope.canonical_bytes()
    fingerprint = hashlib.sha256(canonical).hexdigest()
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
                """INSERT INTO claim_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    envelope.event_id, envelope.attempt_id, envelope.operation_id,
                    envelope.operation_version, envelope.workspace_id,
                    envelope.payload_sha256, envelope.authorization_revision,
                    envelope.claim_token_digest, fingerprint, canonical,
                ),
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
    event = ClaimEnvelope(
        "evt-1", "attempt-1", "op-1", 1, "ws-1", "a" * 64, "auth-r1", "b" * 64
    )

    def deliver(_: int) -> str:
        barrier.wait()
        return claim(path, event)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(deliver, range(workers)))
    return {
        "workers": workers,
        "accepted": results.count("accepted"),
        "idempotent": results.count("idempotent"),
        "unexpected": sum(item not in {"accepted", "idempotent"} for item in results),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    print(json.dumps(run_probe(args.database, args.workers), indent=2, sort_keys=True))
