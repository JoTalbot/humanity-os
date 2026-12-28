"""Two-store crash probe for SQLite checkpoint and external-anchor ordering.

Research-only: two local SQLite files stand in for independently committed
trust domains. This does not emulate a network service or prove distributed
atomicity.
"""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys

import pytest

_WORKER = """
import os
import sqlite3
import sys

local_path, authority_path, boundary = sys.argv[1:]
local = sqlite3.connect(local_path, timeout=5)
authority = sqlite3.connect(authority_path, timeout=5)

def prepare_local():
    local.execute("BEGIN IMMEDIATE")
    local.execute(
        "UPDATE checkpoint SET sequence = 10, cursor = 'cursor-10', "
        "operation_id = 'publish-10'"
    )
    local.commit()

def advance_authority():
    authority.execute("BEGIN IMMEDIATE")
    authority.execute(
        "UPDATE anchor SET sequence = 10, digest = ?, receipt = ?",
        ("a" * 64, "publish-10"),
    )
    authority.commit()

if boundary == "before_prepare":
    os._exit(71)
if boundary == "after_prepare":
    prepare_local()
    os._exit(71)
if boundary == "after_cas":
    prepare_local()
    advance_authority()
    # Simulate process death after durable CAS but before its response is seen.
    os._exit(71)
if boundary == "authority_first":
    # Negative control: unsafe ordering advances the trust anchor first.
    advance_authority()
    os._exit(71)
if boundary == "rollback_after_cas":
    prepare_local()
    advance_authority()
    # Model restoring an older local backup after the authority has advanced.
    local.execute(
        "UPDATE checkpoint SET sequence = 0, cursor = 'cursor-0', "
        "operation_id = NULL"
    )
    local.commit()
    os._exit(71)
raise AssertionError(boundary)
"""


def _initialize(local_path, authority_path):
    with sqlite3.connect(local_path) as connection:
        connection.execute(
            "CREATE TABLE checkpoint "
            "(sequence INTEGER, cursor TEXT, operation_id TEXT)"
        )
        connection.execute(
            "INSERT INTO checkpoint VALUES (0, 'cursor-0', NULL)"
        )
    with sqlite3.connect(authority_path) as connection:
        connection.execute(
            "CREATE TABLE anchor (sequence INTEGER, digest TEXT, receipt TEXT)"
        )
        connection.execute(
            "INSERT INTO anchor VALUES (0, ?, NULL)", ("0" * 64,)
        )


def _read_state(local_path, authority_path):
    with sqlite3.connect(local_path) as connection:
        local = connection.execute(
            "SELECT sequence, cursor, operation_id FROM checkpoint"
        ).fetchone()
    with sqlite3.connect(authority_path) as connection:
        authority = connection.execute(
            "SELECT sequence, digest, receipt FROM anchor"
        ).fetchone()
    return local, authority


def _classify_recovery(local, authority):
    if local[0] == 0 and authority[0] == 0:
        return "retry_page_verification"
    if local[0] > authority[0] and local[2]:
        return "retry_same_anchor_cas"
    if (
        local[0] == authority[0]
        and authority[0] > 0
        and local[2] == authority[2]
        and authority[2]
    ):
        return "verify_receipt_and_complete"
    if authority[0] > local[0]:
        return "fail_closed_anchor_ahead"
    return "fail_closed_conflict"


@pytest.mark.parametrize(
    ("boundary", "expected_local", "expected_authority", "recovery"),
    [
        (
            "before_prepare",
            (0, "cursor-0", None),
            (0, "0" * 64, None),
            "retry_page_verification",
        ),
        (
            "after_prepare",
            (10, "cursor-10", "publish-10"),
            (0, "0" * 64, None),
            "retry_same_anchor_cas",
        ),
        (
            "after_cas",
            (10, "cursor-10", "publish-10"),
            (10, "a" * 64, "publish-10"),
            "verify_receipt_and_complete",
        ),
        (
            "authority_first",
            (0, "cursor-0", None),
            (10, "a" * 64, "publish-10"),
            "fail_closed_anchor_ahead",
        ),
        (
            "rollback_after_cas",
            (0, "cursor-0", None),
            (10, "a" * 64, "publish-10"),
            "fail_closed_anchor_ahead",
        ),
    ],
)
def test_two_store_crash_boundaries_are_not_atomic(
    tmp_path, boundary, expected_local, expected_authority, recovery
):
    local_path = tmp_path / f"{boundary}-local.sqlite"
    authority_path = tmp_path / f"{boundary}-authority.sqlite"
    _initialize(local_path, authority_path)

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _WORKER,
            str(local_path),
            str(authority_path),
            boundary,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 71, result.stderr

    local, authority = _read_state(local_path, authority_path)
    assert local == expected_local
    assert authority == expected_authority
    assert _classify_recovery(local, authority) == recovery



def test_rollback_of_both_local_and_authority_backups_is_undetectable(tmp_path):
    """Negative control: a rollbackable 'external' anchor is not a trust root."""
    local_path = tmp_path / "local.sqlite"
    authority_path = tmp_path / "authority.sqlite"
    local_genesis = tmp_path / "local-genesis.sqlite"
    authority_genesis = tmp_path / "authority-genesis.sqlite"
    _initialize(local_path, authority_path)
    shutil.copy2(local_path, local_genesis)
    shutil.copy2(authority_path, authority_genesis)

    # Publish a valid-looking later checkpoint and anchor in separate stores.
    with sqlite3.connect(local_path) as connection:
        connection.execute(
            "UPDATE checkpoint SET sequence = 10, cursor = 'cursor-10', "
            "operation_id = 'publish-10'"
        )
    with sqlite3.connect(authority_path) as connection:
        connection.execute(
            "UPDATE anchor SET sequence = 10, digest = ?, receipt = ?",
            ("a" * 64, "publish-10"),
        )

    # Disaster recovery restores both stores from mutually consistent,
    # older backups. The local planner receives no evidence of the lost tip.
    shutil.copy2(local_genesis, local_path)
    shutil.copy2(authority_genesis, authority_path)

    local, authority = _read_state(local_path, authority_path)
    assert local == (0, "cursor-0", None)
    assert authority == (0, "0" * 64, None)
    # This is expected for the model, but proves the authority itself must
    # provide rollback-resistant monotonicity outside these two backup sets.
    assert _classify_recovery(local, authority) == "retry_page_verification"
