"""Cross-process contract test for SQLite backup orphan cleanup locking."""
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != "posix", reason="the prototype uses POSIX flock")
def test_cleanup_skips_live_writer_and_reaps_stage_after_writer_process_dies(tmp_path):
    from benchmarks.probe_sqlite_backup_orphan_cleanup import cleanup_orphans

    stage_name = f".backup-{uuid.uuid4().hex}.sqlite.staging"
    stage = tmp_path / stage_name
    sidecar = Path(f"{stage}-journal")
    ready = tmp_path / "writer-ready"
    release = tmp_path / "writer-release"

    child = """
import fcntl
import os
import sys
import time
from pathlib import Path

directory, ready_name, stage_name, release_name = map(Path, sys.argv[1:])
descriptor = os.open(directory / ".sqlite-backup-maintenance.lock", os.O_CREAT | os.O_RDWR, 0o600)
try:
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    stage = directory / stage_name
    stage.write_bytes(b"partial-backup")
    Path(f"{stage}-journal").write_bytes(b"partial-journal")
    ready_name.write_text("locked", encoding="utf-8")
    deadline = time.monotonic() + 30
    while not release_name.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
finally:
    fcntl.flock(descriptor, fcntl.LOCK_UN)
    os.close(descriptor)
"""

    process = subprocess.Popen(
        [sys.executable, "-c", child, str(tmp_path), str(ready), stage_name, str(release)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            if process.poll() is not None:
                stderr = process.stderr.read() if process.stderr else ""
                pytest.fail(f"writer exited before acquiring lock: {stderr}")
            time.sleep(0.01)

        assert ready.exists(), "writer process did not publish its lock-ready marker"
        assert stage.is_file()
        assert sidecar.is_file()

        during_write = cleanup_orphans(tmp_path)
        assert during_write == {"status": "busy", "removed": [], "skipped": []}
        assert stage.is_file()
        assert sidecar.is_file()

        # Termination simulates abrupt process loss: the kernel must release flock.
        process.terminate()
        process.wait(timeout=5)

        after_process_death = cleanup_orphans(tmp_path)
        assert after_process_death["status"] == "cleaned"
        assert stage_name in after_process_death["removed"]
        assert f"{stage_name}-journal" in after_process_death["removed"]
        assert not stage.exists()
        assert not sidecar.exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
