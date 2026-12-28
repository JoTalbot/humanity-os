"""Crash/recovery model for durable non-equivocation state.

This is an executable failure-ordering model, not a storage engine or consensus
implementation. The trusted generation anchor must live outside the rollback
domain of the snapshot being checked.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LedgerSnapshot:
    generation: int
    votes: tuple[tuple[str, int, str, str], ...]
    high_water_epochs: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class TrustedCheckpoint:
    """Externally retained commitment to one exact ledger snapshot."""

    generation: int
    snapshot_digest: str


@dataclass(frozen=True, slots=True)
class VoteReceipt:
    configuration: str
    epoch: int
    slot: str
    digest: str
    durable_generation: int


class StaleRecoveryError(ValueError):
    """Raised when restored state is older than the trusted generation anchor."""


class ConflictingVoteError(ValueError):
    """Raised when a signer is asked to equivocate for one config/epoch/slot."""


class DurableVoteLedger:
    """Model write-before-ack vote persistence and rollback-aware recovery."""

    def __init__(self) -> None:
        self._generation = 0
        self._votes: dict[tuple[str, int, str], str] = {}
        self._high_water_epochs: dict[str, int] = {}

    @property
    def generation(self) -> int:
        return self._generation

    def persist_vote(
        self, configuration: str, epoch: int, slot: str, digest: str
    ) -> VoteReceipt:
        if not isinstance(configuration, str) or not configuration:
            raise ValueError("configuration must be a non-empty string")
        if type(epoch) is not int or epoch < 0:
            raise ValueError("epoch must be a non-negative integer")
        if not isinstance(slot, str) or not slot:
            raise ValueError("slot must be a non-empty string")
        if not isinstance(digest, str) or not digest:
            raise ValueError("digest must be a non-empty string")

        high_water = self._high_water_epochs.get(configuration, -1)
        if epoch < high_water:
            raise StaleRecoveryError("vote epoch is below the durable fencing epoch")

        key = (configuration, epoch, slot)
        previous = self._votes.get(key)
        if previous is not None and previous != digest:
            raise ConflictingVoteError("conflicting vote already persisted")
        if previous is None:
            self._votes[key] = digest
            self._generation += 1
        self._high_water_epochs[configuration] = max(high_water, epoch)
        # A caller may issue an acknowledgement only after this method returns.
        return VoteReceipt(configuration, epoch, slot, digest, self._generation)

    def acknowledge(self, receipt: VoteReceipt) -> None:
        """Validate that the exact vote remains present before acknowledgement."""
        key = (receipt.configuration, receipt.epoch, receipt.slot)
        if (
            self._votes.get(key) != receipt.digest
            or self._generation < receipt.durable_generation
            or self._high_water_epochs.get(receipt.configuration, -1) < receipt.epoch
        ):
            raise StaleRecoveryError("vote is not durably present; acknowledgement denied")

    def snapshot(self) -> LedgerSnapshot:
        return LedgerSnapshot(
            generation=self._generation,
            votes=tuple(
                (configuration, epoch, slot, digest)
                for (configuration, epoch, slot), digest in sorted(self._votes.items())
            ),
            high_water_epochs=tuple(sorted(self._high_water_epochs.items())),
        )

    def trusted_checkpoint(self) -> TrustedCheckpoint:
        """Return a commitment that must be stored outside this ledger's rollback domain."""
        snapshot = self.snapshot()
        return TrustedCheckpoint(snapshot.generation, _snapshot_digest(snapshot))

    @classmethod
    def recover(
        cls,
        snapshot: LedgerSnapshot,
        *,
        trusted_generation: int | None = None,
        trusted_checkpoint: TrustedCheckpoint | None = None,
    ) -> DurableVoteLedger:
        if (trusted_generation is None) == (trusted_checkpoint is None):
            raise ValueError("provide exactly one trusted recovery anchor")
        if trusted_generation is not None and (
            type(trusted_generation) is not int or trusted_generation < 0
        ):
            raise ValueError("trusted_generation must be a non-negative integer")
        if trusted_checkpoint is not None and (
            not isinstance(trusted_checkpoint, TrustedCheckpoint)
            or type(trusted_checkpoint.generation) is not int
            or trusted_checkpoint.generation < 0
            or not isinstance(trusted_checkpoint.snapshot_digest, str)
            or len(trusted_checkpoint.snapshot_digest) != 64
            or any(
                char not in "0123456789abcdef"
                for char in trusted_checkpoint.snapshot_digest
            )
        ):
            raise ValueError("trusted_checkpoint is malformed")
        if not isinstance(snapshot, LedgerSnapshot):
            raise TypeError("snapshot must be a LedgerSnapshot")
        if type(snapshot.generation) is not int or snapshot.generation < 0:
            raise ValueError("snapshot contains an invalid generation")
        if (
            trusted_generation is not None
            and snapshot.generation < trusted_generation
        ):
            raise StaleRecoveryError("snapshot predates trusted monotonic generation")
        if (
            trusted_checkpoint is not None
            and snapshot.generation != trusted_checkpoint.generation
        ):
            raise StaleRecoveryError("snapshot generation does not match trusted checkpoint")
        if not isinstance(snapshot.votes, tuple):
            raise TypeError("snapshot votes must be a tuple")
        if not isinstance(snapshot.high_water_epochs, tuple):
            raise TypeError("snapshot high-water epochs must be a tuple")
        # An exact external checkpoint is the authority for the complete
        # snapshot. Check it before semantic invariants so deletion or
        # substitution is classified as stale/tampered state, not merely as
        # an internally inconsistent ledger.
        if (
            trusted_checkpoint is not None
            and _snapshot_digest(snapshot) != trusted_checkpoint.snapshot_digest
        ):
            raise StaleRecoveryError("snapshot contents do not match trusted checkpoint")

        votes: dict[tuple[str, int, str], str] = {};
        for record in snapshot.votes:
            if not isinstance(record, tuple) or len(record) != 4:
                raise ValueError("snapshot contains a malformed vote record")
            configuration, epoch, slot, digest = record
            if (
                not isinstance(configuration, str)
                or not configuration
                or type(epoch) is not int
                or epoch < 0
                or not isinstance(slot, str)
                or not slot
                or not isinstance(digest, str)
                or not digest
            ):
                raise ValueError("snapshot contains an invalid vote record")
            key = (configuration, epoch, slot)
            if key in votes:
                raise ValueError("snapshot contains a duplicate vote key")
            votes[key] = digest

        high_water_epochs: dict[str, int] = {}
        for record in snapshot.high_water_epochs:
            if not isinstance(record, tuple) or len(record) != 2:
                raise ValueError("snapshot contains a malformed fencing record")
            configuration, epoch = record
            if (
                not isinstance(configuration, str)
                or not configuration
                or type(epoch) is not int
                or epoch < 0
            ):
                raise ValueError("snapshot contains an invalid fencing record")
            if configuration in high_water_epochs:
                raise ValueError("snapshot contains a duplicate fencing record")
            high_water_epochs[configuration] = epoch

        expected_high_water: dict[str, int] = {}
        for configuration, epoch, _slot in votes:
            expected_high_water[configuration] = max(
                expected_high_water.get(configuration, -1), epoch
            )
        if high_water_epochs != expected_high_water:
            raise ValueError("snapshot fencing epochs do not match persisted votes")
        if snapshot.generation != len(votes):
            raise ValueError("snapshot generation does not match its vote count")
        ledger = cls()
        ledger._generation = snapshot.generation
        ledger._votes = votes
        ledger._high_water_epochs = high_water_epochs
        return ledger


def _snapshot_digest(snapshot: LedgerSnapshot) -> str:
    """Hash a canonical representation for comparison with an external anchor."""
    payload = {
        "generation": snapshot.generation,
        "votes": snapshot.votes,
        "high_water_epochs": snapshot.high_water_epochs,
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
