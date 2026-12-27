"""Focused contract tests for bounded snapshot pagination research probe."""
import hashlib
import hmac
import json

import pytest

from benchmarks.prototype_bounded_document_snapshot import (
    MAX_SNAPSHOT_ID_BYTES,
    create_snapshot,
    read_snapshot_page,
)

KEY = b"research-only-test-key-material-32-bytes!!"


def make_snapshot(ids=("d1", "d2", "d3", "d4")):
    return create_snapshot(
        ids,
        workspace_id="w1",
        principal_id="p1",
        filter_fingerprint="type=pdf",
        now=100,
        snapshot_id="snapshot-1",
    )


def read(manifest, visible, **kwargs):
    return read_snapshot_page(
        manifest,
        workspace_id="w1",
        principal_id="p1",
        filter_fingerprint="type=pdf",
        now=101,
        currently_visible_ids=set(visible),
        key=KEY,
        page_size=2,
        **kwargs,
    )


def _signed_cursor(manifest, offset):
    payload = json.dumps(
        {
            "exp": manifest.expires_at,
            "membership": manifest.membership_digest,
            "offset": offset,
            "scope": manifest.filter_digest,
            "sid": manifest.snapshot_id,
            "v": 1,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(KEY, payload, hashlib.sha256).hexdigest()
    return payload.hex() + "." + signature


def test_snapshot_membership_ignores_new_rows_after_creation():
    manifest = make_snapshot()
    first, cursor = read(manifest, {"d1", "d2", "d3", "d4", "new"})
    second, next_cursor = read(manifest, {"d1", "d2", "d3", "d4", "new"}, cursor=cursor)
    assert first == ["d1", "d2"]
    assert second == ["d3", "d4"]
    assert next_cursor is None


def test_visibility_revocation_is_rechecked_on_each_page():
    manifest = make_snapshot()
    first, cursor = read(manifest, {"d1", "d2", "d3", "d4"})
    second, _ = read(manifest, {"d1", "d2", "d4"}, cursor=cursor)
    assert first == ["d1", "d2"]
    assert second == ["d4"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"workspace_id": "w2"},
        {"principal_id": "p2"},
        {"filter_fingerprint": "type=docx"},
    ],
)
def test_snapshot_cannot_be_replayed_across_scope(overrides):
    manifest = make_snapshot()
    args = {
        "workspace_id": "w1",
        "principal_id": "p1",
        "filter_fingerprint": "type=pdf",
        "now": 101,
        "currently_visible_ids": {"d1", "d2"},
        "key": KEY,
        "page_size": 2,
    }
    args.update(overrides)
    with pytest.raises(ValueError, match="snapshot_scope_mismatch"):
        read_snapshot_page(manifest, **args)


def test_cursor_tampering_and_expiry_fail_closed():
    manifest = make_snapshot()
    _, cursor = read(manifest, {"d1", "d2", "d3", "d4"})
    assert cursor is not None
    replacement = "0" if cursor[-1] != "0" else "1"
    with pytest.raises(ValueError, match="invalid_cursor_signature"):
        read(manifest, {"d1", "d2", "d3", "d4"}, cursor=cursor[:-1] + replacement)
    with pytest.raises(ValueError, match="snapshot_expired"):
        read_snapshot_page(
            manifest,
            workspace_id="w1",
            principal_id="p1",
            filter_fingerprint="type=pdf",
            now=manifest.expires_at,
            currently_visible_ids={"d1", "d2", "d3", "d4"},
            key=KEY,
        )


@pytest.mark.parametrize(
    ("offset", "reason"),
    [
        (True, "invalid_cursor"),
        (-1, "invalid_cursor"),
        (5, "cursor_out_of_range"),
    ],
)
def test_authenticated_cursor_rejects_invalid_offsets(offset, reason):
    manifest = make_snapshot()
    cursor = _signed_cursor(manifest, offset)
    with pytest.raises(ValueError, match=reason):
        read(manifest, {"d1", "d2", "d3", "d4"}, cursor=cursor)


def test_cursor_cannot_be_replayed_against_different_membership_with_same_snapshot_id():
    original = make_snapshot(("d1", "d2", "d3", "d4"))
    replacement = make_snapshot(("x1", "x2", "x3", "x4"))
    _, cursor = read(original, {"d1", "d2", "d3", "d4"})
    assert cursor is not None

    with pytest.raises(ValueError, match="cursor_snapshot_mismatch"):
        read(replacement, {"x1", "x2", "x3", "x4"}, cursor=cursor)


def test_authenticated_cursor_at_exact_end_is_a_valid_empty_terminal_page():
    manifest = make_snapshot()
    cursor = _signed_cursor(manifest, len(manifest.resource_ids))
    items, next_cursor = read(manifest, {"d1", "d2", "d3", "d4"}, cursor=cursor)
    assert items == []
    assert next_cursor is None


def test_snapshot_creation_rejects_duplicate_and_oversized_membership():
    with pytest.raises(ValueError, match="duplicate_resource_id"):
        make_snapshot(("d1", "d1"))
    with pytest.raises(ValueError, match="snapshot_row_limit"):
        make_snapshot(tuple(f"d{i}" for i in range(10_001)))


def test_manifest_identifier_utf8_payload_has_independent_byte_cap():
    # The row-count limit alone permits several MiB of multibyte identifiers.
    ids = tuple(f"{index:04d}" + "😀" * 252 for index in range(1_100))
    with pytest.raises(ValueError, match="snapshot_id_bytes_limit"):
        make_snapshot(ids)

    # A short ASCII manifest remains well below the byte cap.
    manifest = make_snapshot(tuple(f"doc-{index}" for index in range(10_000)))
    assert sum(len(item.encode("utf-8")) for item in manifest.resource_ids) < MAX_SNAPSHOT_ID_BYTES


def test_bool_is_not_accepted_as_page_size_or_ttl():
    manifest = make_snapshot()
    with pytest.raises(ValueError, match="invalid_page_size"):
        read_snapshot_page(
            manifest,
            workspace_id="w1",
            principal_id="p1",
            filter_fingerprint="type=pdf",
            now=101,
            currently_visible_ids={"d1"},
            key=KEY,
            page_size=True,
        )
    with pytest.raises(ValueError, match="invalid_ttl"):
        create_snapshot(
            ["d1"],
            workspace_id="w1",
            principal_id="p1",
            filter_fingerprint="type=pdf",
            now=100,
            ttl_seconds=True,
        )


def test_empty_page_with_cursor_must_continue_to_later_visible_members():
    manifest = make_snapshot(("d1", "d2", "d3", "d4", "d5"))
    visible_ids = {"d3", "d4", "d5"}

    first, cursor = read(manifest, visible_ids)
    assert first == []
    assert cursor is not None

    # The client contract is cursor-driven, not item-count-driven.
    second, next_cursor = read(manifest, visible_ids, cursor=cursor)
    assert second == ["d3", "d4"]
    assert next_cursor is not None

    third, final_cursor = read(manifest, visible_ids, cursor=next_cursor)
    assert third == ["d5"]
    assert final_cursor is None


def test_cursor_with_non_ascii_signature_is_rejected_as_invalid():
    manifest = make_snapshot()
    _, cursor = read(manifest, {"d1", "d2", "d3", "d4"})
    assert cursor is not None
    body, _ = cursor.rsplit(".", 1)
    malformed = body + "." + "é" * 32
    with pytest.raises(ValueError, match="invalid_cursor"):
        read(manifest, {"d1", "d2", "d3", "d4"}, cursor=malformed)

@pytest.mark.parametrize(
    ("resource_ids", "overrides", "field"),
    [
        (("\\ud800",), {}, "resource_id"),
        (("d1",), {"workspace_id": "\\ud800"}, "workspace"),
        (("d1",), {"principal_id": "\\ud800"}, "principal"),
        (("d1",), {"filter_fingerprint": "\\ud800"}, "filter"),
        (("d1",), {"snapshot_id": "\\ud800"}, "snapshot_id"),
    ],
)
def test_unpaired_surrogates_are_normalized_to_field_validation_errors(
    resource_ids, overrides, field
):
    arguments = {
        "workspace_id": "w1",
        "principal_id": "p1",
        "filter_fingerprint": "type=pdf",
        "now": 100,
    }
    arguments.update(overrides)
    with pytest.raises(ValueError, match=f"invalid_{field}"):
        create_snapshot(resource_ids, **arguments)
