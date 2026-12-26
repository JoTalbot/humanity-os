"""Deterministic model-based conservation checks for TTL-bucket admission."""

import random
import sqlite3

from benchmarks.prototype_sqlite_expiry_bucket_admission import (
    BucketLimits,
    SQLiteExpiryBucketAdmission,
)


def test_randomized_lifecycle_preserves_reservation_bucket_conservation(tmp_path):
    database = tmp_path / "model-conservation.sqlite3"
    limits = BucketLimits(
        global_snapshots=10_000,
        principal_snapshots=10_000,
        global_rows=10_000_000,
        principal_rows=10_000_000,
        global_id_bytes=10_000_000,
        principal_id_bytes=10_000_000,
    )
    store = SQLiteExpiryBucketAdmission(database, limits)
    randomizer = random.Random(0x5A17)
    model = {}
    tokens = []
    now = 1_000

    def purge_model():
        expired = [token for token, item in model.items() if item[3] <= now]
        for token in expired:
            del model[token]

    def assert_conservation():
        expected = {}
        for principal, rows, id_bytes, expires_at in model.values():
            for scope in ("g", "p:" + principal):
                key = (scope, expires_at)
                current = expected.setdefault(key, [0, 0, 0])
                current[0] += 1
                current[1] += rows
                current[2] += id_bytes

        with sqlite3.connect(database) as connection:
            reservation_rows = connection.execute(
                """
                SELECT token, principal_id, rows, id_bytes, expires_at
                FROM snapshot_bucket_reservations
                """
            ).fetchall()
            bucket_rows = connection.execute(
                """
                SELECT scope, expires_at, snapshots, rows, id_bytes
                FROM snapshot_quota_buckets
                """
            ).fetchall()

        actual_reservations = {
            token: (principal, rows, id_bytes, expires_at)
            for token, principal, rows, id_bytes, expires_at in reservation_rows
        }
        assert actual_reservations == model
        actual_buckets = {
            (scope, expires_at): [snapshots, rows, id_bytes]
            for scope, expires_at, snapshots, rows, id_bytes in bucket_rows
        }
        assert actual_buckets == expected

    for step in range(600):
        now = 1_000 + step // 3
        action = randomizer.randrange(3)
        if action == 0 or not tokens:
            principal = randomizer.choice(("alice", "bob", "carol", "dave"))
            rows = randomizer.randrange(0, 50)
            id_bytes = randomizer.randrange(0, 2_000)
            expires_at = now + randomizer.randrange(1, 901)
            reservation = store.reserve(
                principal,
                rows=rows,
                id_bytes=id_bytes,
                now=now,
                expires_at=expires_at,
            )
            model[reservation.token] = (
                principal, rows, id_bytes, expires_at
            )
            tokens.append(reservation.token)
            purge_model()
        elif action == 1:
            token = randomizer.choice(tokens)
            expected_release = token in model
            assert store.release(token) is expected_release
            model.pop(token, None)
        else:
            purge_model()
            store.usage(now=now)

        assert_conservation()

    # Force one final expiry sweep and verify the terminal ledger exactly.
    now += 901
    purge_model()
    assert store.usage(now=now) == {"snapshots": 0, "rows": 0, "id_bytes": 0}
    assert_conservation()
