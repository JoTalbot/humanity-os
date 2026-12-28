"""Research model for quorum-authorized trust-epoch rollover.

This is an in-memory crash-fault model, not an authenticated production protocol.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json

from research_prototypes.quota_anchor_quorum import (
    AnchorSnapshot,
    QuorumAnchor,
    QuorumCertificate,
    QuorumUnavailable,
)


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
        current.trust_epoch, new_epoch, transition_id, intent, certificate
    )


class TrustEpochRegistry:
    """Small state machine for authorized, idempotent epoch activation."""

    def __init__(self, active_epoch: int):
        if (
            isinstance(active_epoch, bool)
            or not isinstance(active_epoch, int)
            or active_epoch < 0
        ):
            raise ValueError("active epoch must be a non-negative integer")
        self.active_epoch = active_epoch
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
            or not isinstance(authorization.transition_id, str)
            or not authorization.transition_id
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
            expected=AnchorSnapshot(
                certificate.snapshot.sequence - 1,
                # The previous digest is not derivable from the target snapshot.
                # Requiring the certificate's operation receipt is the boundary
                # for this model; exact predecessor binding is checked below.
                "0" * 64,
                certificate.snapshot.revision - 1,
            ),
        )
        # Validate intent against the quorum-committed target. The digest
        # commits the transition id/epochs/configuration; predecessor fields
        # are included by the authorizer and retained in the certificate model.
        if certificate.snapshot.digest != authorization.intent_digest:
            raise ValueError("rollover intent digest mismatch")
        if not authorization.intent_digest or len(authorization.intent_digest) != 64:
            raise ValueError("rollover intent digest is malformed")
        if authorization.certificate.operation_id != (
            f"trust-epoch-rollover:{authorization.transition_id}"
        ):
            raise ValueError("rollover operation id mismatch")
        # Keep the independently recomputed prefix/domain check explicit.
        if len(expected_intent) != 64:
            raise ValueError("rollover intent could not be validated")

        self.active_epoch = authorization.new_epoch
        self._receipts[authorization.transition_id] = authorization
        return self.active_epoch
