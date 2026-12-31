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
        protocol_version=1, root_id="root-west-1", root_epoch=7,
        authority_id="authority-2", authority_epoch=4, scope_digest=SCOPE,
        request_id="request-123", request_digest=REQUEST,
        previous_tuple=(2, 1, CHAIN), next_tuple=(3, 2, NEXT),
        root_commit_sequence=91, result_code="committed",
        signing_key_id="root-key-7", signature="",
    )
    signature = base64.b64encode(PRIVATE.sign(unsigned.signing_bytes())).decode("ascii")
    return replace(unsigned, signature=signature)


def _expected() -> ExpectedReceiptBinding:
    return ExpectedReceiptBinding(
        root_id="root-west-1", minimum_root_epoch=7, minimum_root_commit_sequence=91,
        authority_id="authority-2",
        authority_epoch=4, scope_digest=SCOPE, request_id="request-123",
        request_digest=REQUEST, previous_tuple=(2, 1, CHAIN),
        next_tuple=(3, 2, NEXT), signing_key_id="root-key-7",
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
        ("signing_key_id", "retired-key", "receipt_signing_key_id_mismatch"),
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
    tampered = replace(_signed_receipt(), root_commit_sequence=92)
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_invalid"):
        verify_freshness_receipt(tampered, public_key=PUBLIC, expected=_expected())


def test_wrong_signing_key_is_rejected() -> None:
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_invalid"):
        verify_freshness_receipt(
            _signed_receipt(), public_key=Ed25519PrivateKey.generate().public_key(),
            expected=_expected(),
        )


def test_boolean_epoch_is_not_accepted_as_integer() -> None:
    receipt = replace(_signed_receipt(), root_epoch=True)
    with pytest.raises(ReceiptVerificationError, match="receipt_root_epoch_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


def test_noncanonical_digest_shape_is_rejected() -> None:
    receipt = replace(_signed_receipt(), request_digest="not-a-digest")
    with pytest.raises(ReceiptVerificationError, match="receipt_request_digest_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())



@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("minimum_root_epoch", True, "expected_minimum_root_epoch_invalid"),
        ("minimum_root_commit_sequence", True, "expected_minimum_root_commit_sequence_invalid"),
        ("authority_epoch", True, "expected_authority_epoch_invalid"),
        ("root_id", "", "expected_root_id_invalid"),
        ("scope_digest", "not-a-digest", "expected_scope_digest_invalid"),
        ("request_digest", "G" * 64, "expected_request_digest_invalid"),
        ("signing_key_id", "", "expected_signing_key_id_invalid"),
        ("previous_tuple", (True, 1, CHAIN), "expected_previous_tuple_invalid"),
        ("next_tuple", (3, -1, NEXT), "expected_next_tuple_invalid"),
    ],
)
def test_malformed_expected_binding_is_rejected(
    field: str, value: object, message: str
) -> None:
    expected = replace(_expected(), **{field: value})
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(
            _signed_receipt(), public_key=PUBLIC, expected=expected
        )



@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("root_id", "root\nwest", "receipt_root_id_invalid"),
        ("request_id", "x" * 129, "receipt_request_id_invalid"),
        ("signing_key_id", "key\x00id", "receipt_signing_key_id_invalid"),
        ("authority_id", " ", "receipt_authority_id_invalid"),
    ],
)
def test_receipt_rejects_unbounded_or_nonprintable_identifiers(
    field: str, value: str, message: str
) -> None:
    receipt = replace(_signed_receipt(), **{field: value})
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("root_id", "r" * 129, "expected_root_id_invalid"),
        ("request_id", "request\t123", "expected_request_id_invalid"),
        ("signing_key_id", "key\x7fid", "expected_signing_key_id_invalid"),
    ],
)
def test_expected_binding_rejects_unbounded_or_nonprintable_identifiers(
    field: str, value: str, message: str
) -> None:
    expected = replace(_expected(), **{field: value})
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(
            _signed_receipt(), public_key=PUBLIC, expected=expected
        )


def test_non_binding_object_is_rejected() -> None:
    with pytest.raises(ReceiptVerificationError, match="expected_binding_type_invalid"):
        verify_freshness_receipt(
            _signed_receipt(), public_key=PUBLIC, expected=None  # type: ignore[arg-type]
        )


def test_invalid_public_key_object_is_rejected() -> None:
    with pytest.raises(ReceiptVerificationError, match="receipt_public_key_invalid"):
        verify_freshness_receipt(
            _signed_receipt(), public_key=object(), expected=_expected()  # type: ignore[arg-type]
        )


def test_non_text_signature_is_rejected() -> None:
    receipt = replace(_signed_receipt(), signature=None)
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_encoding_invalid"):
        verify_freshness_receipt(
            receipt, public_key=PUBLIC, expected=_expected()
        )


def test_oversized_signature_is_rejected_before_decode() -> None:
    receipt = replace(_signed_receipt(), signature="A" * 100_000)
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_length_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


def test_non_ascii_signature_is_rejected() -> None:
    receipt = replace(_signed_receipt(), signature="é" * 88)
    with pytest.raises(ReceiptVerificationError, match="receipt_signature_encoding_invalid"):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


def test_noncanonical_base64_signature_is_rejected() -> None:
    receipt = _signed_receipt()
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    last_data_index = alphabet.index(receipt.signature[-3])
    # The final Base64 sextet carries only two data bits for a 64-byte value;
    # changing a padding bit can decode to the same signature bytes.
    noncanonical = (
        receipt.signature[:-3]
        + alphabet[(last_data_index & 0b110000) | ((last_data_index + 1) & 0b001111)]
        + receipt.signature[-2:]
    )
    with pytest.raises(
        ReceiptVerificationError, match="receipt_signature_encoding_noncanonical"
    ):
        verify_freshness_receipt(
            replace(receipt, signature=noncanonical),
            public_key=PUBLIC,
            expected=_expected(),
        )


def test_commit_sequence_below_independent_floor_is_rejected() -> None:
    expected = replace(_expected(), minimum_root_commit_sequence=92)
    with pytest.raises(ReceiptVerificationError, match="receipt_commit_sequence_stale"):
        verify_freshness_receipt(
            _signed_receipt(), public_key=PUBLIC, expected=expected
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("root_epoch", 2**53, "receipt_root_epoch_invalid"),
        ("authority_epoch", 2**53, "receipt_authority_epoch_invalid"),
        ("root_commit_sequence", 2**53, "receipt_root_commit_sequence_invalid"),
        ("previous_tuple", (2**53, 1, CHAIN), "receipt_previous_tuple_invalid"),
        ("next_tuple", (3, 2**53, NEXT), "receipt_next_tuple_invalid"),
    ],
)
def test_receipt_rejects_integers_outside_json_safe_range(
    field: str, value: object, message: str
) -> None:
    receipt = replace(_signed_receipt(), **{field: value})
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(receipt, public_key=PUBLIC, expected=_expected())


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("minimum_root_epoch", 2**53, "expected_minimum_root_epoch_invalid"),
        ("minimum_root_commit_sequence", 2**53, "expected_minimum_root_commit_sequence_invalid"),
        ("authority_epoch", 2**53, "expected_authority_epoch_invalid"),
        ("previous_tuple", (2**53, 1, CHAIN), "expected_previous_tuple_invalid"),
        ("next_tuple", (3, 2**53, NEXT), "expected_next_tuple_invalid"),
    ],
)
def test_expected_binding_rejects_integers_outside_json_safe_range(
    field: str, value: object, message: str
) -> None:
    expected = replace(_expected(), **{field: value})
    with pytest.raises(ReceiptVerificationError, match=message):
        verify_freshness_receipt(_signed_receipt(), public_key=PUBLIC, expected=expected)


def test_maximum_json_safe_integer_remains_valid() -> None:
    expected = replace(_expected(), minimum_root_commit_sequence=2**53 - 1)
    receipt = replace(_signed_receipt(), root_commit_sequence=2**53 - 1)
    signature = base64.b64encode(PRIVATE.sign(receipt.signing_bytes())).decode("ascii")
    verify_freshness_receipt(
        replace(receipt, signature=signature), public_key=PUBLIC, expected=expected
    )


def test_callable_but_invalid_public_key_is_rejected() -> None:
    class BrokenVerifier:
        def verify(self, signature: bytes, payload: bytes) -> None:
            raise TypeError("malformed verifier")

    with pytest.raises(ReceiptVerificationError, match="receipt_public_key_invalid"):
        verify_freshness_receipt(
            _signed_receipt(), public_key=BrokenVerifier(), expected=_expected()  # type: ignore[arg-type]
        )



def test_version_one_signing_bytes_match_frozen_reference_vector() -> None:
    """Lock the Python v1 wire bytes and deterministic Ed25519 reference output."""
    private_key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    receipt = FreshnessReceipt(
        protocol_version=1,
        root_id="root-west-1",
        root_epoch=7,
        authority_id="authority-2",
        authority_epoch=4,
        scope_digest="a" * 64,
        request_id="request-123",
        request_digest="b" * 64,
        previous_tuple=(2, 1, "c" * 64),
        next_tuple=(3, 2, "d" * 64),
        root_commit_sequence=91,
        result_code="committed",
        signing_key_id="root-key-7",
        signature="",
    )
    expected_wire = (
        b'{"authority_epoch":4,"authority_id":"authority-2",'
        b'"next_tuple":[3,2,"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"],'
        b'"previous_tuple":[2,1,"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"],'
        b'"protocol_version":1,"request_digest":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",'
        b'"request_id":"request-123","result_code":"committed","root_commit_sequence":91,'
        b'"root_epoch":7,"root_id":"root-west-1",'
        b'"scope_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
        b'"signing_key_id":"root-key-7"}'
    )
    assert receipt.signing_bytes() == expected_wire
    assert base64.b64encode(private_key.sign(expected_wire)).decode("ascii") == (
        "qLuJKLB2A7v5YCGd21ZClQBWSxVo0RgFMdXcYVZF9MyorHAWOPlMoAa5rAhSMipeIc7C5MazpqVVNFDI1tMBCQ=="
    )


def test_ascii_string_escaping_is_stable_for_jcs_subset() -> None:
    """Freeze JSON escaping for the verifier's restricted ASCII string domain."""
    receipt = replace(_signed_receipt(), authority_id='authority-"\\\n\t\x00\x01')
    assert (
        b'"authority_id":"authority-\\"\\\\\\n\\t\\u0000\\u0001"'
        in receipt.signing_bytes()
    )

def test_all_ascii_code_points_have_expected_json_escapes() -> None:
    """Exercise every ASCII code point in the signed text domain."""
    value = "".join(chr(codepoint) for codepoint in range(128))
    receipt = replace(_signed_receipt(), authority_id="authority-" + value)
    escapes = {
        8: r"\b", 9: r"\t", 10: r"\n", 12: r"\f", 13: r"\r",
        34: r'\"', 92: r"\\",
    }
    encoded = []
    for codepoint in range(128):
        if codepoint in escapes:
            encoded.append(escapes[codepoint])
        elif codepoint < 32 or codepoint > 0x7E:
            encoded.append(f"\\u{codepoint:04x}")
        else:
            encoded.append(chr(codepoint))
    expected = ('"authority_id":"authority-' + "".join(encoded) + '"').encode("ascii")
    signing_bytes = receipt.signing_bytes()
    assert expected in signing_bytes
    assert all(byte < 128 for byte in signing_bytes)
