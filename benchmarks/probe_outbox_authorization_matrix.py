"""Fail-closed research model for Outbox authorization freshness and scope.

This model is deliberately in-memory. It is not a production store or race test.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Operation(str, Enum):
    PENDING = "pending"
    CLAIMED = "claimed"
    UNKNOWN = "unknown"
    DELIVERED = "delivered"
    FAILED = "failed"


@dataclass(frozen=True)
class Scope:
    provider: str
    api_version: str
    endpoint: str
    account: str
    region: str
    side_effect: str


@dataclass(frozen=True)
class Evidence:
    revision: str
    digest: str
    scope: Scope
    valid_from: int
    valid_until: int


@dataclass(frozen=True)
class Approval:
    revision: str
    evidence_digest: str
    scope: Scope
    valid_from: int
    valid_until: int
    revocation_seq: int


@dataclass
class AuthorizationModel:
    evidence: Evidence
    approval: Approval
    revocation_seq: int = 0
    capability_active: bool = True
    operation: Operation = Operation.PENDING
    attempt_id: str | None = None
    claimed_scope: Scope | None = None
    claim_count: int = 0

    def claim(self, attempt_id: str, now: int, runtime_scope: Scope) -> bool:
        """Create a claim only when all immutable authorization bindings match."""
        evidence = self.evidence
        approval = self.approval
        if not self.capability_active or self.operation is not Operation.PENDING:
            return False
        if self.revocation_seq != approval.revocation_seq:
            return False
        if not (evidence.valid_from <= now < evidence.valid_until):
            return False
        if not (approval.valid_from <= now < approval.valid_until):
            return False
        if approval.evidence_digest != evidence.digest:
            return False
        if approval.scope != evidence.scope or runtime_scope != approval.scope:
            return False
        self.operation = Operation.CLAIMED
        self.attempt_id = attempt_id
        self.claimed_scope = runtime_scope
        self.claim_count += 1
        return True

    def revoke(self) -> None:
        """Advance the revocation fence once; repeated revoke is idempotent."""
        if self.capability_active:
            self.revocation_seq += 1
        self.capability_active = False
        if self.operation is Operation.CLAIMED:
            self.operation = Operation.UNKNOWN

    def refresh_evidence(self, evidence: Evidence) -> None:
        """Install a new immutable evidence revision without reauthorizing it."""
        self.evidence = evidence
        self.capability_active = False

    def approve(self, approval: Approval) -> None:
        """Require a new approval bound to the current evidence and fence."""
        self.approval = approval
        self.capability_active = True

    def record_late_outcome(
        self, attempt_id: str, scope: Scope, *, delivered: bool
    ) -> bool:
        """Reconcile only the original in-flight attempt, never authorize retry."""
        if self.operation is not Operation.UNKNOWN:
            return False
        if attempt_id != self.attempt_id or scope != self.claimed_scope:
            return False
        self.operation = Operation.DELIVERED if delivered else Operation.FAILED
        return True


def build_valid_model() -> tuple[AuthorizationModel, Scope]:
    scope = Scope("provider-a", "v1", "/charge", "merchant-1", "eu-west", "charge")
    evidence = Evidence("evidence-1", "sha256:e1", scope, 100, 200)
    approval = Approval("approval-1", evidence.digest, scope, 110, 190, 0)
    return AuthorizationModel(evidence, approval), scope


def run_probe() -> list[str]:
    traces: list[str] = []

    model, scope = build_valid_model()
    assert model.claim("attempt-1", 150, scope)
    traces.append("valid evidence + approval + exact runtime scope: claim accepted")

    for field, value in (
        ("provider", "provider-b"),
        ("api_version", "v2"),
        ("endpoint", "/refund"),
        ("account", "merchant-other"),
        ("region", "us-east"),
        ("side_effect", "refund"),
    ):
        model, scope = build_valid_model()
        values = {
            "provider": scope.provider,
            "api_version": scope.api_version,
            "endpoint": scope.endpoint,
            "account": scope.account,
            "region": scope.region,
            "side_effect": scope.side_effect,
        }
        values[field] = value
        wrong_scope = Scope(**values)
        assert not model.claim("attempt-1", 150, wrong_scope)
        assert model.claim_count == 0
    traces.append("provider/API/endpoint/account/region/side-effect mismatch: all rejected")

    for now in (99, 100, 189, 190, 200):
        model, scope = build_valid_model()
        assert model.claim("attempt-1", now, scope) is (110 <= now < 190)
    traces.append("evidence and approval validity boundaries: half-open intervals enforced")

    model, scope = build_valid_model()
    model.revoke()
    model.revoke()
    assert model.revocation_seq == 1
    assert not model.claim("attempt-2", 150, scope)
    traces.append("repeated revocation is idempotent and fences new claims")

    model, scope = build_valid_model()
    model.approval = Approval("approval-wrong-scope", model.evidence.digest,
                              Scope(scope.provider, "v2", scope.endpoint, scope.account,
                                    scope.region, scope.side_effect), 110, 190, 0)
    assert not model.claim("attempt-1", 150, scope)
    traces.append("approval/evidence scope mismatch: rejected")

    model, scope = build_valid_model()
    model.revoke()
    refreshed = Evidence("evidence-2", "sha256:e2", scope, 120, 240)
    model.refresh_evidence(refreshed)
    assert not model.claim("attempt-2", 150, scope)
    model.approve(Approval("approval-2", refreshed.digest, scope, 130, 230, 1))
    assert model.claim("attempt-2", 150, scope)
    traces.append("new evidence alone cannot reauthorize; matching fresh approval can")

    return traces


if __name__ == "__main__":
    for trace in run_probe():
        print(trace)
