"""Crash-fault quorum model for an independently retained quota checkpoint.

This is a deterministic in-memory research model, not a consensus service.
Witness acknowledgements are model evidence, not cryptographic signatures.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from threading import Lock

_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_GENESIS_DIGEST = "0" * 64


class WitnessConflict(RuntimeError):
    """A witness has accepted a different state or operation."""


class OperationConflict(WitnessConflict):
    """An operation ID was already bound to another request."""


class QuorumUnavailable(RuntimeError):
    """The requested operation could not collect a majority certificate."""


@dataclass(frozen=True, slots=True)
class AnchorSnapshot:
    sequence: int
    digest: str
    revision: int


@dataclass(frozen=True, slots=True)
class WitnessAck:
    witness_id: str
    operation_id: str
    snapshot: AnchorSnapshot
    authority_id: str
    configuration_digest: str
    trust_epoch: int


@dataclass(frozen=True, slots=True)
class QuorumCertificate:
    operation_id: str | None
    snapshot: AnchorSnapshot
    acknowledgements: tuple[WitnessAck, ...]
    authority_id: str
    configuration_digest: str
    trust_epoch: int


def _validate_snapshot(snapshot: AnchorSnapshot) -> None:
    if not isinstance(snapshot, AnchorSnapshot):
        raise TypeError("invalid anchor snapshot")
    if (
        isinstance(snapshot.sequence, bool)
        or not isinstance(snapshot.sequence, int)
        or snapshot.sequence < 0
    ):
        raise ValueError("invalid anchor sequence")
    if not isinstance(snapshot.digest, str) or not _HEX_DIGEST.fullmatch(
        snapshot.digest
    ):
        raise ValueError("invalid anchor digest")
    if snapshot.sequence == 0 and snapshot.digest != _GENESIS_DIGEST:
        raise ValueError("genesis anchor mismatch")
    if (
        isinstance(snapshot.revision, bool)
        or not isinstance(snapshot.revision, int)
        or snapshot.revision < 0
    ):
        raise ValueError("invalid anchor revision")
    if snapshot.sequence == 0 and snapshot.revision != 0:
        raise ValueError("genesis anchor revision mismatch")
    if snapshot.sequence > 0 and (
        snapshot.revision == 0 or snapshot.revision > snapshot.sequence
    ):
        raise ValueError("anchor sequence/revision mismatch")


def _validate_available_witnesses(
    selected: tuple[str, ...], witnesses: dict[str, object]
) -> None:
    """Reject malformed member selectors before hashing or dictionary lookup."""
    if (
        not isinstance(selected, tuple)
        or any(
            not isinstance(item, str) or not item or item not in witnesses
            for item in selected
        )
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("invalid available witness set")


class _Witness:
    """One non-Byzantine witness with process-local monotonic compare-and-swap state."""

    def __init__(
        self, witness_id: str, authority_id: str, configuration_digest: str,
        trust_epoch: int,
    ) -> None:
        self.witness_id = witness_id
        self.authority_id = authority_id
        self.configuration_digest = configuration_digest
        self.trust_epoch = trust_epoch
        self._snapshot = AnchorSnapshot(0, _GENESIS_DIGEST, 0)
        self._operation_id: str | None = None
        self._receipts: dict[
            str, tuple[AnchorSnapshot, AnchorSnapshot, WitnessAck]
        ] = {}
        self._lock = Lock()

    def read(self) -> tuple[AnchorSnapshot, str | None]:
        with self._lock:
            return self._snapshot, self._operation_id

    def accept(
        self,
        *,
        operation_id: str,
        expected: AnchorSnapshot,
        target: AnchorSnapshot,
    ) -> WitnessAck:
        with self._lock:
            prior = self._receipts.get(operation_id)
            if prior is not None:
                prior_expected, prior_target, prior_ack = prior
                if prior_expected != expected or prior_target != target:
                    raise OperationConflict(
                        "operation id reused with different target"
                    )
                return prior_ack

            if self._snapshot != expected:
                raise WitnessConflict("stale witness snapshot")
            if target.revision != expected.revision + 1:
                raise WitnessConflict("revision must advance exactly once")
            if target.sequence <= expected.sequence:
                raise WitnessConflict("sequence must advance monotonically")

            ack = WitnessAck(
                self.witness_id, operation_id, target, self.authority_id,
                self.configuration_digest, self.trust_epoch,
            )
            self._snapshot = target
            self._operation_id = operation_id
            self._receipts[operation_id] = (expected, target, ack)
            return ack


class QuorumAnchor:
    """Majority-CAS model for crash-fault, independently administered witnesses.

    Every witness must retain monotonic state outside the application's backup
    set. A quorum certificate is meaningful only if witness identities and
    acknowledgements are authenticated by a real adapter.
    """

    def __init__(
        self,
        witness_ids: tuple[str, ...],
        quorum: int | None = None,
        *,
        authority_id: str,
        trust_epoch: int,
    ):
        if (
            not isinstance(witness_ids, tuple)
            or len(witness_ids) < 3
            or any(not isinstance(item, str) or not item for item in witness_ids)
            or len(set(witness_ids)) != len(witness_ids)
        ):
            raise ValueError(
                "witness ids must be a tuple of at least three unique names"
            )
        majority = len(witness_ids) // 2 + 1
        if quorum is not None and (
            isinstance(quorum, bool) or not isinstance(quorum, int)
        ):
            raise ValueError("quorum must be an integer strict majority")
        if quorum is not None and quorum != majority:
            raise ValueError("quorum must be a strict majority")
        if not isinstance(authority_id, str) or not authority_id:
            raise ValueError("authority id must be a non-empty string")
        if (
            isinstance(trust_epoch, bool)
            or not isinstance(trust_epoch, int)
            or trust_epoch < 0
        ):
            raise ValueError("trust epoch must be a non-negative integer")
        self._witness_ids = witness_ids
        self._quorum = majority
        self._authority_id = authority_id
        self._trust_epoch = trust_epoch
        configuration = {
            "authority_id": authority_id,
            "trust_epoch": trust_epoch,
            "quorum": majority,
            "witness_ids": sorted(witness_ids),
        }
        self._configuration_digest = hashlib.sha256(
            json.dumps(
                configuration, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        self._witnesses = {
            item: _Witness(
                item, authority_id, self.configuration_digest, trust_epoch
            )
            for item in witness_ids
        }

    @property
    def witness_ids(self) -> tuple[str, ...]:
        """Configured witness membership (read-only)."""
        return self._witness_ids

    @property
    def quorum(self) -> int:
        """Strict-majority threshold (read-only)."""
        return self._quorum

    @property
    def authority_id(self) -> str:
        """Pinned authority identity (read-only)."""
        return self._authority_id

    @property
    def trust_epoch(self) -> int:
        """Pinned trust epoch (read-only)."""
        return self._trust_epoch

    @property
    def configuration_digest(self) -> str:
        """Canonical configuration fingerprint (read-only)."""
        return self._configuration_digest

    def advance(
        self,
        *,
        operation_id: str,
        expected: AnchorSnapshot,
        new_sequence: int,
        new_digest: str,
        available: tuple[str, ...] | None = None,
    ) -> QuorumCertificate:
        if not isinstance(operation_id, str) or not operation_id:
            raise ValueError("invalid operation id")
        _validate_snapshot(expected)
        target = AnchorSnapshot(new_sequence, new_digest, expected.revision + 1)
        _validate_snapshot(target)
        if target.sequence <= expected.sequence:
            raise ValueError("target sequence must advance")

        selected = self.witness_ids if available is None else available
        _validate_available_witnesses(selected, self._witnesses)

        acknowledgements: list[WitnessAck] = []
        operation_conflicts = 0
        for witness_id in selected:
            try:
                ack = self._witnesses[witness_id].accept(
                    operation_id=operation_id,
                    expected=expected,
                    target=target,
                )
            except OperationConflict:
                operation_conflicts += 1
                continue
            except WitnessConflict:
                continue
            acknowledgements.append(ack)

        if len(acknowledgements) < self.quorum:
            if operation_conflicts:
                raise OperationConflict("operation id conflicts with witness history")
            raise QuorumUnavailable(
                f"majority not reached: {len(acknowledgements)}/{self.quorum}"
            )
        return QuorumCertificate(
            operation_id, target, tuple(acknowledgements), self.authority_id,
            self.configuration_digest, self.trust_epoch,
        )

    def read_committed(
        self, available: tuple[str, ...] | None = None
    ) -> QuorumCertificate:
        """Return the highest exact state held by a majority; otherwise fail closed."""
        selected = self.witness_ids if available is None else available
        _validate_available_witnesses(selected, self._witnesses)

        groups: dict[
            tuple[AnchorSnapshot, str | None], list[WitnessAck]
        ] = {}
        for witness_id in selected:
            snapshot, operation_id = self._witnesses[witness_id].read()
            ack = WitnessAck(
                witness_id, operation_id or "", snapshot, self.authority_id,
                self.configuration_digest, self.trust_epoch,
            )
            groups.setdefault((snapshot, operation_id), []).append(ack)

        committed = [
            (key, acks)
            for key, acks in groups.items()
            if len(acks) >= self.quorum
        ]
        if not committed:
            raise QuorumUnavailable("no majority-backed anchor state is readable")

        (snapshot, operation_id), acknowledgements = max(
            committed, key=lambda item: item[0][0].revision
        )
        return QuorumCertificate(
            operation_id, snapshot, tuple(acknowledgements), self.authority_id,
            self.configuration_digest, self.trust_epoch,
        )

    def verify_certificate(self, certificate: QuorumCertificate) -> bool:
        """Check model-level quorum shape; this does not authenticate acknowledgements."""
        if not isinstance(certificate, QuorumCertificate):
            return False
        if (
            certificate.authority_id != self.authority_id
            or certificate.configuration_digest != self.configuration_digest
            or isinstance(certificate.trust_epoch, bool)
            or not isinstance(certificate.trust_epoch, int)
            or certificate.trust_epoch != self.trust_epoch
        ):
            return False
        if (
            certificate.operation_id is not None
            and (
                not isinstance(certificate.operation_id, str)
                or not certificate.operation_id
            )
        ):
            return False
        if not isinstance(certificate.acknowledgements, tuple):
            return False
        try:
            _validate_snapshot(certificate.snapshot)
        except (TypeError, ValueError):
            return False

        if (
            certificate.snapshot.revision == 0
            and certificate.operation_id is not None
        ) or (
            certificate.snapshot.revision > 0
            and certificate.operation_id is None
        ):
            return False

        expected_operation_id = certificate.operation_id or ""
        ids: list[str] = []
        for ack in certificate.acknowledgements:
            if not isinstance(ack, WitnessAck):
                return False
            if (
                not isinstance(ack.witness_id, str)
                or ack.witness_id not in self._witnesses
                or ack.authority_id != self.authority_id
                or ack.configuration_digest != self.configuration_digest
                or isinstance(ack.trust_epoch, bool)
                or not isinstance(ack.trust_epoch, int)
                or ack.trust_epoch != self.trust_epoch
                or ack.operation_id != expected_operation_id
                or ack.snapshot != certificate.snapshot
            ):
                return False
            ids.append(ack.witness_id)

        return len(ids) >= self.quorum and len(ids) == len(set(ids))

    def verify_current_certificate(
        self,
        certificate: QuorumCertificate,
        available: tuple[str, ...] | None = None,
    ) -> bool:
        """Verify shape and require the certificate to match a live quorum read.

        This is still model-level freshness only: it relies on this in-memory
        witness set and does not authenticate acknowledgements or survive
        rollback/restart of the witness state.
        """
        if not self.verify_certificate(certificate):
            return False
        try:
            current = self.read_committed(available=available)
        except (QuorumUnavailable, ValueError):
            return False
        return (
            current.snapshot == certificate.snapshot
            and current.operation_id == certificate.operation_id
        )
