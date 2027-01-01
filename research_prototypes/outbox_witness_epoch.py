"""Synthetic authority-incarnation promotion model for Outbox research.

This in-memory model exercises only the promotion state machine. It is not a
durable witness, authorization service, or production security control.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass


class PromotionConflict(RuntimeError):
    """A stale, conflicting, or unauthorized promotion was rejected."""


class PromotionRequestConflict(PromotionConflict):
    """A promotion request ID was reused with different contents."""


@dataclass(frozen=True)
class AuthorityIdentity:
    incarnation_id: str
    epoch: int


@dataclass(frozen=True)
class PromotionResult:
    identity: AuthorityIdentity
    replayed_request: bool


class InMemoryWitness:
    """Atomic model of a monotonic authority-incarnation witness.

    The caller supplies an authorization digest to represent a separately
    verified promotion-root signature. This class does not verify signatures
    or prove that the root is independent of any restore/control-plane domain.
    """

    def __init__(self, *, incarnation_id: str, epoch: int = 0) -> None:
        self._validate_text("incarnation_id", incarnation_id)
        self._validate_epoch(epoch)
        self._identity = AuthorityIdentity(incarnation_id, epoch)
        self._requests: dict[str, tuple[str, AuthorityIdentity]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _validate_text(name: str, value: str) -> None:
        if not isinstance(value, str) or not value or not value.isascii():
            raise ValueError(f"{name} must be a non-empty ASCII string")

    @staticmethod
    def _validate_epoch(value: int) -> None:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError("epoch must be a non-negative integer")

    def read(self) -> AuthorityIdentity:
        with self._lock:
            return self._identity

    def require_current(self, *, incarnation_id: str, epoch: int) -> None:
        self._validate_text("incarnation_id", incarnation_id)
        self._validate_epoch(epoch)
        with self._lock:
            if self._identity != AuthorityIdentity(incarnation_id, epoch):
                raise PromotionConflict("authority_incarnation_or_epoch_mismatch")

    def promote(
        self,
        *,
        expected_incarnation_id: str,
        expected_epoch: int,
        new_incarnation_id: str,
        new_epoch: int,
        request_id: str,
        authorization_digest: str,
    ) -> PromotionResult:
        for name, value in (
            ("expected_incarnation_id", expected_incarnation_id),
            ("new_incarnation_id", new_incarnation_id),
            ("request_id", request_id),
            ("authorization_digest", authorization_digest),
        ):
            self._validate_text(name, value)
        self._validate_epoch(expected_epoch)
        self._validate_epoch(new_epoch)
        if new_incarnation_id == expected_incarnation_id:
            raise PromotionConflict("new_incarnation_must_differ")
        if new_epoch <= expected_epoch:
            raise PromotionConflict("promotion_epoch_must_increase")

        payload = {
            "expected_incarnation_id": expected_incarnation_id,
            "expected_epoch": expected_epoch,
            "new_incarnation_id": new_incarnation_id,
            "new_epoch": new_epoch,
            "authorization_digest": authorization_digest,
        }
        fingerprint = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()

        # Request replay and authority CAS are one atomic transition.
        with self._lock:
            previous = self._requests.get(request_id)
            if previous is not None:
                previous_fingerprint, previous_identity = previous
                if previous_fingerprint != fingerprint:
                    raise PromotionRequestConflict("promotion_request_payload_mismatch")
                return PromotionResult(previous_identity, True)

            expected = AuthorityIdentity(expected_incarnation_id, expected_epoch)
            if self._identity != expected:
                raise PromotionConflict("promotion_expected_identity_mismatch")

            promoted = AuthorityIdentity(new_incarnation_id, new_epoch)
            self._identity = promoted
            self._requests[request_id] = (fingerprint, promoted)
            return PromotionResult(promoted, False)
