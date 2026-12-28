"""Research model for a rollback-resistant external checkpoint witness.

The witness is assumed to live outside both application and anchor backup
sets, with independently protected monotonic durability. This pure model does
not implement persistence, authentication, quorum, or disaster recovery.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_HEX = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class DurableAnchor:
    sequence: int
    revision: int
    digest: str
    receipt_id: str


@dataclass(frozen=True, slots=True)
class WitnessRecord:
    sequence: int
    revision: int
    digest: str
    receipt_id: str


def _validate(record: DurableAnchor | WitnessRecord) -> None:
    if not isinstance(record, (DurableAnchor, WitnessRecord)):
        raise ValueError("invalid checkpoint witness record")
    if (
        type(record.sequence) is not int
        or record.sequence < 0
        or type(record.revision) is not int
        or record.revision < 0
        or not isinstance(record.digest, str)
        or _HEX.fullmatch(record.digest) is None
        or not isinstance(record.receipt_id, str)
        or not record.receipt_id
    ):
        raise ValueError("invalid checkpoint witness record")
    if record.sequence == 0 and (
        record.revision != 0
        or record.digest != "0" * 64
        or record.receipt_id != "genesis"
    ):
        raise ValueError("invalid genesis checkpoint witness record")
    if record.sequence > 0 and record.receipt_id == "genesis":
        raise ValueError("invalid genesis checkpoint witness record")


def compare_anchor_to_witness(
    anchor: DurableAnchor, witness: WitnessRecord
) -> str:
    """Return a fail-closed classification for the anchor/witness pair.

    An authority ahead of the witness is not silently trusted: it may be a
    legitimate un-witnessed publication, but recovery needs an explicit
    receipt-validation and witness-advance protocol before accepting it.
    """
    _validate(anchor)
    _validate(witness)

    if anchor.revision < witness.revision:
        return "fail_closed_anchor_rollback"
    if anchor.revision > witness.revision:
        return "fail_closed_unwitnessed_advance"
    if (
        anchor.sequence != witness.sequence
        or anchor.digest != witness.digest
        or anchor.receipt_id != witness.receipt_id
    ):
        return "fail_closed_anchor_fork"
    return "anchor_matches_witness"
