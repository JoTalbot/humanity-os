from __future__ import annotations

import multiprocessing
import pathlib
import runpy
import tempfile
import time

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


def test_result_timeout_reaps_every_started_child():
    before = {child.pid for child in multiprocessing.active_children()}
    original_contender = PROBE["_contender"]

    def stalled_contender(database, action, start, results):
        start.wait()
        time.sleep(5)

    PROBE["_contender"] = stalled_contender
    try:
        try:
            PROBE["run_contention"](rounds=1, result_timeout=0.1)
        except Exception as error:
            assert error.__class__.__name__ == "Empty"
        else:
            raise AssertionError("stalled contender did not trigger result timeout")
    finally:
        PROBE["_contender"] = original_contender

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before
