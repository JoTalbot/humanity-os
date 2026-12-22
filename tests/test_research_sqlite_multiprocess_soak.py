"""Focused checks for the multi-process SQLite research probe."""
from __future__ import annotations

import os
import signal
import pytest

from benchmarks.prototype_sqlite_multiprocess_soak import (
    _start_processes,
    _stop_processes,
    _validate_checkpoint_invariants,
    percentile,
    validate_config,
)


def test_percentile_uses_nearest_rank() -> None:
    assert percentile(list(range(1, 31)), 0.95) == 29
    assert percentile(list(range(1, 31)), 0.99) == 30


@pytest.mark.parametrize(
    "kwargs",
    [
        {"readers": 0},
        {"writers": 9},
        {"operations": 0},
        {"hold_ms": 101},
        {"page_size": 1000},
        {"busy_timeout_ms": 0},
        {"timeout_s": 0},
        {"checkpoint_policy": "INVALID"},
    ],
)
def test_config_rejects_out_of_bounds_values(kwargs) -> None:
    config = {
        "readers": 2,
        "writers": 2,
        "operations": 40,
        "hold_ms": 1.0,
        "page_size": 4096,
        "busy_timeout_ms": 5000,
        "timeout_s": 45.0,
        "checkpoint_policy": "PASSIVE",
    }
    config.update(kwargs)
    with pytest.raises(ValueError):
        validate_config(**config)


def test_worker_results_are_drained_before_coordinator_joins() -> None:
    import queue
    import time

    from benchmarks.prototype_sqlite_multiprocess_soak import _collect_worker_results

    results = queue.Queue()
    expected = [{"worker": "reader-0"}, {"worker": "writer-0"}]
    for item in expected:
        results.put(item)

    collected = _collect_worker_results(results, 2, time.monotonic() + 1)

    assert collected == expected


@pytest.mark.parametrize(
    ("stable", "truncate"),
    [
        (False, (0, 0, 0)),
        (True, (0, 1, 0)),
        (True, (1, 0, 0)),
        (True, (0, 0, 1)),
    ],
)
def test_checkpoint_invariant_rejects_incomplete_result(stable, truncate) -> None:
    with pytest.raises(AssertionError):
        _validate_checkpoint_invariants(stable, truncate)


def test_checkpoint_invariant_accepts_complete_truncate() -> None:
    _validate_checkpoint_invariants(True, (0, 0, 0))


def test_partial_process_start_tracks_and_cleans_started_children() -> None:
    class FakeProcess:
        def __init__(self, name: str, fail_start: bool = False) -> None:
            self.name = name
            self.fail_start = fail_start
            self.started = False
            self.terminated = False
            self.joined = False

        def start(self) -> None:
            if self.fail_start:
                raise OSError("injected second process start failure")
            self.started = True

        def is_alive(self) -> bool:
            return self.started and not self.terminated

        def terminate(self) -> None:
            self.terminated = True

        def join(self, timeout: float) -> None:
            self.joined = True

    first = FakeProcess("worker-0")
    second = FakeProcess("worker-1", fail_start=True)
    started = []

    with pytest.raises(OSError, match="injected second process start failure"):
        _start_processes([first, second], started)

    assert started == [first]
    assert first.is_alive()
    assert not second.started
    _stop_processes(started)
    assert first.terminated
    assert first.joined
    assert not second.joined


def test_repeated_round_summary_keeps_run_level_latency_samples() -> None:
    from benchmarks.prototype_sqlite_multiprocess_soak import _summarize_repeated_rounds
    reports = [
        {
            "reader_latency": {"p50_ms": 1.0, "p95_ms": 2.0, "p99_ms": 3.0},
            "writer_transaction_latency": {
                "p50_ms": 4.0,
                "p95_ms": 5.0,
                "p99_ms": 6.0,
            },
            "reader_operations": 20,
            "writer_commits": 10,
            "busy_errors": 1,
            "final_counter": 10,
        },
        {
            "reader_latency": {"p50_ms": 2.0, "p95_ms": 3.0, "p99_ms": 4.0},
            "writer_transaction_latency": {
                "p50_ms": 5.0,
                "p95_ms": 6.0,
                "p99_ms": 7.0,
            },
            "reader_operations": 22,
            "writer_commits": 10,
            "busy_errors": 0,
            "final_counter": 10,
        },
    ]
    summary = _summarize_repeated_rounds(reports)
    assert summary["rounds"] == 2
    assert summary["reader_round_latency"]["p50_ms"]["count"] == 2
    assert summary["reader_round_latency"]["p50_ms"]["p50_ms"] == 1.5
    assert summary["reader_round_latency"]["p95_ms"]["p50_ms"] == 2.5
    assert summary["total_reader_operations"] == 42
    assert summary["total_writer_commits"] == 20
    assert summary["total_busy_errors"] == 1
    assert summary["final_counters"] == [10, 10]


def test_repeated_round_summary_rejects_empty_input() -> None:
    from benchmarks.prototype_sqlite_multiprocess_soak import _summarize_repeated_rounds
    with pytest.raises(ValueError, match="at least one"):
        _summarize_repeated_rounds([])


def test_process_cleanup_escalates_to_kill_when_terminate_is_insufficient() -> None:
    from benchmarks.prototype_sqlite_multiprocess_soak import _stop_processes

    class StubbornProcess:
        def __init__(self) -> None:
            self.alive = True
            self.terminate_called = False
            self.kill_called = False
            self.join_timeouts = []

        def is_alive(self) -> bool:
            return self.alive

        def terminate(self) -> None:
            self.terminate_called = True

        def kill(self) -> None:
            self.kill_called = True
            self.alive = False

        def join(self, timeout: float) -> None:
            self.join_timeouts.append(timeout)

    process = StubbornProcess()
    _stop_processes([process], terminate_timeout_s=0, kill_timeout_s=0)

    assert process.terminate_called
    assert process.kill_called
    assert not process.alive
    assert len(process.join_timeouts) == 2


def test_process_cleanup_uses_shared_deadlines_for_each_phase(monkeypatch) -> None:
    import benchmarks.prototype_sqlite_multiprocess_soak as probe

    now = 0.0

    def monotonic() -> float:
        return now

    class SlowJoinProcess:
        def __init__(self) -> None:
            self.alive = True
            self.join_timeouts = []

        def is_alive(self) -> bool:
            return self.alive

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            self.alive = False

        def join(self, timeout: float) -> None:
            nonlocal now
            self.join_timeouts.append(timeout)
            now += 0.4

    monkeypatch.setattr(probe.time, "monotonic", monotonic)
    processes = [SlowJoinProcess(), SlowJoinProcess()]

    _stop_processes(processes, terminate_timeout_s=1.0, kill_timeout_s=1.0)

    assert processes[0].join_timeouts == pytest.approx([1.0, 1.0])
    assert processes[1].join_timeouts == pytest.approx([0.6, 0.6])
    assert all(not process.alive for process in processes)


def test_process_cleanup_swallows_cleanup_api_errors() -> None:
    class BrokenProcess:
        def is_alive(self) -> bool:
            raise OSError("injected is_alive failure")

        def join(self, timeout: float) -> None:
            raise RuntimeError("injected join failure")

    # Cleanup is best-effort: its own API errors must not replace the active failure.
    _stop_processes([BrokenProcess()])



def test_process_cleanup_reports_worker_that_survives_kill_deadline() -> None:
    from benchmarks.prototype_sqlite_multiprocess_soak import _stop_processes

    class UnkillableProcess:
        name = "worker-still-alive"

        def __init__(self) -> None:
            self.kill_called = False

        def is_alive(self) -> bool:
            return True

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            self.kill_called = True

        def join(self, timeout: float) -> None:
            pass

    process = UnkillableProcess()
    survivors = _stop_processes([process], terminate_timeout_s=0, kill_timeout_s=0)

    assert process.kill_called
    assert survivors == ["worker-still-alive"]


def test_process_cleanup_reports_unknown_liveness_without_raising() -> None:
    from benchmarks.prototype_sqlite_multiprocess_soak import _stop_processes

    class UnknownLivenessProcess:
        name = "worker-liveness-unknown"

        def is_alive(self) -> bool:
            raise OSError("injected liveness failure")

        def join(self, timeout: float) -> None:
            raise RuntimeError("injected join failure")

    assert _stop_processes(
        [UnknownLivenessProcess()], terminate_timeout_s=0, kill_timeout_s=0
    ) == ["worker-liveness-unknown (liveness unknown: OSError)"]


def _wait_for_cleanup_signal(ready_event, release_event) -> None:
    """Keep a spawned child alive until the parent exercises real cleanup."""
    ready_event.set()
    release_event.wait()


def _ignore_terminate_until_killed(ready_event) -> None:
    """Ignore SIGTERM so the parent must exercise the POSIX kill escalation."""
    import signal

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    ready_event.set()
    while True:
        signal.pause()


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM/SIGKILL semantics are POSIX-specific")
def test_process_cleanup_escalates_to_os_kill_for_sigterm_ignoring_child() -> None:
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    ready_event = context.Event()
    process = context.Process(
        target=_ignore_terminate_until_killed,
        args=(ready_event,),
        name="research-cleanup-kill-escalation",
    )
    process.start()
    try:
        assert ready_event.wait(timeout=5), "spawned worker did not become ready"
        survivors = _stop_processes(
            [process], terminate_timeout_s=0.2, kill_timeout_s=2.0
        )
        assert survivors == []
        assert not process.is_alive()
        assert process.exitcode == -signal.SIGKILL
    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=2.0)
        if not process.is_alive():
            process.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal exit codes are platform-specific")
def test_process_cleanup_reaps_mixed_workers_concurrently() -> None:
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    ordinary_ready = context.Event()
    ordinary_release = context.Event()
    stubborn_ready = context.Event()
    ordinary = context.Process(
        target=_wait_for_cleanup_signal,
        args=(ordinary_ready, ordinary_release),
        name="research-cleanup-ordinary-worker",
    )
    stubborn = context.Process(
        target=_ignore_terminate_until_killed,
        args=(stubborn_ready,),
        name="research-cleanup-stubborn-worker",
    )
    processes = [ordinary, stubborn]
    started = []
    try:
        for process in processes:
            process.start()
            started.append(process)
        assert ordinary_ready.wait(timeout=5), "ordinary worker did not become ready"
        assert stubborn_ready.wait(timeout=5), "stubborn worker did not become ready"

        survivors = _stop_processes(
            started, terminate_timeout_s=0.3, kill_timeout_s=2.0
        )

        assert survivors == []
        assert [process.is_alive() for process in started] == [False, False]
        assert ordinary.exitcode == -signal.SIGTERM
        assert stubborn.exitcode == -signal.SIGKILL
    finally:
        for process in started:
            if process.is_alive():
                process.kill()
        for process in started:
            if not process.is_alive():
                process.join(timeout=2.0)
                process.close()


def test_process_cleanup_reaps_a_real_spawned_child() -> None:
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    ready_event = context.Event()
    release_event = context.Event()
    process = context.Process(
        target=_wait_for_cleanup_signal,
        args=(ready_event, release_event),
        name="research-cleanup-os-smoke",
    )
    process.start()
    try:
        assert ready_event.wait(timeout=5), "spawned worker did not become ready"
        survivors = _stop_processes(
            [process], terminate_timeout_s=2.0, kill_timeout_s=2.0
        )
        assert survivors == []
        assert not process.is_alive()
        assert process.exitcode is not None
    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=2.0)
        if not process.is_alive():
            process.close()
