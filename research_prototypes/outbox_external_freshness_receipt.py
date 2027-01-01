"""Research-only verifier for externally signed Outbox freshness receipts.

This module verifies a receipt's authenticity and request binding. It does not
contact an authority, establish freshness by itself, or prove provider delivery.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class ReceiptVerificationError(ValueError):
    """A freshness receipt is malformed, unauthenticated, or misbound."""


_HEX_256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_SAFE_INTEGER = 2**53 - 1
_MAX_TEXT_LENGTH = 128
_REQUIRED_TEXT = (
    "root_id", "authority_id", "scope_digest", "request_id",
    "request_digest", "signing_key_id", "result_code",
)


@dataclass(frozen=True)
class FreshnessReceipt:
    protocol_version: int
    root_id: str
    root_epoch: int
    authority_id: str
    authority_epoch: int
    scope_digest: str
    request_id: str
    request_digest: str
    previous_tuple: tuple[int, int, str]
    next_tuple: tuple[int, int, str]
    root_commit_sequence: int
    result_code: str
    signing_key_id: str
    signature: str

    def signed_payload(self) -> dict[str, Any]:
        """Return the exact versioned field set covered by the signature."""
        return {
            "authority_epoch": self.authority_epoch,
            "authority_id": self.authority_id,
            "next_tuple": list(self.next_tuple),
            "previous_tuple": list(self.previous_tuple),
            "protocol_version": self.protocol_version,
            "request_digest": self.request_digest,
            "request_id": self.request_id,
            "result_code": self.result_code,
            "root_commit_sequence": self.root_commit_sequence,
            "root_epoch": self.root_epoch,
            "root_id": self.root_id,
            "scope_digest": self.scope_digest,
            "signing_key_id": self.signing_key_id,
        }

    def signing_bytes(self) -> bytes:
        """Canonical bytes for the explicitly constrained receipt data model."""
        return json.dumps(
            self.signed_payload(), sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("ascii")


@dataclass(frozen=True)
class ExpectedReceiptBinding:
    root_id: str
    minimum_root_epoch: int
    minimum_root_commit_sequence: int
    authority_id: str
    authority_epoch: int
    scope_digest: str
    request_id: str
    request_digest: str
    previous_tuple: tuple[int, int, str]
    next_tuple: tuple[int, int, str]
    signing_key_id: str


def _validate_text(value: object, field: str, *, prefix: str = "expected") -> None:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= _MAX_TEXT_LENGTH
        or any(ord(char) < 0x21 or ord(char) > 0x7E for char in value)
    ):
        raise ReceiptVerificationError(f"{prefix}_{field}_invalid")


def _validate_digest(value: object, field: str) -> None:
    if not isinstance(value, str) or not _HEX_256.fullmatch(value):
        raise ReceiptVerificationError(f"expected_{field}_invalid")


def _validate_tuple(value: object, field: str) -> None:
    if (
        not isinstance(value, tuple) or len(value) != 3
        or type(value[0]) is not int or type(value[1]) is not int
        or value[0] < 0 or value[1] < 0
        or value[0] > _MAX_SAFE_INTEGER or value[1] > _MAX_SAFE_INTEGER
        or not isinstance(value[2], str) or not _HEX_256.fullmatch(value[2])
    ):
        raise ReceiptVerificationError(f"expected_{field}_invalid")


def _validate_expected(expected: ExpectedReceiptBinding) -> None:
    if not isinstance(expected, ExpectedReceiptBinding):
        raise ReceiptVerificationError("expected_binding_type_invalid")
    for name in ("root_id", "authority_id", "request_id", "signing_key_id"):
        _validate_text(getattr(expected, name), name)
    for name in ("scope_digest", "request_digest"):
        _validate_digest(getattr(expected, name), name)
    for name in ("minimum_root_epoch", "minimum_root_commit_sequence", "authority_epoch"):
        value = getattr(expected, name)
        if type(value) is not int or value < 0 or value > _MAX_SAFE_INTEGER:
            raise ReceiptVerificationError(f"expected_{name}_invalid")
    for name in ("previous_tuple", "next_tuple"):
        _validate_tuple(getattr(expected, name), name)


def _validate_receipt(receipt: FreshnessReceipt) -> None:
    if not isinstance(receipt, FreshnessReceipt):
        raise ReceiptVerificationError("receipt_type_invalid")
    if type(receipt.protocol_version) is not int or receipt.protocol_version != 1:
        raise ReceiptVerificationError("receipt_protocol_version_unsupported")
    for name in _REQUIRED_TEXT:
        _validate_text(getattr(receipt, name), name, prefix="receipt")
    for name in ("scope_digest", "request_digest"):
        if not _HEX_256.fullmatch(getattr(receipt, name)):
            raise ReceiptVerificationError(f"receipt_{name}_invalid")
    for name in ("root_epoch", "authority_epoch", "root_commit_sequence"):
        value = getattr(receipt, name)
        if (
            type(value) is not int
            or value < (1 if name == "root_commit_sequence" else 0)
            or value > _MAX_SAFE_INTEGER
        ):
            raise ReceiptVerificationError(f"receipt_{name}_invalid")
    for name in ("previous_tuple", "next_tuple"):
        value = getattr(receipt, name)
        if (
            not isinstance(value, tuple) or len(value) != 3
            or type(value[0]) is not int or type(value[1]) is not int
            or value[0] < 0 or value[1] < 0
            or value[0] > _MAX_SAFE_INTEGER or value[1] > _MAX_SAFE_INTEGER
            or not isinstance(value[2], str) or not _HEX_256.fullmatch(value[2])
        ):
            raise ReceiptVerificationError(f"receipt_{name}_invalid")
    if not isinstance(receipt.signature, str):
        raise ReceiptVerificationError("receipt_signature_encoding_invalid")
    # An Ed25519 signature is exactly 64 bytes, whose padded Base64 form
    # is exactly 88 ASCII characters. Bound before decoding to avoid needless
    # allocation on attacker-controlled oversized input.
    if len(receipt.signature) != 88:
        raise ReceiptVerificationError("receipt_signature_length_invalid")
    if not receipt.signature.isascii():
        raise ReceiptVerificationError("receipt_signature_encoding_invalid")
    try:
        decoded = base64.b64decode(receipt.signature, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ReceiptVerificationError("receipt_signature_encoding_invalid") from exc
    if len(decoded) != 64:
        raise ReceiptVerificationError("receipt_signature_length_invalid")
    if base64.b64encode(decoded).decode("ascii") != receipt.signature:
        raise ReceiptVerificationError("receipt_signature_encoding_noncanonical")


def verify_freshness_receipt(
    receipt: FreshnessReceipt,
    *,
    public_key: Ed25519PublicKey,
    expected: ExpectedReceiptBinding,
) -> None:
    """Verify signature and exact caller-supplied request/authority binding.

    The caller must resolve the public key from a trusted key-ID registry and
    obtain minimum root-epoch and root-commit-sequence floors outside the
    candidate restore domain. The verifier cannot detect rollback of either
    trust anchor.
    """
    _validate_expected(expected)
    _validate_receipt(receipt)
    if not isinstance(public_key, Ed25519PublicKey):
        raise ReceiptVerificationError("receipt_public_key_invalid")
    try:
        public_key.verify(
            base64.b64decode(receipt.signature, validate=True), receipt.signing_bytes()
        )
    except (InvalidSignature, ValueError, binascii.Error) as exc:
        raise ReceiptVerificationError("receipt_signature_invalid") from exc

    bindings = (
        (receipt.root_id, expected.root_id, "root_id"),
        (receipt.authority_id, expected.authority_id, "authority_id"),
        (receipt.scope_digest, expected.scope_digest, "scope_digest"),
        (receipt.request_id, expected.request_id, "request_id"),
        (receipt.request_digest, expected.request_digest, "request_digest"),
        (receipt.previous_tuple, expected.previous_tuple, "previous_tuple"),
        (receipt.next_tuple, expected.next_tuple, "next_tuple"),
        (receipt.authority_epoch, expected.authority_epoch, "authority_epoch"),
        (receipt.signing_key_id, expected.signing_key_id, "signing_key_id"),
    )
    for actual, wanted, name in bindings:
        if actual != wanted:
            raise ReceiptVerificationError(f"receipt_{name}_mismatch")
    if receipt.root_epoch < expected.minimum_root_epoch:
        raise ReceiptVerificationError("receipt_root_epoch_stale")
    if receipt.result_code != "committed":
        raise ReceiptVerificationError("receipt_result_not_committed")
    if receipt.root_commit_sequence < expected.minimum_root_commit_sequence:
        raise ReceiptVerificationError("receipt_commit_sequence_stale")


def digest_request(payload: bytes) -> str:
    """Small helper for test fixtures; callers must canonicalize payload first."""
    return hashlib.sha256(payload).hexdigest()
