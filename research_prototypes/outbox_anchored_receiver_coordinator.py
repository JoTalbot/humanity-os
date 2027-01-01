"""Research-only coordinator for the local journal/anchor/fake-receiver protocol.

This composes existing prototypes to test cross-store crash windows. The
in-memory anchor is not durable or independent, and the receiver is local
SQLite; this is not a production dispatcher.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from research_prototypes.outbox_durable_attempt_journal import (
    AttemptConflict,
    SQLiteAttemptJournal,
)
from research_prototypes.outbox_external_anchor import (
    AnchorConflict,
    InMemoryMonotonicAnchor,
)
from research_prototypes.outbox_fake_receiver import (
    ReceiverResult,
    SQLiteFakeReceiver,
    _canonical_request,
)


class ProtocolConflict(RuntimeError):
    """Local journal and anchor cannot be reconciled without guessing."""


@dataclass(frozen=True)
class DispatchResult:
    attempt_index: int
    chain_head: str
    receiver: ReceiverResult


class AnchoredReceiverCoordinator:
    """Enforce local-prepare -> anchor-CAS -> local-confirm -> receiver ordering.

    One operation/attempt is intentionally supported. A later retry policy
    must reconcile provider evidence before allocating another attempt.
    """

    def __init__(
        self,
        *,
        journal: SQLiteAttemptJournal,
        anchor: InMemoryMonotonicAnchor,
        receiver: SQLiteFakeReceiver,
        failpoint: Callable[[str], None] | None = None,
    ) -> None:
        self.journal = journal
        self.anchor = anchor
        self.receiver = receiver
        self.failpoint = failpoint
        with self.journal._lock:
            self.journal._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox_anchor_confirmations (
                    operation_id TEXT NOT NULL,
                    attempt_index INTEGER NOT NULL,
                    generation INTEGER NOT NULL,
                    chain_head TEXT NOT NULL,
                    PRIMARY KEY (operation_id, attempt_index)
                )
                """
            )

    def _hit(self, name: str) -> None:
        if self.failpoint is not None:
            self.failpoint(name)

    @staticmethod
    def _fingerprint(value: str) -> str:
        return hashlib.sha256(value.encode("ascii")).hexdigest()

    def create_operation(
        self, *, operation_id: str, idempotency_key: str, scope_fingerprint: str
    ) -> None:
        """Create or safely resume the two-store empty operation identity."""
        history = self.journal.load_history(operation_id)
        if history.reason == "operation_not_found":
            try:
                self.journal.create_operation(
                    operation_id, idempotency_key, scope_fingerprint
                )
            except sqlite3.IntegrityError:
                # A competing coordinator may have committed the same
                # operation identity after our initial not-found snapshot.
                # Reload and accept it only if the full identity/state checks
                # below pass; otherwise preserve the original failure.
                history = self.journal.load_history(operation_id)
                if history.reason == "operation_not_found":
                    raise
            else:
                self._hit("after_journal_operation_create")
                history = self.journal.load_history(operation_id)

        if (
            not history.valid
            or history.idempotency_key != idempotency_key
            or history.scope_fingerprint != scope_fingerprint
            or history.attempt_count != 0
            or history.records
            or history.chain_head != ""
        ):
            raise ProtocolConflict("local_operation_identity_or_state_mismatch")

        expected_key_fingerprint = self._fingerprint(idempotency_key)
        try:
            anchor_state = self.anchor.create(
                operation_id=operation_id,
                idempotency_key_fingerprint=expected_key_fingerprint,
                scope_fingerprint=scope_fingerprint,
            )
        except AnchorConflict:
            # The first create may have committed remotely before its response
            # was lost. Accept only an exact identity match in the empty state.
            try:
                anchor_state = self.anchor.read(operation_id)
            except AnchorConflict as exc:
                raise ProtocolConflict("anchor_create_outcome_unverifiable") from exc

        if (
            anchor_state.idempotency_key_fingerprint != expected_key_fingerprint
            or anchor_state.scope_fingerprint != scope_fingerprint
            or anchor_state.generation != 0
            or anchor_state.attempt_count != 0
            or anchor_state.chain_head != ""
        ):
            raise ProtocolConflict("anchor_operation_identity_or_state_mismatch")

    def _bind_request(self, operation_id: str, request_digest: str) -> None:
        """Bind this operation to one authenticated canonical request."""
        try:
            self.journal.bind_request_digest(operation_id, request_digest)
        except ValueError as exc:
            if str(exc) == "request_payload_mismatch":
                raise ProtocolConflict("request_payload_mismatch") from exc
            raise ProtocolConflict("request_binding_authentication_failed") from exc

    def _confirm(self, operation_id: str, index: int, generation: int, head: str) -> None:
        with self.journal._lock:
            connection = self.journal._connection
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    INSERT INTO outbox_anchor_confirmations
                        (operation_id, attempt_index, generation, chain_head)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(operation_id, attempt_index) DO NOTHING
                    """,
                    (operation_id, index, generation, head),
                )
                row = connection.execute(
                    """
                    SELECT generation, chain_head FROM outbox_anchor_confirmations
                    WHERE operation_id = ? AND attempt_index = ?
                    """,
                    (operation_id, index),
                ).fetchone()
                if row != (generation, head):
                    raise ProtocolConflict("local_anchor_confirmation_mismatch")
                connection.commit()
            except (sqlite3.Error, ProtocolConflict):
                if connection.in_transaction:
                    connection.rollback()
                raise


    def dispatch_once(
        self,
        *,
        operation_id: str,
        request: dict[str, object],
        capability_revision: str,
        transmitted_at_lower_epoch_seconds: int,
        transmitted_at_upper_epoch_seconds: int,
        max_inflight_commit_delay_seconds: int,
        max_replication_lag_seconds: int,
        clock_uncertainty_seconds: int,
        safety_margin_seconds: int,
    ) -> DispatchResult:
        """Recover or prepare one attempt; never call receiver before both stores agree."""
        history = self.journal.load_history(operation_id)
        if not history.valid:
            raise ProtocolConflict(f"local_history_invalid:{history.reason}")
        # Bind before local attempt preparation or anchor advancement. If the
        # process dies after this commit, a changed retry is rejected even if
        # no receiver-side idempotency row exists yet.
        # Freeze the caller-owned nested JSON structure once. Binding a digest
        # and later passing the mutable original to the receiver would allow a
        # concurrent mutation to make the applied payload differ from the
        # request identity recorded in the journal.
        canonical_request = json.loads(_canonical_request(request))
        request_digest = hashlib.sha256(
            _canonical_request(canonical_request).encode("ascii")
        ).hexdigest()
        self._bind_request(operation_id, request_digest)
        self._hit("after_request_binding")
        if history.records and history.records[0].request_digest != request_digest:
            raise ProtocolConflict("request_payload_mismatch")
        anchor_state = self.anchor.read(operation_id)
        if (
            anchor_state.idempotency_key_fingerprint
            != self._fingerprint(history.idempotency_key)
            or anchor_state.scope_fingerprint != history.scope_fingerprint
        ):
            raise ProtocolConflict("anchor_identity_mismatch")
        if len(history.records) > 1:
            raise ProtocolConflict("multiple_attempts_require_provider_reconciliation")

        if not history.records:
            if (
                anchor_state.generation != 0
                or anchor_state.attempt_count != 0
                or anchor_state.chain_head != ""
            ):
                raise ProtocolConflict("anchor_ahead_of_empty_local_history")
            try:
                record = self.journal.append_attempt(
                    operation_id=operation_id,
                    capability_revision=capability_revision,
                    transmitted_at_lower_epoch_seconds=transmitted_at_lower_epoch_seconds,
                    transmitted_at_upper_epoch_seconds=transmitted_at_upper_epoch_seconds,
                    max_inflight_commit_delay_seconds=max_inflight_commit_delay_seconds,
                    max_replication_lag_seconds=max_replication_lag_seconds,
                    clock_uncertainty_seconds=clock_uncertainty_seconds,
                    safety_margin_seconds=safety_margin_seconds,
                    request_digest=request_digest,
                    expected_attempt_count=0,
                )
            except AttemptConflict:
                # Another coordinator won the empty->one transition. Reuse
                # its immutable record; never append attempt 1 for this
                # single-attempt protocol.
                history = self.journal.load_history(operation_id)
                if not history.valid or len(history.records) != 1:
                    raise ProtocolConflict("concurrent_attempt_prepare_conflict")
                record = history.records[0]
            else:
                self._hit("after_local_prepare")
                history = self.journal.load_history(operation_id)
                if not history.valid or len(history.records) != 1:
                    raise ProtocolConflict("prepared_history_not_verifiable")
        else:
            record = history.records[0]

        expected_head = record.previous_digest
        expected_count = record.attempt_index
        expected_generation = record.attempt_index
        if anchor_state.attempt_count == expected_count and anchor_state.chain_head == expected_head:
            request_id = f"{operation_id}:{record.attempt_index}"
            try:
                advanced = self.anchor.advance(
                    operation_id=operation_id,
                    expected_generation=expected_generation,
                    expected_count=expected_count,
                    expected_head=expected_head,
                    new_count=expected_count + 1,
                    new_head=history.chain_head,
                    request_id=request_id,
                )
            except AnchorConflict as exc:
                raise ProtocolConflict("anchor_compare_and_advance_failed") from exc
            anchor_state = advanced.state
            self._hit("after_anchor_advance")
        elif not (
            anchor_state.attempt_count == expected_count + 1
            and anchor_state.generation == expected_generation + 1
            and anchor_state.chain_head == history.chain_head
        ):
            raise ProtocolConflict("local_anchor_tuple_mismatch")

        if (
            anchor_state.attempt_count != history.attempt_count
            or anchor_state.chain_head != history.chain_head
            or anchor_state.generation != history.attempt_count
        ):
            raise ProtocolConflict("anchor_confirmation_tuple_mismatch")

        self._confirm(
            operation_id, record.attempt_index, anchor_state.generation, history.chain_head
        )
        self._hit("after_local_confirmation")
        self._hit("before_receiver")
        received = self.receiver.apply(
            scope=history.scope_fingerprint,
            idempotency_key=history.idempotency_key,
            request=canonical_request,
        )
        self._hit("after_receiver_commit")
        return DispatchResult(record.attempt_index, history.chain_head, received)
