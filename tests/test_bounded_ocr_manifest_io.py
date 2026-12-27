"""Tests for the bounded OCR manifest I/O research prototype."""
from __future__ import annotations

import json
import os

import pytest

from benchmarks.prototype_bounded_ocr_manifest_io import (
    MAX_MANIFEST_BYTES,
    MAX_SAMPLE_FILE_BYTES,
    MAX_TOTAL_SAMPLE_BYTES,
    load_bounded_manifest,
)


def _write_manifest(root, entries):
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"samples": entries}), encoding="utf-8")
    return manifest


def _entry(root, reference="reference.txt", recognized="recognized.txt"):
    (root / reference).write_text("reference text", encoding="utf-8")
    (root / recognized).write_text("recognized text", encoding="utf-8")
    return {
        "language": "en",
        "reference_file": reference,
        "recognized_file": recognized,
    }


def test_loads_valid_bounded_manifest_and_sample_files(tmp_path):
    manifest = _write_manifest(tmp_path, [_entry(tmp_path)])
    samples = load_bounded_manifest(manifest)
    assert samples == [{
        "language": "en",
        "reference": "reference text",
        "recognized": "recognized text",
    }]


def test_rejects_manifest_over_byte_limit(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(b" " * (MAX_MANIFEST_BYTES + 1))
    with pytest.raises(ValueError, match="OCR manifest exceeds"):
        load_bounded_manifest(manifest)


def test_rejects_sample_file_over_byte_limit(tmp_path):
    (tmp_path / "reference.txt").write_bytes(b"x" * (MAX_SAMPLE_FILE_BYTES + 1))
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "reference.txt",
        "recognized_file": "recognized.txt",
    }])
    with pytest.raises(ValueError, match="reference_file exceeds"):
        load_bounded_manifest(manifest)


def test_rejects_aggregate_sample_byte_limit_during_read(tmp_path):
    entries = []
    payload = b"x" * MAX_SAMPLE_FILE_BYTES
    for index in range(MAX_TOTAL_SAMPLE_BYTES // (2 * MAX_SAMPLE_FILE_BYTES) + 2):
        reference = f"reference-{index}.txt"
        recognized = f"recognized-{index}.txt"
        (tmp_path / reference).write_bytes(payload)
        (tmp_path / recognized).write_bytes(payload)
        entries.append({
            "language": "en",
            "reference_file": reference,
            "recognized_file": recognized,
        })
    manifest = _write_manifest(tmp_path, entries)
    with pytest.raises(ValueError, match="aggregate bytes"):
        load_bounded_manifest(manifest)


def test_rejects_path_escape(tmp_path):
    outside = tmp_path.parent / "outside-ocr-reference.txt"
    outside.write_text("private", encoding="utf-8")
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "../outside-ocr-reference.txt",
        "recognized_file": "recognized.txt",
    }])
    try:
        with pytest.raises(ValueError, match="remain inside"):
            load_bounded_manifest(manifest)
    finally:
        outside.unlink(missing_ok=True)


def test_rejects_invalid_utf8_sample(tmp_path):
    (tmp_path / "reference.txt").write_bytes(b"\xff")
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "reference.txt",
        "recognized_file": "recognized.txt",
    }])
    with pytest.raises(ValueError, match="must be UTF-8"):
        load_bounded_manifest(manifest)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_rejects_final_symlink_even_when_target_is_inside_root(tmp_path):
    (tmp_path / "real.txt").write_text("safe", encoding="utf-8")
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    (tmp_path / "alias.txt").symlink_to(tmp_path / "real.txt")
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "alias.txt",
        "recognized_file": "recognized.txt",
    }])
    with pytest.raises(ValueError, match="safely opened"):
        load_bounded_manifest(manifest)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_rejects_intermediate_symlink_component(tmp_path):
    nested = tmp_path / "real-dir"
    nested.mkdir()
    (nested / "reference.txt").write_text("safe", encoding="utf-8")
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    (tmp_path / "alias-dir").symlink_to(nested, target_is_directory=True)
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "alias-dir/reference.txt",
        "recognized_file": "recognized.txt",
    }])
    with pytest.raises(ValueError, match="safely opened"):
        load_bounded_manifest(manifest)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs unavailable")
def test_rejects_fifo_without_blocking(tmp_path):
    os.mkfifo(tmp_path / "reference.txt")
    (tmp_path / "recognized.txt").write_text("ok", encoding="utf-8")
    manifest = _write_manifest(tmp_path, [{
        "language": "en",
        "reference_file": "reference.txt",
        "recognized_file": "recognized.txt",
    }])
    with pytest.raises(ValueError, match="regular file"):
        load_bounded_manifest(manifest)


def test_rejects_excessively_nested_manifest_json(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(b"[" * 2_000 + b"]" * 2_000)
    with pytest.raises(ValueError, match="valid, bounded JSON"):
        load_bounded_manifest(manifest)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_rejects_manifest_symlink(tmp_path):
    (tmp_path / "real-manifest.json").write_text(
        json.dumps({"samples": [_entry(tmp_path)]}), encoding="utf-8"
    )
    (tmp_path / "manifest.json").symlink_to(tmp_path / "real-manifest.json")
    with pytest.raises(ValueError, match="safely opened"):
        load_bounded_manifest(tmp_path / "manifest.json")


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_rejects_symlinked_manifest_directory(tmp_path):
    real_root = tmp_path / "real-root"
    real_root.mkdir()
    manifest = _write_manifest(real_root, [_entry(real_root)])
    alias_root = tmp_path / "alias-root"
    alias_root.symlink_to(real_root, target_is_directory=True)
    with pytest.raises(ValueError, match="manifest directory"):
        load_bounded_manifest(alias_root / manifest.name)
