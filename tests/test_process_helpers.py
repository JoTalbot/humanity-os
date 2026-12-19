from __future__ import annotations

from tests.process_helpers import join_or_terminate_processes


class FakeProcess:
    def __init__(self, *, pid=123, alive=False, terminate_stops=True):
        self.pid = pid
        self.alive = alive
        self.terminate_stops = terminate_stops
        self.join_timeouts = []
        self.terminate_called = False
        self.kill_called = False

    def join(self, timeout):
        self.join_timeouts.append(timeout)

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminate_called = True
        if self.terminate_stops:
            self.alive = False

    def kill(self):
        self.kill_called = True
        self.alive = False


def test_unstarted_process_is_not_joined_or_signalled():
    process = FakeProcess(pid=None)
    join_or_terminate_processes(process)
    assert process.join_timeouts == []
    assert not process.terminate_called
    assert not process.kill_called


def test_finished_process_only_receives_normal_join():
    process = FakeProcess()
    join_or_terminate_processes(process)
    assert process.join_timeouts == [10]
    assert not process.terminate_called
    assert not process.kill_called


def test_overdue_process_is_terminated_after_normal_join_timeout():
    process = FakeProcess(alive=True)
    join_or_terminate_processes(process)
    assert process.join_timeouts == [10, 5]
    assert process.terminate_called
    assert not process.kill_called
    assert not process.alive


def test_process_is_killed_if_terminate_does_not_stop_it():
    process = FakeProcess(alive=True, terminate_stops=False)
    join_or_terminate_processes(process)
    assert process.join_timeouts == [10, 5, 5]
    assert process.terminate_called
    assert process.kill_called
    assert not process.alive
