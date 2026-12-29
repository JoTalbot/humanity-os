"""Binding and tamper regressions for external freshness receipt verification."""
from __future__ import annotations

import base64
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from research_prototypes.outbox_external_freshness_receipt import (
    ExpectedReceiptBinding,
    FreshnessReceipt,
    ReceiptVerificationError,
    verify_freshness_receipt,
)

PRIVATE = Ed25519PrivateKey.generate()
PUBLIC = PRIVATE.public_key()
SCOPE = "a" * 64
REQUEST = "b" * 64
CHAIN = "c" * 64
NEXT = "d" * 64


def _signed_receipt() -> FreshnessReceipt:
    unsigned = FreshnessReceipt(
        protocol_version=1,
        root_id="root-west-1",
        root_epoch=7,
        authority_id="authority-2",
        authority_epoch=4,
        scope_digest=SCOPE,
        request_id="request-123",
        request_digest=REQUEST,
        previous_tuple=(2, 1, CHAIN),
        next_tuple=(3, 2, NEXT),
        root_commit_sequence=91,
        result_code="committed",
        signing_key_id="root-key-7",
        signature="",
    )
    signature = base64.b64encode(PRIVATE.sign(unsigned.signing_bytes())).decode("ascii")
    return replace(unsigned, signature=signature)


def _expected() -> ExpectedReceiptBinding:
    return ExpectedReceiptBinding(
        root_id="root-west-1",
        minimum_root_epoch=7,
        authority_id="authority-2",
        authority_epoch=4,
        scope_digest=SCOPE,
        request_id="request-123",
        request_digest=REQUEST,
        previous_tuple=(2, 1, CHAIN),
        next_tuple=(3, 2, NEXT),
    )


def test_valid_receipt_is_accepted() -> None:
    verify_freshness_receipt(_signed_receipt(), public_key=PUBLIC, expected=_expected())


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("root_id", "root-east-1", "receipt_root_id_mismatch"),
        ("scope_digest", "e" * 64, "receipt_scope_digest_mismatch"),
        ("request_digest", "f" * 64, "receipt_request_digest_mismatch"),
        ("authority_epoch", 3, "receipt_authority_epoch_mismatch"),
        ("previous_tuple", (1, 0, CHAIN), "receipt_previous_tuple_mismatch"),
        ("next_tuple", (4, 3, NEXT), "receipt_next_tuple_mismatch"),
        ("root_epoch", 6, "receipt_root_epoch_stale"),
        ("result_code", "rejected", "receipt_result_not_committed"),
    ],
)
def test_signed_but_misbound_receipt_is_rejected(
    field: str, value: object, message: str
) -> None:
    receipt = _signed_receipt()
    changed = replace(receipt, **{field: value})
    signature = base64.b64encode(PRIVATE.sign(changed.signing_bytes())).decode("ascii")
    changed = replace(changed, signature=signature)
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(changed, public_key=PUBLIC, expected=_expected())


def test_tampered_receipt_is_rejected() -> None:
    receipt = _signed_receipt()
    tampered = replace(receipt, root_commit_sequence=92)
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_invalid"):
        verify_freshness_receipt(tampered, public_key=PUBLIC, expected=_expected())


def test_wrong_signing_key_is_rejected() -> None:
    receipt = _signed_receipt()
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_invalid"):
        verify_freshness_receipt(
            receipt, public_key=Ed25519PrivateKey.generate().public_key(), expected=_expected()
        )


def test_boolean_epoch_is_not_accepted_as_integer() -> None:
    receipt = replace(_signed_receipt(), root_epoch=True)
    with pytest.raises(ReceiptVerificationError, match="receipt_root_epoch_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


def test_noncanonical_digest_shape_is_rejected() -> None:
    receipt = replace(_signed_receipt(), request_digest="not-a-digest")
    with pytest.raises(ReceiptVerificationError, match="receipt_request_digest_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())
