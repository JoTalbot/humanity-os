from __future__ import annotations

import multiprocessing
import os
import time
from pathlib import Path

import pytest

from research_prototypes import upload_spool_lock as lock_module
from research_prototypes.upload_spool_lock import cleanup_lock, writer_lock

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX flock prototype")


def _hold_shared(directory: str, entered, release) -> None:
    with writer_lock(directory):
        entered.set()
        release.wait(5)


def _hold_exclusive(directory: str, entered, release) -> None:
    with cleanup_lock(directory):
        entered.set()
        release.wait(5)


def _crash_while_locked(directory: str, entered) -> None:
    with writer_lock(directory):
        entered.set()
        os._exit(17)


def test_two_writers_can_hold_shared_lock_concurrently(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("fork")
    first_entered, second_entered = ctx.Event(), ctx.Event()
    release = ctx.Event()
    first = ctx.Process(
        target=_hold_shared, args=(str(tmp_path), first_entered, release)
    )
    second = ctx.Process(
        target=_hold_shared, args=(str(tmp_path), second_entered, release)
    )
    first.start()
    second.start()
    try:
        assert first_entered.wait(2)
        assert second_entered.wait(2), "shared writer lock serialized writers"
    finally:
        release.set()
        first.join(3)
        second.join(3)
        if first.is_alive():
            first.terminate()
        if second.is_alive():
            second.terminate()
    assert first.exitcode == 0
    assert second.exitcode == 0


def test_cleanup_waits_for_active_writer(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("fork")
    writer_entered, cleaner_entered = ctx.Event(), ctx.Event()
    release_writer, release_cleaner = ctx.Event(), ctx.Event()
    writer = ctx.Process(
        target=_hold_shared, args=(str(tmp_path), writer_entered, release_writer)
    )
    cleaner = ctx.Process(
        target=_hold_exclusive,
        args=(str(tmp_path), cleaner_entered, release_cleaner),
    )
    writer.start()
    cleaner_started = False
    try:
        assert writer_entered.wait(2)
        cleaner.start()
        cleaner_started = True
        time.sleep(0.15)
        assert not cleaner_entered.is_set()
        release_writer.set()
        assert cleaner_entered.wait(2)
    finally:
        release_writer.set()
        release_cleaner.set()
        writer.join(3)
        if cleaner_started:
            cleaner.join(3)
        if writer.is_alive():
            writer.terminate()
        if cleaner_started and cleaner.is_alive():
            cleaner.terminate()
    assert writer.exitcode == 0
    assert cleaner.exitcode == 0


def test_kernel_releases_writer_lock_after_process_crash(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("fork")
    entered = ctx.Event()
    crashed = ctx.Process(target=_crash_while_locked, args=(str(tmp_path), entered))
    crashed.start()
    assert entered.wait(2)
    crashed.join(2)
    assert crashed.exitcode == 17

    with cleanup_lock(tmp_path):
        assert (tmp_path / ".humanity-upload-spool.lock").is_file()


def test_non_cooperating_writer_is_not_blocked_by_advisory_lock(
    tmp_path: Path,
) -> None:
    target = tmp_path / "active.part"
    target.write_text("old")
    with cleanup_lock(tmp_path):
        # This actor deliberately ignores flock. The kernel does not stop it.
        target.write_text("replaced")
    assert target.read_text() == "replaced"


def test_lock_path_symlink_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.lock"
    outside.write_text("not the lock")
    (tmp_path / ".humanity-upload-spool.lock").symlink_to(outside)
    with pytest.raises(OSError), writer_lock(tmp_path):
        pass


def test_lock_path_replacement_during_acquisition_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock_path = tmp_path / ".humanity-upload-spool.lock"
    displaced_path = tmp_path / "displaced.lock"
    original_flock = lock_module.fcntl.flock
    replaced = False

    def replace_before_lock(fd: int, operation: int) -> None:
        nonlocal replaced
        if not replaced:
            os.replace(lock_path, displaced_path)
            lock_path.write_text("replacement lock inode")
            replaced = True
        original_flock(fd, operation)

    monkeypatch.setattr(lock_module.fcntl, "flock", replace_before_lock)
    with pytest.raises(RuntimeError, match="changed while acquiring lock"):
        with writer_lock(tmp_path):
            pytest.fail("must not yield after the lock pathname was replaced")

    assert replaced
    assert lock_path.stat().st_ino != displaced_path.stat().st_ino
