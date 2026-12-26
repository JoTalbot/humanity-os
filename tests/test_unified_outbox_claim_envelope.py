import runpy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

_PROBE = runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_unified_outbox_claim_envelope.py"
    )
)
ClaimEnvelope = _PROBE["ClaimEnvelope"]
claim = _PROBE["claim"]
initialize = _PROBE["initialize"]


def envelope(**changes: object) -> ClaimEnvelope:
    values: dict[str, object] = {
        "event_id": "evt-1",
        "attempt_id": "attempt-1",
        "operation_id": "op-1",
        "operation_version": 1,
        "workspace_id": "ws-1",
        "payload_sha256": "a" * 64,
        "authorization_revision": "auth-r1",
        "claim_token_digest": "b" * 64,
    }
    values.update(changes)
    return ClaimEnvelope(**values)  # type: ignore[arg-type]


def race(database: Path, workers: int, build) -> list[str]:
    barrier = Barrier(workers)

    def deliver(index: int) -> str:
        barrier.wait()
        return claim(database, build(index))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(deliver, range(workers)))


def counts(database: Path) -> tuple[int, int]:
    with sqlite3.connect(database) as connection:
        return (
            connection.execute("SELECT COUNT(*) FROM claim_events").fetchone()[0],
            connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0],
        )


def test_exact_concurrent_redelivery_is_idempotent(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    results = race(database, 12, lambda _: envelope())
    assert results.count("accepted") == 1
    assert results.count("idempotent") == 11


def test_every_immutable_field_is_bound_to_event_identity(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    assert claim(database, envelope()) == "accepted"
    mutations = (
        {"attempt_id": "attempt-2"},
        {"operation_id": "op-2"},
        {"operation_version": 2},
        {"workspace_id": "ws-2"},
        {"payload_sha256": "c" * 64},
        {"authorization_revision": "auth-r2"},
        {"claim_token_digest": "d" * 64},
    )
    for mutation in mutations:
        assert claim(database, envelope(**mutation)) == "event_equivocation"


def test_attempt_cannot_be_rebound_to_another_event(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    assert claim(database, envelope()) == "accepted"
    assert claim(database, envelope(event_id="evt-2")) == "attempt_already_bound"


def test_denied_first_delivery_does_not_reserve_identity(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    assert claim(database, envelope(), authorized=False) == "not_authorized"
    assert counts(database) == (0, 0)
    assert claim(database, envelope()) == "accepted"


def test_version_requires_javascript_safe_positive_integer(tmp_path: Path) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    maximum = (1 << 53) - 1
    assert claim(database, envelope(operation_version=maximum)) == "accepted"
    assert claim(database, envelope(event_id="evt-2", attempt_id="attempt-2",
                                   operation_version=maximum + 1)) == "malformed"
    assert claim(database, envelope(event_id="evt-3", attempt_id="attempt-3",
                                   operation_version=True)) == "malformed"
    assert claim(database, envelope(event_id="evt-4", attempt_id="attempt-4",
                                   operation_version=1.0)) == "malformed"
    assert claim(database, envelope(event_id="evt-5", attempt_id="attempt-5",
                                   operation_version=0)) == "malformed"
    assert counts(database) == (1, 1)


def test_malformed_digest_and_lone_surrogates_fail_without_mutation(
    tmp_path: Path,
) -> None:
    database = tmp_path / "claims.sqlite"
    initialize(database)
    invalid = (
        envelope(payload_sha256="A" * 64),
        envelope(claim_token_digest="g" * 64),
        envelope(event_id="bad-\ud800"),
        envelope(authorization_revision="bad-\ud800"),
    )
    for item in invalid:
        assert claim(database, item) == "malformed"
    assert counts(database) == (0, 0)
