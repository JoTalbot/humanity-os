"""SQLite-backed fake Outbox witness for process-restart research.

Research fixture only. A whole-file rollback can restore a self-consistent old
state; this is not an independent anti-rollback authority.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self


class WitnessConflict(RuntimeError):
    """The expected witness tuple is stale or incompatible."""


class WitnessRequestEquivocation(WitnessConflict):
    """A stable request ID was reused with different request bytes."""


class WitnessIntegrityError(WitnessConflict):
    """The retained request-result ledger is incomplete or inconsistent."""


@dataclass(frozen=True)
class WitnessTuple:
    incarnation_id: str
    epoch: int
    generation: int
    attempt_count: int
    chain_head: str


@dataclass(frozen=True)
class WitnessAdvance:
    request_id: str
    request_digest: str
    previous: WitnessTuple
    current: WitnessTuple
    replayed: bool


def _canonical(value: Any) -> bytes:
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("witness_payload_not_canonical_json") from exc
    return encoded.encode("ascii")


def _tuple_from_row(row: tuple[Any, ...]) -> WitnessTuple:
    return WitnessTuple(row[0], row[1], row[2], row[3], row[4])


def _request_digest(
    operation_id: str, request_id: str, expected: WitnessTuple,
    next_value: WitnessTuple, payload_digest: str,
) -> str:
    return hashlib.sha256(_canonical({
        "operation_id": operation_id,
        "request_id": request_id,
        "expected": json.loads(SQLiteFakeWitness._tuple_json(expected)),
        "next": json.loads(SQLiteFakeWitness._tuple_json(next_value)),
        "payload_digest": payload_digest,
    })).hexdigest()


class SQLiteFakeWitness:
    """Atomic CAS and durable request-result ledger in one SQLite database.

    The fixture models local transaction and restart behavior only. The
    journal and witness may share a filesystem, administrator, backup vault,
    restore workflow, and encryption-key domain.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._connection = sqlite3.connect(
            self.path, timeout=10, isolation_level=None, check_same_thread=False
        )
        self._connection.execute("PRAGMA busy_timeout = 10000")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA synchronous = FULL")
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS witness_state (
                operation_id TEXT PRIMARY KEY,
                incarnation_id TEXT NOT NULL,
                epoch INTEGER NOT NULL CHECK(epoch >= 0),
                generation INTEGER NOT NULL CHECK(generation >= 0),
                attempt_count INTEGER NOT NULL CHECK(attempt_count >= 0),
                chain_head TEXT NOT NULL,
                request_count INTEGER NOT NULL CHECK(request_count >= 0),
                last_request_id TEXT,
                last_request_digest TEXT
            );
            CREATE TABLE IF NOT EXISTS witness_requests (
                operation_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                sequence_no INTEGER NOT NULL CHECK(sequence_no >= 1),
                request_digest TEXT NOT NULL,
                payload_digest TEXT NOT NULL,
                previous_json TEXT NOT NULL,
                current_json TEXT NOT NULL,
                PRIMARY KEY(operation_id, request_id),
                UNIQUE(operation_id, sequence_no),
                FOREIGN KEY(operation_id) REFERENCES witness_state(operation_id)
            );
            CREATE TRIGGER IF NOT EXISTS witness_requests_no_update
            BEFORE UPDATE ON witness_requests
            BEGIN
                SELECT RAISE(ABORT, 'witness_request_rows_immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS witness_requests_no_delete
            BEFORE DELETE ON witness_requests
            BEGIN
                SELECT RAISE(ABORT, 'witness_request_rows_immutable');
            END;
            """
        )
        self._verify_schema()
        self._verify_all_ledgers()

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @staticmethod
    def _tuple_json(value: WitnessTuple) -> str:
        return _canonical({
            "incarnation_id": value.incarnation_id,
            "epoch": value.epoch,
            "generation": value.generation,
            "attempt_count": value.attempt_count,
            "chain_head": value.chain_head,
        }).decode("ascii")

    @staticmethod
    def _validate_tuple(value: WitnessTuple) -> None:
        if not isinstance(value, WitnessTuple):
            raise TypeError("witness_tuple_invalid")
        if (
            not isinstance(value.incarnation_id, str) or not value.incarnation_id
            or not isinstance(value.chain_head, str)
            or any(
                type(number) is not int or number < 0
                for number in (value.epoch, value.generation, value.attempt_count)
            )
            or (
                value.generation == 0
                and (value.attempt_count != 0 or value.chain_head != "")
            )
            or (
                value.generation > 0
                and (value.attempt_count == 0 or not value.chain_head)
            )
        ):
            raise ValueError("witness_tuple_invalid")

    @staticmethod
    def _tuple_from_json(value: str) -> WitnessTuple:
        parsed = WitnessTuple(**json.loads(value))
        SQLiteFakeWitness._validate_tuple(parsed)
        return parsed

    def _verify_schema(self) -> None:
        """Reject on-disk layouts that cannot satisfy current integrity checks."""
        required_columns = {
            "witness_state": {
                "operation_id", "incarnation_id", "epoch", "generation",
                "attempt_count", "chain_head", "request_count",
                "last_request_id", "last_request_digest",
            },
            "witness_requests": {
                "operation_id", "request_id", "sequence_no", "request_digest",
                "payload_digest", "previous_json", "current_json",
            },
        }
        for table_name, required in required_columns.items():
            columns = {
                row[1] for row in self._connection.execute(
                    f"PRAGMA table_info({table_name})"
                ).fetchall()
            }
            if not required.issubset(columns):
                raise WitnessIntegrityError("witness_schema_incompatible")

        if ("operation_id",) not in self._unique_keys("witness_state"):
            raise WitnessIntegrityError("witness_schema_incompatible")
        request_keys = self._unique_keys("witness_requests")
        if not {
            ("operation_id", "request_id"),
            ("operation_id", "sequence_no"),
        }.issubset(request_keys):
            raise WitnessIntegrityError("witness_schema_incompatible")

    def _unique_keys(self, table_name: str) -> set[tuple[str, ...]]:
        """Return declared, non-partial unique keys in their column order."""
        table_info = self._connection.execute(
            f"PRAGMA table_info({table_name})"
        ).fetchall()
        primary_key = tuple(
            row[1] for row in sorted(table_info, key=lambda row: row[5])
            if row[5]
        )
        keys = {primary_key} if primary_key else set()
        indexes = self._connection.execute(
            f"PRAGMA index_list({table_name})"
        ).fetchall()
        for index in indexes:
            if not index[2] or index[4]:
                continue
            quoted_name = '"' + index[1].replace('"', '""') + '"'
            index_info = self._connection.execute(
                f"PRAGMA index_info({quoted_name})"
            ).fetchall()
            key = tuple(row[2] for row in sorted(index_info, key=lambda row: row[0]))
            if key and all(isinstance(column, str) for column in key):
                keys.add(key)
        return keys

    def _verify_all_ledgers(self) -> None:
        orphan = self._connection.execute(
            """
            SELECT 1 FROM witness_requests AS request
            LEFT JOIN witness_state AS state
              ON state.operation_id = request.operation_id
            WHERE state.operation_id IS NULL
            LIMIT 1
            """
        ).fetchone()
        if orphan is not None:
            raise WitnessIntegrityError("witness_orphan_request_rows")

        states = self._connection.execute(
            """
            SELECT operation_id, incarnation_id, epoch, generation,
                   attempt_count, chain_head, request_count,
                   last_request_id, last_request_digest
            FROM witness_state
            """
        ).fetchall()
        for (
            operation_id, incarnation_id, epoch, generation,
            attempt_count, chain_head, expected_count, last_id, last_digest,
        ) in states:
            if not isinstance(operation_id, str) or not operation_id:
                raise WitnessIntegrityError("witness_state_identity_invalid")
            initial = WitnessTuple(incarnation_id, epoch, 0, 0, "")
            try:
                self._validate_tuple(initial)
            except ValueError as exc:
                raise WitnessIntegrityError(
                    "witness_state_tuple_invalid"
                ) from exc

            rows = self._connection.execute(
                """
                SELECT request_id, sequence_no, request_digest, payload_digest,
                       previous_json, current_json
                FROM witness_requests WHERE operation_id = ? ORDER BY sequence_no
                """,
                (operation_id,),
            ).fetchall()
            if len(rows) != expected_count:
                raise WitnessIntegrityError("witness_request_count_mismatch")

            previous = initial
            for (
                request_id, sequence_no, request_digest, payload_digest,
                previous_json, current_json,
            ) in rows:
                if sequence_no != previous.generation + 1:
                    raise WitnessIntegrityError("witness_request_sequence_discontinuity")
                try:
                    recorded_previous = self._tuple_from_json(previous_json)
                    recorded_current = self._tuple_from_json(current_json)
                except (TypeError, ValueError, KeyError) as exc:
                    raise WitnessIntegrityError(
                        "witness_request_tuple_malformed"
                    ) from exc
                if recorded_previous != previous:
                    raise WitnessIntegrityError("witness_request_chain_discontinuity")
                if (
                    not isinstance(request_id, str) or not request_id
                    or not isinstance(request_digest, str) or not request_digest
                    or not isinstance(payload_digest, str) or not payload_digest
                ):
                    raise WitnessIntegrityError("witness_request_identity_invalid")
                if (
                    recorded_current.incarnation_id != incarnation_id
                    or recorded_current.epoch != epoch
                    or recorded_current.generation != previous.generation + 1
                    or recorded_current.attempt_count != previous.attempt_count + 1
                    or not recorded_current.chain_head
                ):
                    raise WitnessIntegrityError("witness_request_successor_invalid")
                if request_digest != _request_digest(
                    operation_id, request_id, recorded_previous, recorded_current,
                    payload_digest,
                ):
                    raise WitnessIntegrityError("witness_request_digest_mismatch")
                previous = recorded_current

            if not rows:
                if (
                    generation != 0 or attempt_count != 0 or chain_head != ""
                    or last_id is not None or last_digest is not None
                ):
                    raise WitnessIntegrityError("witness_empty_ledger_state_mismatch")
                continue

            final_id, final_digest = rows[-1][0], rows[-1][2]
            current = WitnessTuple(
                incarnation_id, epoch, generation, attempt_count, chain_head
            )
            if (
                previous != current
                or last_id != final_id
                or last_digest != final_digest
            ):
                raise WitnessIntegrityError("witness_last_result_not_current")

    def create_operation(
        self, *, operation_id: str, incarnation_id: str, epoch: int = 0
    ) -> WitnessTuple:
        if (
            not isinstance(operation_id, str) or not operation_id
            or not isinstance(incarnation_id, str) or not incarnation_id
            or not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 0
        ):
            raise ValueError("invalid_witness_operation_identity")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO witness_state
                    (operation_id, incarnation_id, epoch, generation,
                     attempt_count, chain_head, request_count)
                VALUES (?, ?, ?, 0, 0, '', 0)
                """,
                (operation_id, incarnation_id, epoch),
            )
            self._connection.commit()
        except sqlite3.IntegrityError as exc:
            self._connection.rollback()
            raise WitnessConflict("witness_operation_already_exists") from exc
        except sqlite3.Error:
            self._connection.rollback()
            raise
        return self.read(operation_id)

    def _read_state(self, operation_id: str) -> WitnessTuple:
        """Read and validate the current tuple without rescanning the ledger."""
        row = self._connection.execute(
            """
            SELECT incarnation_id, epoch, generation, attempt_count, chain_head
            FROM witness_state WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        if row is None:
            raise WitnessConflict("witness_operation_not_found")
        try:
            value = _tuple_from_row(row)
            self._validate_tuple(value)
        except (TypeError, ValueError) as exc:
            raise WitnessIntegrityError(
                "witness_state_tuple_invalid"
            ) from exc
        return value

    def read(self, operation_id: str) -> WitnessTuple:
        """Return a state tuple from the same snapshot as its verified ledger."""
        # A concurrent writer may append a valid successor after verification.
        # Keep verification and the state read in one SQLite snapshot so this
        # method cannot return a tuple newer than the evidence it just checked.
        self._connection.execute("BEGIN")
        try:
            self._verify_all_ledgers()
            current = self._read_state(operation_id)
            self._connection.commit()
            return current
        finally:
            if self._connection.in_transaction:
                self._connection.rollback()

    def advance(
        self, *, operation_id: str, expected: WitnessTuple,
        next_value: WitnessTuple, request_id: str, payload_digest: str,
    ) -> WitnessAdvance:
        if any(
            not isinstance(value, str) or not value
            for value in (operation_id, request_id, payload_digest)
        ):
            raise ValueError("witness_request_identity_required")
        self._validate_tuple(expected)
        self._validate_tuple(next_value)
        if (
            next_value.incarnation_id != expected.incarnation_id
            or next_value.epoch != expected.epoch
            or next_value.generation != expected.generation + 1
            or next_value.attempt_count != expected.attempt_count + 1
            or not next_value.chain_head
        ):
            raise WitnessConflict("witness_successor_tuple_invalid")
        request_digest = _request_digest(
            operation_id, request_id, expected, next_value, payload_digest
        )
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            # Revalidate every retained operation chain while holding the write
            # lock; an already-open witness must not replay through later tampering.
            self._verify_all_ledgers()
            existing = self._connection.execute(
                """
                SELECT request_digest, previous_json, current_json
                FROM witness_requests WHERE operation_id = ? AND request_id = ?
                """,
                (operation_id, request_id),
            ).fetchone()
            if existing is not None:
                if existing[0] != request_digest:
                    raise WitnessRequestEquivocation("witness_request_payload_mismatch")
                try:
                    recorded_previous = self._tuple_from_json(existing[1])
                    recorded_current = self._tuple_from_json(existing[2])
                except (TypeError, ValueError, KeyError) as exc:
                    raise WitnessIntegrityError(
                        "witness_replayed_result_malformed"
                    ) from exc
                if recorded_previous != expected or recorded_current != next_value:
                    raise WitnessIntegrityError("witness_replayed_result_mismatch")
                result = WitnessAdvance(
                    request_id, request_digest, expected, next_value, True,
                )
                self._connection.commit()
                return result

            current = self._read_state(operation_id)
            if current != expected:
                raise WitnessConflict("witness_expected_tuple_mismatch")
            previous_json = self._tuple_json(expected)
            current_json = self._tuple_json(next_value)
            self._connection.execute(
                """
                UPDATE witness_state
                SET incarnation_id = ?, epoch = ?, generation = ?,
                    attempt_count = ?, chain_head = ?, request_count = request_count + 1,
                    last_request_id = ?, last_request_digest = ?
                WHERE operation_id = ?
                """,
                (
                    next_value.incarnation_id, next_value.epoch,
                    next_value.generation, next_value.attempt_count,
                    next_value.chain_head, request_id, request_digest, operation_id,
                ),
            )
            self._connection.execute(
                """
                INSERT INTO witness_requests
                    (operation_id, request_id, sequence_no, request_digest,
                     payload_digest, previous_json, current_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (operation_id, request_id, next_value.generation, request_digest,
                 payload_digest, previous_json, current_json),
            )
            self._connection.commit()
            return WitnessAdvance(
                request_id, request_digest, expected, next_value, False
            )
        except Exception:
            # Never leave a failed CAS/replay attempt holding the connection's
            # write transaction, including unexpected integrity/decoding errors.
            if self._connection.in_transaction:
                self._connection.rollback()
            raise
