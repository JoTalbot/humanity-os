"""Research model for quorum-authorized trust-epoch rollover.

This is an in-memory crash-fault model, not an authenticated production protocol.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re

from research_prototypes.quota_anchor_quorum import (
    AnchorSnapshot,
    QuorumAnchor,
    QuorumCertificate,
    QuorumUnavailable,
)

_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _valid_snapshot(snapshot: AnchorSnapshot) -> bool:
    if (
        isinstance(snapshot.sequence, bool)
        or not isinstance(snapshot.sequence, int)
        or snapshot.sequence < 0
        or isinstance(snapshot.revision, bool)
        or not isinstance(snapshot.revision, int)
        or snapshot.revision < 0
        or not isinstance(snapshot.digest, str)
        or not _HEX_DIGEST.fullmatch(snapshot.digest)
    ):
        return False
    if snapshot.sequence == 0:
        return snapshot.revision == 0 and snapshot.digest == "0" * 64
    return 0 < snapshot.revision <= snapshot.sequence


def _intent_digest(
    *,
    authority_id: str,
    configuration_digest: str,
    old_epoch: int,
    new_epoch: int,
    transition_id: str,
    expected: AnchorSnapshot,
) -> str:
    payload = {
        "authority_id": authority_id,
        "configuration_digest": configuration_digest,
        "expected": {
            "digest": expected.digest,
            "revision": expected.revision,
            "sequence": expected.sequence,
        },
        "new_epoch": new_epoch,
        "old_epoch": old_epoch,
        "transition_id": transition_id,
        "type": "trust-epoch-rollover-v1",
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class RolloverAuthorization:
    old_epoch: int
    new_epoch: int
    transition_id: str
    intent_digest: str
    expected: AnchorSnapshot
    certificate: QuorumCertificate


def authorize_rollover(
    current: QuorumAnchor,
    *,
    transition_id: str,
    new_epoch: int,
) -> RolloverAuthorization:
    """Commit a domain-separated rollover intent through the current quorum."""
    if not isinstance(transition_id, str) or not transition_id:
        raise ValueError("transition id must be a non-empty string")
    if (
        isinstance(new_epoch, bool)
        or not isinstance(new_epoch, int)
        or new_epoch != current.trust_epoch + 1
    ):
        raise ValueError("new trust epoch must be exactly the next epoch")

    expected = current.read_committed().snapshot
    intent = _intent_digest(
        authority_id=current.authority_id,
        configuration_digest=current.configuration_digest,
        old_epoch=current.trust_epoch,
        new_epoch=new_epoch,
        transition_id=transition_id,
        expected=expected,
    )
    certificate = current.advance(
        operation_id=f"trust-epoch-rollover:{transition_id}",
        expected=expected,
        new_sequence=expected.sequence + 1,
        new_digest=intent,
    )
    return RolloverAuthorization(
        current.trust_epoch, new_epoch, transition_id, intent, expected, certificate
    )


class TrustEpochRegistry:
    """Small state machine for authorized, idempotent epoch activation."""

    def __init__(self, active_epoch: int, *, authority_id: str):
        if (
            isinstance(active_epoch, bool)
            or not isinstance(active_epoch, int)
            or active_epoch < 0
        ):
            raise ValueError("active epoch must be a non-negative integer")
        if not isinstance(authority_id, str) or not authority_id:
            raise ValueError("authority id must be a non-empty string")
        self.active_epoch = active_epoch
        self.authority_id = authority_id
        self._receipts: dict[str, RolloverAuthorization] = {}

    def activate(
        self,
        authorization: RolloverAuthorization,
        previous_quorum: QuorumAnchor,
    ) -> int:
        if not isinstance(authorization, RolloverAuthorization):
            raise ValueError("invalid rollover authorization")
        if not isinstance(previous_quorum, QuorumAnchor):
            raise ValueError("previous quorum is required")
        if previous_quorum.authority_id != self.authority_id:
            raise ValueError("previous quorum authority does not match registry")

        # Validate every field used as a lookup key or by the digest arithmetic
        # before touching the receipt map. Frozen dataclasses can still be
        # reconstructed with malformed values via replace() or deserialization.
        if (
            not isinstance(authorization.transition_id, str)
            or not authorization.transition_id
        ):
            raise ValueError("invalid rollover transition id")
        if (
            isinstance(authorization.old_epoch, bool)
            or not isinstance(authorization.old_epoch, int)
            or authorization.old_epoch < 0
            or isinstance(authorization.new_epoch, bool)
            or not isinstance(authorization.new_epoch, int)
            or authorization.new_epoch < 0
        ):
            raise ValueError("invalid rollover epoch values")
        if (
            not isinstance(authorization.intent_digest, str)
            or not _HEX_DIGEST.fullmatch(authorization.intent_digest)
        ):
            raise ValueError("invalid rollover intent digest")
        if (
            not isinstance(authorization.expected, AnchorSnapshot)
            or not _valid_snapshot(authorization.expected)
        ):
            raise ValueError("invalid rollover predecessor snapshot")
        if not isinstance(authorization.certificate, QuorumCertificate):
            raise ValueError("invalid rollover quorum certificate")

        prior = self._receipts.get(authorization.transition_id)
        if prior is not None:
            if prior != authorization:
                raise ValueError("rollover transition id conflict")
            return self.active_epoch
        if self.active_epoch != previous_quorum.trust_epoch:
            raise ValueError("active epoch does not match previous quorum")
        if (
            authorization.old_epoch != self.active_epoch
            or authorization.new_epoch != self.active_epoch + 1
        ):
            raise ValueError("rollover epoch sequence is invalid")

        certificate = authorization.certificate
        if not previous_quorum.verify_certificate(certificate):
            raise ValueError("rollover quorum certificate is invalid")
        try:
            current = previous_quorum.read_committed()
        except QuorumUnavailable as exc:
            raise ValueError("previous quorum head is unavailable") from exc
        if current != certificate:
            raise ValueError("rollover certificate is not the current quorum head")

        expected_intent = _intent_digest(
            authority_id=previous_quorum.authority_id,
            configuration_digest=previous_quorum.configuration_digest,
            old_epoch=authorization.old_epoch,
            new_epoch=authorization.new_epoch,
            transition_id=authorization.transition_id,
            expected=authorization.expected,
        )
        if expected_intent != authorization.intent_digest:
            raise ValueError("rollover intent digest mismatch")
        if (
            certificate.snapshot.revision != authorization.expected.revision + 1
            or certificate.snapshot.sequence != authorization.expected.sequence + 1
            or certificate.snapshot.digest != authorization.intent_digest
        ):
            raise ValueError("rollover target does not match authorized intent")
        if certificate.operation_id != (
            f"trust-epoch-rollover:{authorization.transition_id}"
        ):
            raise ValueError("rollover operation id mismatch")

        self.active_epoch = authorization.new_epoch
        self._receipts[authorization.transition_id] = authorization
        return self.active_epoch
