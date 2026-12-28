"""Crash/retry acceptance tests for the research-only SQLite witness probe."""
import sqlite3

import pytest

from research_prototypes.quota_witness_sqlite_probe import (
    advance,
    initialize,
    register_epoch,
)


def _open(path):
    connection = sqlite3.connect(path)
    initialize(connection)
    return connection


def test_epoch_registration_retry_after_lost_ack_is_idempotent(tmp_path):
    path = tmp_path / "witness.sqlite"
    connection = _open(path)
    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    connection.close()  # Simulate process restart after commit, before client ack.

    restarted = _open(path)
    assert register_epoch(restarted, "election-8", 8) == "epoch_already_registered"
    assert restarted.execute(
        "SELECT fencing_epoch FROM witness_state"
    ).fetchone() == (8,)
    assert register_epoch(
        restarted, "election-8", 9
    ) == "fail_closed_registration_id_conflict"
    restarted.close()


def test_uncommitted_epoch_registration_rolls_back_on_restart(tmp_path):
    path = tmp_path / "witness.sqlite"
    connection = _open(path)
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        "UPDATE witness_state SET fencing_epoch = 8 WHERE singleton = 1"
    )
    connection.execute(
        "INSERT INTO epoch_registrations VALUES ('election-8', 8)"
    )
    connection.close()  # Closing with an open transaction discards both writes.

    restarted = _open(path)
    assert restarted.execute(
        "SELECT fencing_epoch FROM witness_state"
    ).fetchone() == (0,)
    assert restarted.execute(
        "SELECT COUNT(*) FROM epoch_registrations"
    ).fetchone() == (0,)
    restarted.close()


def test_operation_retry_after_lost_ack_is_idempotent(tmp_path):
    path = tmp_path / "witness.sqlite"
    connection = _open(path)
    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    request = dict(
        operation_id="publish-1",
        expected_revision=0,
        expected_digest="0" * 64,
        target_revision=1,
        target_digest="a" * 64,
        fencing_epoch=8,
    )
    assert advance(connection, **request) == "witness_advanced"
    connection.close()  # Durable commit happened; response is treated as lost.

    restarted = _open(path)
    assert advance(restarted, **request) == "witness_already_committed"
    assert restarted.execute(
        "SELECT revision, digest, fencing_epoch FROM witness_state"
    ).fetchone() == (1, "a" * 64, 8)
    altered = {**request, "target_digest": "b" * 64}
    assert advance(
        restarted, **altered
    ) == "fail_closed_operation_id_conflict"
    restarted.close()


def test_stale_leader_cannot_advance_after_epoch_commit(tmp_path):
    connection = _open(tmp_path / "witness.sqlite")
    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    result = advance(
        connection,
        operation_id="old-leader-op",
        expected_revision=0,
        expected_digest="0" * 64,
        target_revision=1,
        target_digest="a" * 64,
        fencing_epoch=7,
    )
    assert result == "fail_closed_stale_or_unregistered_fencing_epoch"
    assert connection.execute(
        "SELECT revision FROM witness_state"
    ).fetchone() == (0,)
    connection.close()


def test_operation_record_and_head_roll_back_together_on_transaction_failure(
    tmp_path,
):
    connection = _open(tmp_path / "witness.sqlite")
    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    connection.execute(
        "CREATE TRIGGER reject_operation BEFORE INSERT ON witness_operations "
        "BEGIN SELECT RAISE(ABORT, 'injected storage failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="injected storage failure"):
        advance(
            connection,
            operation_id="publish-1",
            expected_revision=0,
            expected_digest="0" * 64,
            target_revision=1,
            target_digest="a" * 64,
            fencing_epoch=8,
        )
    assert connection.execute(
        "SELECT revision, digest FROM witness_state"
    ).fetchone() == (0, "0" * 64)
    assert connection.execute(
        "SELECT COUNT(*) FROM witness_operations"
    ).fetchone() == (0,)
    connection.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"operation_id": "", "expected_revision": 0, "expected_digest": "0" * 64, "target_revision": 1,
         "target_digest": "a" * 64, "fencing_epoch": 8},
        {"operation_id": "op", "expected_revision": True, "expected_digest": "0" * 64, "target_revision": 2,
         "target_digest": "a" * 64, "fencing_epoch": 8},
        {"operation_id": "op", "expected_revision": -1, "expected_digest": "0" * 64, "target_revision": 0,
         "target_digest": "a" * 64, "fencing_epoch": 8},
        {"operation_id": "op", "expected_revision": 0, "expected_digest": "0" * 64, "target_revision": 1,
         "target_digest": "g" * 64, "fencing_epoch": 8},
        {"operation_id": "op", "expected_revision": 0, "expected_digest": "0" * 64, "target_revision": 1,
         "target_digest": None, "fencing_epoch": 8},
        {"operation_id": "op", "expected_revision": 0, "expected_digest": "0" * 64, "target_revision": 1,
         "target_digest": "a" * 64, "fencing_epoch": True},
        {"operation_id": "op", "expected_revision": 0, "expected_digest": "bad", "target_revision": 1,
         "target_digest": "a" * 64, "fencing_epoch": 8},
    ],
)
def test_invalid_operation_input_fails_before_opening_transaction(tmp_path, kwargs):
    connection = _open(tmp_path / "witness.sqlite")
    with pytest.raises(ValueError, match="invalid witness operation"):
        advance(connection, **kwargs)
    assert not connection.in_transaction
    assert connection.execute(
        "SELECT revision FROM witness_state"
    ).fetchone() == (0,)
    connection.close()


@pytest.mark.parametrize(
    ("registration_id", "epoch"),
    [
        ("", 8),
        (None, 8),
        ("election-8", True),
        ("election-8", -1),
    ],
)
def test_invalid_epoch_registration_fails_before_opening_transaction(
    tmp_path, registration_id, epoch
):
    connection = _open(tmp_path / "witness.sqlite")
    with pytest.raises(ValueError, match="invalid epoch registration"):
        register_epoch(connection, registration_id, epoch)
    assert not connection.in_transaction
    assert connection.execute(
        "SELECT fencing_epoch FROM witness_state"
    ).fetchone() == (0,)
    connection.close()


def test_independent_connections_serialize_competing_witness_cas(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "witness.sqlite"
    setup = _open(path)
    assert register_epoch(setup, "election-8", 8) == "fencing_epoch_registered"
    setup.close()

    barrier = Barrier(2)

    def publish(operation_id, digest):
        connection = sqlite3.connect(path, timeout=5)
        barrier.wait()
        try:
            return advance(
                connection,
                operation_id=operation_id,
                expected_revision=0,
                expected_digest="0" * 64,
                target_revision=1,
                target_digest=digest * 64,
                fencing_epoch=8,
            )
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda item: publish(*item),
                [("leader-a", "a"), ("leader-b", "b")],
            )
        )

    assert sorted(results) == [
        "fail_closed_stale_predecessor",
        "witness_advanced",
    ]
    check = _open(path)
    assert check.execute(
        "SELECT revision FROM witness_state"
    ).fetchone() == (1,)
    assert check.execute(
        "SELECT COUNT(*) FROM witness_operations"
    ).fetchone() == (1,)
    check.close()


def test_database_image_rollback_replays_old_fencing_epoch(tmp_path):
    import shutil

    path = tmp_path / "witness.sqlite"
    backup_path = tmp_path / "witness-backup.sqlite"
    connection = _open(path)
    assert register_epoch(connection, "election-7", 7) == "fencing_epoch_registered"

    # Capture a consistent old image while epoch 7 is still current.
    backup = sqlite3.connect(backup_path)
    connection.backup(backup)
    backup.close()

    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    connection.close()

    # Restore the entire witness database from the same rollback domain.
    shutil.copyfile(backup_path, path)
    restored = _open(path)
    assert restored.execute(
        "SELECT fencing_epoch FROM witness_state"
    ).fetchone() == (7,)

    # Negative control: the restored local state cannot know epoch 8 existed.
    assert advance(
        restored,
        operation_id="replayed-old-leader",
        expected_revision=0,
        expected_digest="0" * 64,
        target_revision=1,
        target_digest="c" * 64,
        fencing_epoch=7,
    ) == "witness_advanced"
    assert restored.execute(
        "SELECT revision, fencing_epoch FROM witness_state"
    ).fetchone() == (1, 7)
    restored.close()


def test_probe_sets_explicit_sqlite_durability_pragmas(tmp_path):
    connection = _open(tmp_path / "witness.sqlite")
    assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert connection.execute("PRAGMA synchronous").fetchone() == (2,)
    connection.close()


def test_same_revision_digest_mismatch_fails_closed(tmp_path):
    connection = _open(tmp_path / "witness.sqlite")
    assert register_epoch(connection, "election-8", 8) == "fencing_epoch_registered"
    # Simulate a same-revision fork/corruption in the persisted predecessor.
    connection.execute(
        "UPDATE witness_state SET digest = ? WHERE singleton = 1", ("f" * 64,)
    )
    connection.commit()
    result = advance(
        connection,
        operation_id="forked-predecessor",
        expected_revision=0,
        expected_digest="0" * 64,
        target_revision=1,
        target_digest="a" * 64,
        fencing_epoch=8,
    )
    assert result == "fail_closed_stale_predecessor"
    assert connection.execute(
        "SELECT revision, digest FROM witness_state"
    ).fetchone() == (0, "f" * 64)
    assert connection.execute(
        "SELECT COUNT(*) FROM witness_operations"
    ).fetchone() == (0,)
    connection.close()
