"""Research-only aggregate admission quotas for bounded snapshots.

This process-local model demonstrates atomic reservation accounting. It is not
a durable or multi-process quota store and is not used by production routes.
"""
from __future__ import annotations

import secrets
import threading

from dataclasses import dataclass


MAX_RESERVATION_TTL_SECONDS = 900


@dataclass(frozen=True)
class QuotaLimits:
    global_snapshots: int
    principal_snapshots: int
    global_rows: int
    principal_rows: int
    global_id_bytes: int
    principal_id_bytes: int

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if type(value) is not int or value < 1:
                raise ValueError(f"invalid_{name}")


@dataclass(frozen=True)
class Reservation:
    token: str
    principal_id: str
    rows: int
    id_bytes: int
    expires_at: int


class QuotaExceeded(ValueError):
    """Raised when a reservation would exceed an aggregate quota."""


class SnapshotAdmission:
    """Thread-safe, process-local reservation ledger for active snapshots.

    Reservations count against quotas immediately and remain counted until
    released or expired. Call reserve before manifest persistence; release on
    persistence failure or snapshot deletion. The caller must coordinate that
    lifecycle with durable storage in a production implementation.
    """

    def __init__(self, limits: QuotaLimits) -> None:
        if not isinstance(limits, QuotaLimits):
            raise TypeError("invalid_limits")
        self._limits = limits
        self._reservations: dict[str, Reservation] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _validate_request(
        principal_id: str, rows: int, id_bytes: int, now: int, expires_at: int
    ) -> None:
        if type(principal_id) is not str or not principal_id or len(principal_id) > 256:
            raise ValueError("invalid_principal_id")
        for name, value in (
            ("rows", rows),
            ("id_bytes", id_bytes),
            ("now", now),
            ("expires_at", expires_at),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"invalid_{name}")
        if expires_at <= now or expires_at - now > MAX_RESERVATION_TTL_SECONDS:
            raise ValueError("invalid_expiry")

    def _expire(self, now: int) -> None:
        expired = [
            token
            for token, reservation in self._reservations.items()
            if reservation.expires_at <= now
        ]
        for token in expired:
            del self._reservations[token]

    def reserve(
        self,
        principal_id: str,
        *,
        rows: int,
        id_bytes: int,
        now: int,
        expires_at: int,
    ) -> Reservation:
        self._validate_request(principal_id, rows, id_bytes, now, expires_at)
        with self._lock:
            self._expire(now)
            active = tuple(self._reservations.values())
            principal = tuple(
                item for item in active if item.principal_id == principal_id
            )
            proposed = {
                "global_snapshots": len(active) + 1,
                "principal_snapshots": len(principal) + 1,
                "global_rows": sum(item.rows for item in active) + rows,
                "principal_rows": sum(item.rows for item in principal) + rows,
                "global_id_bytes": sum(item.id_bytes for item in active) + id_bytes,
                "principal_id_bytes": (
                    sum(item.id_bytes for item in principal) + id_bytes
                ),
            }
            for name, value in proposed.items():
                if value > getattr(self._limits, name):
                    raise QuotaExceeded(name)
            reservation = Reservation(
                token=secrets.token_urlsafe(18),
                principal_id=principal_id,
                rows=rows,
                id_bytes=id_bytes,
                expires_at=expires_at,
            )
            self._reservations[reservation.token] = reservation
            return reservation

    def release(self, token: str) -> bool:
        """Release one reservation; repeated or unknown releases are harmless."""
        if type(token) is not str:
            raise ValueError("invalid_token")
        with self._lock:
            return self._reservations.pop(token, None) is not None

    def usage(self, *, now: int) -> dict[str, int]:
        """Return aggregate usage after expiring stale reservations."""
        if type(now) is not int or now < 0:
            raise ValueError("invalid_now")
        with self._lock:
            self._expire(now)
            active = tuple(self._reservations.values())
            return {
                "snapshots": len(active),
                "rows": sum(item.rows for item in active),
                "id_bytes": sum(item.id_bytes for item in active),
            }
