from __future__ import annotations

import multiprocessing
import os
import pathlib
import runpy
import signal
import tempfile
import time
from queue import Empty

import pytest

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
    def stalled_contender(database, action, start, results):
        start.wait()
        time.sleep(5)

    try:
        PROBE["run_contention"](
            rounds=1, result_timeout=0.1, contender=stalled_contender
        )
    except Empty:
        pass
    else:
        raise AssertionError("stalled contender did not trigger result timeout")

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before


def test_worker_exit_failure_reaps_every_started_child():
    before = {child.pid for child in multiprocessing.active_children()}
    def stalled_after_result(database, action, start, results):
        start.wait()
        results.send((action, True))
        time.sleep(5)

    try:
        PROBE["run_contention"](
            rounds=1, result_timeout=0.1, contender=stalled_after_result
        )
    except RuntimeError as error:
        assert "did not exit" in str(error)
    else:
        raise AssertionError("stalled worker did not trigger exit failure")

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM signal semantics are POSIX-specific")
def test_sigterm_ignoring_workers_are_killed_and_reaped():
    before = {child.pid for child in multiprocessing.active_children()}
    def ignore_terminate(database, action, start, results):
        start.wait()
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        results.send((action, "ready"))
        time.sleep(30)

    with pytest.raises(RuntimeError, match="did not exit"):
        PROBE["run_contention"](
            rounds=1, result_timeout=0.1, contender=ignore_terminate
        )

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before


class _CleanupConnection:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def _cleanup_pipe_pairs():
    return [(_CleanupConnection(), _CleanupConnection()) for _ in range(2)]


class _CleanupWorker:
    def __init__(
        self, pid, *, terminate_error=False, join_error=False, join_error_dead=False
    ):
        self.pid = pid
        self.alive = True
        self.terminate_error = terminate_error
        self.join_error = join_error
        self.join_error_dead = join_error_dead
        self.terminate_calls = 0
        self.kill_calls = 0
        self.join_calls = 0

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminate_calls += 1
        if self.terminate_error:
            raise OSError("simulated TERM failure")
        if not self.join_error:
            self.alive = False

    def kill(self):
        self.kill_calls += 1
        self.alive = False

    def join(self, timeout=None):
        self.join_calls += 1
        assert timeout is not None and timeout < 2
        if self.join_error and self.join_calls == 1:
            if self.join_error_dead:
                self.alive = False
            raise OSError("simulated join failure")


def test_cleanup_failure_for_one_worker_does_not_skip_siblings():
    first = _CleanupWorker(101, terminate_error=True)
    second = _CleanupWorker(102)
    result_pipes = _cleanup_pipe_pairs()

    with pytest.raises(RuntimeError, match="cleanup had"):
        PROBE["_cleanup_processes"]([first, second], result_pipes)

    assert first.terminate_calls == 1
    assert first.kill_calls == 1
    assert not first.alive
    assert second.terminate_calls == 1
    assert second.kill_calls == 0
    assert not second.alive
    assert first.join_calls == 2
    assert second.join_calls == 1
    assert all(connection.closed for pair in result_pipes for connection in pair)


def test_cleanup_escalates_after_join_error_and_closes_pipe_endpoints():
    first = _CleanupWorker(201, join_error=True)
    second = _CleanupWorker(202)
    result_pipes = _cleanup_pipe_pairs()

    with pytest.raises(RuntimeError, match="cleanup had"):
        PROBE["_cleanup_processes"]([first, second], result_pipes)

    assert first.kill_calls == 1
    assert not first.alive
    assert second.terminate_calls == 1
    assert not second.alive
    assert all(connection.closed for pair in result_pipes for connection in pair)


def test_cleanup_retries_reap_after_join_error_on_already_dead_worker():
    first = _CleanupWorker(301, join_error=True, join_error_dead=True)
    second = _CleanupWorker(302)
    result_pipes = _cleanup_pipe_pairs()

    with pytest.raises(RuntimeError, match="cleanup had"):
        PROBE["_cleanup_processes"]([first, second], result_pipes)

    assert not first.alive
    assert first.kill_calls == 0
    assert first.join_calls == 2
    assert second.terminate_calls == 1
    assert not second.alive
    assert all(connection.closed for pair in result_pipes for connection in pair)
