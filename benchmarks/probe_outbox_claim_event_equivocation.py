"""Synthetic probe for Outbox claim-event identity and equivocation.

This is a bounded state-machine model only. It does not access a store,
provider, credential, or network.
"""

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import StrEnum

_HEX_256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_SAFE_INTEGER = (1 << 53) - 1


class AttemptState(StrEnum):
    CLAIMED = "claimed"
    UNKNOWN = "unknown"
    DELIVERED = "delivered"
    FAILED = "failed"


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

    def canonical_bytes(self) -> bytes:
        values = {
            "authorization_revision": self.authorization_revision,
            "attempt_id": self.attempt_id,
            "claim_token_digest": self.claim_token_digest,
            "event_id": self.event_id,
            "operation_id": self.operation_id,
            "operation_version": self.operation_version,
            "payload_sha256": self.payload_sha256,
            "workspace_id": self.workspace_id,
        }
        return json.dumps(
            values, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def is_well_formed(self) -> bool:
        string_fields = (
            self.event_id,
            self.attempt_id,
            self.operation_id,
            self.workspace_id,
            self.payload_sha256,
            self.authorization_revision,
            self.claim_token_digest,
        )
        if any(type(value) is not str or not value for value in string_fields):
            return False
        # JSON can parse escaped lone surrogates, but UTF-8 canonicalization
        # cannot encode them. Reject before fingerprinting or ledger lookup.
        try:
            for value in string_fields:
                value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return bool(
            type(self.operation_version) is int
            and 1 <= self.operation_version <= _MAX_SAFE_INTEGER
            and _HEX_256.fullmatch(self.payload_sha256)
            and _HEX_256.fullmatch(self.claim_token_digest)
        )


@dataclass
class ClaimLedger:
    capability_active: bool = True
    evidence_valid: bool = True
    accepted_event_fingerprints: dict[str, str] = field(default_factory=dict)
    attempt_event_ids: dict[str, str] = field(default_factory=dict)
    attempt_envelopes: dict[str, ClaimEnvelope] = field(default_factory=dict)
    attempts: dict[str, AttemptState] = field(default_factory=dict)
    idempotent_redeliveries: int = 0
    equivocations: int = 0
    rejected_claims: int = 0

    def claim(self, envelope: ClaimEnvelope) -> str:
        if not isinstance(envelope, ClaimEnvelope) or not envelope.is_well_formed():
            self.rejected_claims += 1
            return "malformed"

        fingerprint = envelope.fingerprint()
        accepted = self.accepted_event_fingerprints.get(envelope.event_id)
        if accepted is not None:
            if accepted == fingerprint:
                self.idempotent_redeliveries += 1
                return "idempotent"
            self.equivocations += 1
            return "event_equivocation"

        prior_event = self.attempt_event_ids.get(envelope.attempt_id)
        if prior_event is not None:
            self.rejected_claims += 1
            return "attempt_already_bound"

        if not self.capability_active or not self.evidence_valid:
            self.rejected_claims += 1
            return "not_authorized"

        self.accepted_event_fingerprints[envelope.event_id] = fingerprint
        self.attempt_event_ids[envelope.attempt_id] = envelope.event_id
        self.attempt_envelopes[envelope.attempt_id] = envelope
        self.attempts[envelope.attempt_id] = AttemptState.CLAIMED
        return "accepted"

    def revoke(self) -> None:
        self.capability_active = False
        for attempt_id, state in tuple(self.attempts.items()):
            if state is AttemptState.CLAIMED:
                self.attempts[attempt_id] = AttemptState.UNKNOWN

    def expire_evidence(self) -> None:
        self.evidence_valid = False

    def outcome(self, attempt_id: str, state: AttemptState) -> str:
        current = self.attempts.get(attempt_id)
        if current is state:
            return "idempotent"
        if current not in (AttemptState.CLAIMED, AttemptState.UNKNOWN):
            return "rejected"
        self.attempts[attempt_id] = state
        return "accepted"


def sample_envelope(**overrides: object) -> ClaimEnvelope:
    values: dict[str, object] = {
        "event_id": "evt-001",
        "attempt_id": "attempt-001",
        "operation_id": "operation-001",
        "operation_version": 3,
        "workspace_id": "workspace-001",
        "payload_sha256": "a" * 64,
        "authorization_revision": "approval-rev-7",
        "claim_token_digest": "b" * 64,
    }
    values.update(overrides)
    return ClaimEnvelope(**values)  # type: ignore[arg-type]


def run_probe() -> dict[str, int]:
    scenarios = 0
    idempotent = 0
    equivocation = 0
    rejected = 0

    for field_name, changed in (
        ("attempt_id", "attempt-002"),
        ("operation_id", "operation-002"),
        ("operation_version", 4),
        ("workspace_id", "workspace-002"),
        ("payload_sha256", "c" * 64),
        ("authorization_revision", "approval-rev-8"),
        ("claim_token_digest", "d" * 64),
    ):
        ledger = ClaimLedger()
        original = sample_envelope()
        assert ledger.claim(original) == "accepted"
        altered = sample_envelope(**{field_name: changed})
        result = ledger.claim(altered)
        assert result == "event_equivocation"
        assert ledger.attempts["attempt-001"] is AttemptState.CLAIMED
        scenarios += 1
        equivocation += 1

    ledger = ClaimLedger()
    original = sample_envelope()
    assert ledger.claim(original) == "accepted"
    ledger.revoke()
    assert ledger.claim(original) == "idempotent"
    assert ledger.attempts["attempt-001"] is AttemptState.UNKNOWN
    scenarios += 1
    idempotent += 1

    ledger = ClaimLedger()
    assert ledger.claim(sample_envelope()) == "accepted"
    assert ledger.claim(sample_envelope(event_id="evt-002")) == "attempt_already_bound"
    scenarios += 1
    rejected += 1

    return {
        "scenarios": scenarios,
        "equivocation_rejected": equivocation,
        "exact_redelivery_idempotent": idempotent,
        "distinct_event_same_attempt_rejected": rejected,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    result = run_probe()
    print(json.dumps(result, indent=2, sort_keys=True) if args.summary else result)
