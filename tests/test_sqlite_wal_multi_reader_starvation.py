"""Regression contract for staggered SQLite WAL readers and checkpoints."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

import benchmarks.probe_sqlite_wal_multi_reader_starvation as probe
from benchmarks.probe_sqlite_wal_multi_reader_starvation import run_probe


def test_staggered_readers_block_truncate_until_the_last_reader_exits():
    result = run_probe()

    assert result["result"] == "PASS"
    assert result["reader_processes_distinct"] is True
    assert result["reader_one_snapshot"] == "generation-1"
    assert result["reader_two_snapshot"] == "generation-2"

    both = result["with_both_readers"]
    assert both["busy"] == 1
    assert both["checkpointed_frames"] < both["log_frames"]

    oldest_exited = result["after_oldest_reader_exits"]
    assert oldest_exited["busy"] == 1
    assert oldest_exited["checkpointed_frames"] < oldest_exited["log_frames"]

    passive = result["passive_with_newer_reader"]
    assert passive["busy"] == 0
    assert passive["checkpointed_frames"] < passive["log_frames"]
    assert passive["wal_bytes"] > 0

    final = result["after_all_readers_exit"]
    assert final["busy"] == 0
    assert final["log_frames"] == 0
    assert final["checkpointed_frames"] == 0
    assert final["wal_bytes"] == 0


def test_reader_readiness_is_published_only_after_complete_json(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    payload = {"pid": 123, "snapshot": "generation-2"}
    real_replace = probe.os.replace

    def verify_before_atomic_publish(source, destination) -> None:
        assert Path(destination) == ready
        assert not ready.exists()
        assert json.loads(Path(source).read_text(encoding="utf-8")) == payload
        real_replace(source, destination)

    monkeypatch.setattr(probe.os, "replace", verify_before_atomic_publish)
    probe._publish_ready_file(ready, payload)

    assert json.loads(ready.read_text(encoding="utf-8")) == payload


def test_failed_atomic_publish_preserves_previous_ready_file_and_cleans_temp(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    previous_payload = {"pid": 1, "snapshot": "generation-1"}
    ready.write_text(json.dumps(previous_payload), encoding="utf-8")
    temporary_paths: list[Path] = []

    def fail_replace(source, destination) -> None:
        temporary_paths.append(Path(source))
        assert Path(destination) == ready
        assert json.loads(Path(source).read_text(encoding="utf-8")) == {
            "pid": 2,
            "snapshot": "generation-2",
        }
        raise OSError("simulated atomic replace failure")

    monkeypatch.setattr(probe.os, "replace", fail_replace)

    with pytest.raises(OSError, match="simulated atomic replace failure"):
        probe._publish_ready_file(
            ready, {"pid": 2, "snapshot": "generation-2"},
        )

    assert json.loads(ready.read_text(encoding="utf-8")) == previous_payload
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()


def test_each_readiness_publication_uses_a_unique_staging_file(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    staged_paths: list[Path] = []
    real_replace = probe.os.replace

    def record_staging_path(source, destination) -> None:
        staged_paths.append(Path(source))
        real_replace(source, destination)

    monkeypatch.setattr(probe.os, "replace", record_staging_path)
    probe._publish_ready_file(ready, {"pid": 1, "snapshot": "generation-1"})
    probe._publish_ready_file(ready, {"pid": 1, "snapshot": "generation-2"})

    assert len(staged_paths) == 2
    assert staged_paths[0] != staged_paths[1]
    assert all(path.parent == ready.parent for path in staged_paths)
    assert json.loads(ready.read_text(encoding="utf-8")) == {
        "pid": 1,
        "snapshot": "generation-2",
    }
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []


def test_existing_ready_file_remains_visible_until_atomic_replacement(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    previous_payload = {"pid": 1, "snapshot": "generation-1"}
    next_payload = {"pid": 2, "snapshot": "generation-2"}
    ready.write_text(json.dumps(previous_payload), encoding="utf-8")
    real_write_text = Path.write_text

    def inspect_staged_write(path, data, *args, **kwargs):
        if path != ready:
            assert path.parent == ready.parent
            real_write_text(path, data, *args, **kwargs)
            assert json.loads(ready.read_text(encoding="utf-8")) == previous_payload
            assert json.loads(path.read_text(encoding="utf-8")) == next_payload
            return len(data)
        return real_write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", inspect_staged_write)
    probe._publish_ready_file(ready, next_payload)

    assert json.loads(ready.read_text(encoding="utf-8")) == next_payload
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []


def test_staging_write_failure_preserves_existing_ready_file_and_cleans_temp(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    previous_payload = {"pid": 1, "snapshot": "generation-1"}
    ready.write_text(json.dumps(previous_payload), encoding="utf-8")
    real_write_text = Path.write_text

    def fail_staging_write(path, data, *args, **kwargs):
        if path != ready:
            raise OSError("simulated staging write failure")
        return real_write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_staging_write)

    with pytest.raises(OSError, match="simulated staging write failure"):
        probe._publish_ready_file(
            ready, {"pid": 2, "snapshot": "generation-2"},
        )

    assert json.loads(ready.read_text(encoding="utf-8")) == previous_payload
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []


def test_failed_first_atomic_publish_does_not_expose_ready_file_or_leave_temp(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    temporary_paths: list[Path] = []

    def fail_replace(source, destination) -> None:
        temporary_paths.append(Path(source))
        assert Path(destination) == ready
        assert Path(source).parent == ready.parent
        assert json.loads(Path(source).read_text(encoding="utf-8")) == {
            "pid": 2,
            "snapshot": "generation-2",
        }
        raise OSError("simulated first atomic replace failure")

    monkeypatch.setattr(probe.os, "replace", fail_replace)

    with pytest.raises(OSError, match="simulated first atomic replace failure"):
        probe._publish_ready_file(
            ready, {"pid": 2, "snapshot": "generation-2"},
        )

    assert not ready.exists()
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []

def test_failed_first_staging_write_does_not_create_ready_file_or_leave_temp(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    staged_paths: list[Path] = []

    def fail_staging_write(path, data, *args, **kwargs):
        if path != ready:
            staged_paths.append(path)
            raise OSError("simulated first staging write failure")
        raise AssertionError("readiness path must never be written directly")

    monkeypatch.setattr(Path, "write_text", fail_staging_write)

    with pytest.raises(OSError, match="simulated first staging write failure"):
        probe._publish_ready_file(
            ready, {"pid": 2, "snapshot": "generation-2"},
        )

    assert not ready.exists()
    assert len(staged_paths) == 1
    assert not staged_paths[0].exists()
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []


def test_serialization_failure_preserves_previous_ready_file_and_cleans_temp(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    previous_payload = {"pid": 1, "snapshot": "generation-1"}
    ready.write_text(json.dumps(previous_payload), encoding="utf-8")
    temporary_paths: list[Path] = []
    real_mkstemp = probe.tempfile.mkstemp

    def record_staging_file(*args, **kwargs):
        descriptor, name = real_mkstemp(*args, **kwargs)
        temporary_paths.append(Path(name))
        return descriptor, name

    monkeypatch.setattr(probe.tempfile, "mkstemp", record_staging_file)

    with pytest.raises(TypeError, match="not JSON serializable"):
        probe._publish_ready_file(ready, {"pid": 2, "snapshot": object()})

    assert json.loads(ready.read_text(encoding="utf-8")) == previous_payload
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []



def test_concurrent_readiness_publications_use_distinct_staging_files(
    tmp_path: Path, monkeypatch,
) -> None:
    ready = tmp_path / "reader-two-ready.json"
    previous_payload = {"pid": 0, "snapshot": "generation-0"}
    ready.write_text(json.dumps(previous_payload), encoding="utf-8")
    payloads = [
        {"pid": 1, "snapshot": "generation-1"},
        {"pid": 2, "snapshot": "generation-2"},
    ]
    staged_paths: list[Path] = []
    staged_payloads: list[dict] = []
    publish_barrier = Barrier(2)
    real_replace = probe.os.replace

    def wait_until_both_payloads_are_staged(source, destination) -> None:
        source_path = Path(source)
        assert Path(destination) == ready
        assert source_path.parent == ready.parent
        assert source_path.exists()
        # The previously published marker must remain complete and visible
        # until both new payloads have been staged for atomic replacement.
        assert json.loads(ready.read_text(encoding="utf-8")) == previous_payload
        staged_payload = json.loads(source_path.read_text(encoding="utf-8"))
        assert staged_payload in payloads
        staged_payloads.append(staged_payload)
        staged_paths.append(source_path)
        publish_barrier.wait(timeout=5)
        real_replace(source_path, destination)

    monkeypatch.setattr(probe.os, "replace", wait_until_both_payloads_are_staged)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(probe._publish_ready_file, ready, payload)
            for payload in payloads
        ]
        for future in futures:
            future.result(timeout=10)

    assert len(staged_paths) == 2
    assert len(set(staged_paths)) == 2
    assert sorted(payload["pid"] for payload in staged_payloads) == [1, 2]
    assert all(not path.exists() for path in staged_paths)
    assert json.loads(ready.read_text(encoding="utf-8")) in payloads
    assert list(tmp_path.glob(f".{ready.name}.*.tmp")) == []
