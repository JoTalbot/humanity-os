from __future__ import annotations

import pathlib
import runpy
import tempfile

PROBE = runpy.run_path(
    str(pathlib.Path(__file__).parents[1] / "benchmarks" / "probe_outbox_sqlite_linearization.py")
)


def test_sqlite_probe_covers_both_serialized_orders():
    traces = PROBE["run_probe"]()
    assert len(traces) == 2
    assert "revoke -> claim" in traces[0]
    assert "claim -> revoke" in traces[1]


def test_process_race_preserves_linearization_invariant():
    result = PROBE["run_contention"](rounds=3)
    assert result["rounds"] == 3
    assert result["claim_wins"] + result["revoke_wins"] == 3


def test_repeated_revocation_is_idempotent():
    with tempfile.TemporaryDirectory(prefix="outbox-repeat-revoke-") as directory:
        database = pathlib.Path(directory) / "repeat.sqlite"
        PROBE["initialize"](database)
        PROBE["revoke"](database)
        first = PROBE["snapshot"](database)
        PROBE["revoke"](database)
        second = PROBE["snapshot"](database)
    assert second == first
    assert second["revocation_seq"] == 1
    assert second["events"] == ["revoked"]


def test_repeated_revocation_after_claim_is_idempotent():
    with tempfile.TemporaryDirectory(prefix="outbox-claimed-revoke-") as directory:
        database = pathlib.Path(directory) / "claimed.sqlite"
        PROBE["initialize"](database)
        assert PROBE["claim"](database) is True
        PROBE["revoke"](database)
        first = PROBE["snapshot"](database)
        assert first["state"] == "unknown"
        PROBE["revoke"](database)
        second = PROBE["snapshot"](database)
    assert second == first
    assert second["revocation_seq"] == 1
    assert sorted(second["events"]) == ["claimed", "revoked"]
