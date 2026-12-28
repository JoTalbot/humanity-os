"""Crash/recovery model for durable non-equivocation state.

This is an executable failure-ordering model, not a storage engine or consensus
implementation. The trusted generation anchor must live outside the rollback
domain of the snapshot being checked.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LedgerSnapshot:
    generation: int
    votes: tuple[tuple[str, int, str, str], ...]
    high_water_epochs: tuple[tuple[str, int], ...]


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

    @classmethod
    def recover(
        cls, snapshot: LedgerSnapshot, *, trusted_generation: int
    ) -> "DurableVoteLedger":
        if type(trusted_generation) is not int or trusted_generation < 0:
            raise ValueError("trusted_generation must be a non-negative integer")
        if not isinstance(snapshot, LedgerSnapshot):
            raise ValueError("snapshot must be a LedgerSnapshot")
        if snapshot.generation < trusted_generation:
            raise StaleRecoveryError("snapshot predates trusted monotonic generation")
        ledger = cls()
        ledger._generation = snapshot.generation
        ledger._votes = {
            (configuration, epoch, slot): digest
            for configuration, epoch, slot, digest in snapshot.votes
        }
        ledger._high_water_epochs = dict(snapshot.high_water_epochs)
        if any(
            type(epoch) is not int or epoch < 0
            for epoch in ledger._high_water_epochs.values()
        ):
            raise ValueError("snapshot contains an invalid fencing epoch")
        return ledger
