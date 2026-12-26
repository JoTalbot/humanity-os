from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from benchmarks.probe_outbox_claim_transaction_atomicity import ClaimEnvelope, claim, initialize


def envelope(event_id: str = "evt-1", attempt_id: str = "attempt-1", digest: str = "a" * 64) -> ClaimEnvelope:
    return ClaimEnvelope(event_id, attempt_id, "op-1", "ws-1", digest)


def race(database: Path, workers: int, build) -> list[str]:
    barrier = Barrier(workers)
    def deliver(index: int) -> str:
        barrier.wait()
        return claim(database, build(index))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(deliver, range(workers)))


def test_exact_concurrent_redelivery_has_one_acceptance(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    results = race(database, 16, lambda _: envelope())
    assert results.count("accepted") == 1
    assert results.count("idempotent") == 15


def test_conflicting_event_id_race_has_one_winner(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    results = race(database, 12, lambda i: envelope(digest=str(i) * 64))
    assert results.count("accepted") == 1
    assert results.count("event_equivocation") == 11


def test_attempt_id_cannot_be_rebound_concurrently(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    results = race(database, 10, lambda i: envelope(event_id=f"evt-{i}"))
    assert results.count("accepted") == 1
    assert results.count("attempt_already_bound") == 9


def test_denied_delivery_does_not_reserve_identity(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    assert claim(database, envelope(), authorized=False) == "not_authorized"
    assert claim(database, envelope()) == "accepted"


def test_identity_survives_connection_reopen(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    original = envelope()
    assert claim(database, original) == "accepted"
    assert claim(database, original) == "idempotent"
    assert claim(database, envelope(digest="b" * 64)) == "event_equivocation"
    assert claim(database, envelope(event_id="evt-2")) == "attempt_already_bound"

 
def test_noncanonical_or_malformed_payload_digests_fail_closed(tmp_path: Path) -> None:
    import sqlite3

    database = tmp_path / "claims.sqlite"
    initialize(database)
    for digest in ("A" * 64, "g" * 64, "a" * 63, "a" * 65, "not-a-digest"):
        assert claim(database, envelope(digest=digest)) == "malformed"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0


def test_lone_surrogates_in_all_envelope_strings_fail_before_fingerprint(
    tmp_path: Path,
) -> None:
    import sqlite3

    database = tmp_path / "claims.sqlite"
    initialize(database)
    malformed = (
        ClaimEnvelope("\ud800", "attempt-1", "op-1", "ws-1", "a" * 64),
        ClaimEnvelope("evt-1", "\ud800", "op-1", "ws-1", "a" * 64),
        ClaimEnvelope("evt-1", "attempt-1", "\ud800", "ws-1", "a" * 64),
        ClaimEnvelope("evt-1", "attempt-1", "op-1", "\ud800", "a" * 64),
        ClaimEnvelope("evt-1", "attempt-1", "op-1", "ws-1", "\ud800" + "a" * 63),
    )
    for event in malformed:
        assert claim(database, event) == "malformed"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0
