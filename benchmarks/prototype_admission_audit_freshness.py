"""Research-only fail-closed gate for periodic admission-ledger audits.

This model does not schedule audits or inspect SQLite. It specifies the
freshness contract a production admission path would need to enforce.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_SQLITE_INTEGER = (1 << 63) - 1


class AuditUnavailable(ValueError):
    """Raised when no sufficiently recent successful integrity audit exists."""


@dataclass(frozen=True)
class AuditFreshnessPolicy:
    max_age_seconds: int

    def __post_init__(self) -> None:
        if (
            type(self.max_age_seconds) is not int
            or not 1 <= self.max_age_seconds <= MAX_SQLITE_INTEGER
        ):
            raise ValueError("invalid_audit_max_age")


class AdmissionAuditFreshnessGate:
    """Small state model: admission is allowed only after a recent clean audit.

    Call record_success() only after a complete, read-only ledger audit has
    succeeded. Failed/partial audits must never refresh the timestamp.
    """

    def __init__(self, policy: AuditFreshnessPolicy) -> None:
        if not isinstance(policy, AuditFreshnessPolicy):
            raise TypeError("invalid_audit_policy")
        self._policy = policy
        self._last_successful_audit: int | None = None
        self._last_observed_now: int | None = None

    @staticmethod
    def _validate_now(now: int) -> None:
        if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
            raise ValueError("invalid_now")

    def _advance_observed_clock(self, now: int) -> None:
        if self._last_observed_now is not None and now < self._last_observed_now:
            raise AuditUnavailable("audit_clock_regression")
        self._last_observed_now = now

    def record_success(self, *, now: int) -> None:
        """Refresh freshness after a complete successful audit."""
        self._validate_now(now)
        self._advance_observed_clock(now)
        self._last_successful_audit = now

    def require_fresh(self, *, now: int) -> None:
        """Fail closed unless the most recent successful audit is still fresh."""
        self._validate_now(now)
        self._advance_observed_clock(now)
        audited_at = self._last_successful_audit
        if audited_at is None:
            raise AuditUnavailable("audit_never_succeeded")
        age = now - audited_at
        if age < 0:
            raise AuditUnavailable("audit_clock_regression")
        if age > self._policy.max_age_seconds:
            raise AuditUnavailable("audit_stale")

    @property
    def last_successful_audit(self) -> int | None:
        return self._last_successful_audit

    @property
    def last_observed_now(self) -> int | None:
        return self._last_observed_now
