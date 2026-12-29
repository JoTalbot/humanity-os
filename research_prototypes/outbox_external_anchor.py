"""In-memory model of a monotonic external Outbox anchor.

Research-only protocol simulator. It is deliberately not durable and must not
be used as a production trust authority.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass


class AnchorConflict(RuntimeError):
    """The anchor rejected stale, conflicting, or non-monotonic state."""


class RequestIdConflict(AnchorConflict):
    """A request ID was reused with a different payload."""


@dataclass(frozen=True)
class AnchorState:
    operation_id: str
    idempotency_key_fingerprint: str
    scope_fingerprint: str
    generation: int
    attempt_count: int
    chain_head: str


@dataclass(frozen=True)
class AdvanceResult:
    state: AnchorState
    replayed_request: bool


class InMemoryMonotonicAnchor:
    """Model atomic CAS advancement and idempotent request replay.

    The in-memory map represents an abstract authority. It proves protocol
    state-machine behavior only; it says nothing about durable storage,
    access control, independent failure domains, or authority compromise.
    """

    def __init__(self) -> None:
        self._states: dict[str, AnchorState] = {}
        self._requests: dict[str, tuple[str, AnchorState]] = {}
        # CAS includes request deduplication, tuple comparison, state update,
        # and request-result persistence as one indivisible transition.
        self._lock = threading.RLock()

    @staticmethod
    def _nonempty(name: str, value: str) -> None:
        if not isinstance(value, str) or not value or not value.isascii():
            raise ValueError(f"{name} must be a non-empty ASCII string")

    @staticmethod
    def _head(value: str) -> None:
        if (not isinstance(value, str) or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)):
            raise ValueError("new_chain_head must be lowercase SHA-256 hex")

    def create(
        self, *, operation_id: str, idempotency_key_fingerprint: str,
        scope_fingerprint: str,
    ) -> AnchorState:
        for name, value in (
            ("operation_id", operation_id),
            ("idempotency_key_fingerprint", idempotency_key_fingerprint),
            ("scope_fingerprint", scope_fingerprint),
        ):
            self._nonempty(name, value)
        with self._lock:
            if operation_id in self._states:
                raise AnchorConflict("operation_already_exists")
            state = AnchorState(
                operation_id, idempotency_key_fingerprint, scope_fingerprint,
                0, 0, "",
            )
            self._states[operation_id] = state
            return state

    def read(self, operation_id: str) -> AnchorState:
        with self._lock:
            try:
                return self._states[operation_id]
            except KeyError as exc:
                raise AnchorConflict("operation_not_found") from exc

    def advance(
        self, *, operation_id: str, expected_generation: int,
        expected_count: int, expected_head: str, new_count: int,
        new_head: str, request_id: str,
    ) -> AdvanceResult:
        self._nonempty("operation_id", operation_id)
        self._nonempty("request_id", request_id)
        self._head(new_head)
        for name, value in (
            ("expected_generation", expected_generation),
            ("expected_count", expected_count),
            ("new_count", new_count),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if expected_head != "" and (
            not isinstance(expected_head, str) or len(expected_head) != 64
            or any(char not in "0123456789abcdef" for char in expected_head)
        ):
            raise ValueError("expected_head must be empty or lowercase SHA-256 hex")
        payload = {
            "operation_id": operation_id,
            "expected_generation": expected_generation,
            "expected_count": expected_count,
            "expected_head": expected_head,
            "new_count": new_count,
            "new_head": new_head,
        }
        fingerprint = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()

        # The request lookup must be inside the same critical section as CAS:
        # otherwise distinct request IDs can both commit from one stale tuple.
        with self._lock:
            prior_request = self._requests.get(request_id)
            if prior_request is not None:
                prior_fingerprint, prior_state = prior_request
                if prior_fingerprint != fingerprint:
                    raise RequestIdConflict("request_id_payload_mismatch")
                return AdvanceResult(prior_state, True)

            current = self.read(operation_id)
            if new_count != expected_count + 1:
                raise AnchorConflict("attempt_count_must_advance_by_one")
            if (
                current.generation != expected_generation
                or current.attempt_count != expected_count
                or current.chain_head != expected_head
            ):
                raise AnchorConflict("compare_and_advance_conflict")
            advanced = AnchorState(
                current.operation_id,
                current.idempotency_key_fingerprint,
                current.scope_fingerprint,
                current.generation + 1,
                new_count,
                new_head,
            )
            self._states[operation_id] = advanced
            self._requests[request_id] = (fingerprint, advanced)
            return AdvanceResult(advanced, False)
