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
        self._global_usage = {
            "snapshots": 0,
            "rows": 0,
            "id_bytes": 0,
        }
        self._principal_usage: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    def _apply_usage(self, reservation: Reservation, direction: int) -> None:
        """Apply one reservation delta to global and principal counters."""
        delta = {
            "snapshots": direction,
            "rows": direction * reservation.rows,
            "id_bytes": direction * reservation.id_bytes,
        }
        for name, amount in delta.items():
            self._global_usage[name] += amount
        principal = self._principal_usage.setdefault(
            reservation.principal_id,
            {"snapshots": 0, "rows": 0, "id_bytes": 0},
        )
        for name, amount in delta.items():
            principal[name] += amount
        if principal["snapshots"] == 0:
            del self._principal_usage[reservation.principal_id]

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
            reservation = self._reservations.pop(token)
            self._apply_usage(reservation, -1)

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
            principal = self._principal_usage.get(
                principal_id, {"snapshots": 0, "rows": 0, "id_bytes": 0}
            )
            proposed = {
                "global_snapshots": self._global_usage["snapshots"] + 1,
                "principal_snapshots": principal["snapshots"] + 1,
                "global_rows": self._global_usage["rows"] + rows,
                "principal_rows": principal["rows"] + rows,
                "global_id_bytes": self._global_usage["id_bytes"] + id_bytes,
                "principal_id_bytes": principal["id_bytes"] + id_bytes,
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
            self._apply_usage(reservation, 1)
            return reservation

    def release(self, token: str) -> bool:
        """Release one reservation; repeated or unknown releases are harmless."""
        if type(token) is not str:
            raise ValueError("invalid_token")
        with self._lock:
            reservation = self._reservations.pop(token, None)
            if reservation is None:
                return False
            self._apply_usage(reservation, -1)
            return True

    def usage(self, *, now: int) -> dict[str, int]:
        """Return aggregate usage after expiring stale reservations."""
        if type(now) is not int or now < 0:
            raise ValueError("invalid_now")
        with self._lock:
            self._expire(now)
            return dict(self._global_usage)
