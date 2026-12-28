"""Research prototype for immutable SQLite backup generations.

The manifest is the sole mutable publication pointer. Generation files are
never overwritten or automatically collected, so open readers keep a stable
database pathname and old generations remain available across publication.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

_MANIFEST = "CURRENT.json"
_GENERATION = re.compile(r"^generation-([0-9a-f]{32})\\.sqlite$")
_MANIFEST_SCHEMA = 1


def _fsync_directory(directory: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(directory, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def publish_generation(source_path: str | Path, store_directory: str | Path) -> Path:
    """Publish a verified immutable backup and atomically advance CURRENT.json.

    A completed generation is durable before the manifest is replaced. If a
    crash occurs before manifest replacement, the prior generation remains
    current and the completed new file is merely an orphan. Generations are
    deliberately not garbage-collected by this prototype.
    """
    source = Path(source_path).expanduser()
    directory = Path(store_directory).expanduser()
    if not source.is_file():
        raise FileNotFoundError(source)
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.is_dir():
        raise NotADirectoryError(directory)
    if source.resolve().parent == directory.resolve():
        raise ValueError("source_must_not_be_inside_generation_store")

    generation_id = uuid.uuid4().hex
    generation_name = f"generation-{generation_id}.sqlite"
    generation = directory / generation_name
    descriptor, staging_name = tempfile.mkstemp(
        prefix=".generation-", suffix=".staging", dir=directory
    )
    os.close(descriptor)
    staging = Path(staging_name)
    published_generation = False
    try:
        source_uri = source.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True)) as source_db, closing(
            sqlite3.connect(staging)
        ) as target_db:
            source_db.backup(target_db)
            if target_db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise sqlite3.DatabaseError("backup_integrity_check_failed")
            if target_db.execute("PRAGMA foreign_key_check").fetchmany(1):
                raise sqlite3.DatabaseError("backup_foreign_key_check_failed")

        with staging.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(staging, generation)
        published_generation = True
        _fsync_directory(directory)

        manifest = {
            "schema": _MANIFEST_SCHEMA,
            "generation": generation_name,
            "sha256": _sha256(generation),
        }
        descriptor, manifest_staging_name = tempfile.mkstemp(
            prefix=".CURRENT-", suffix=".staging", dir=directory
        )
        manifest_staging = Path(manifest_staging_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(manifest, stream, sort_keys=True, separators=(",", ":"))
                stream.write("\\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(manifest_staging, directory / _MANIFEST)
            _fsync_directory(directory)
        finally:
            manifest_staging.unlink(missing_ok=True)
        return generation
    finally:
        staging.unlink(missing_ok=True)
        if not published_generation:
            Path(f"{staging}-journal").unlink(missing_ok=True)
            Path(f"{staging}-wal").unlink(missing_ok=True)
            Path(f"{staging}-shm").unlink(missing_ok=True)


@contextmanager
def open_published_snapshot(store_directory: str | Path) -> Iterator[sqlite3.Connection]:
    """Open the generation named by one validated manifest read-only.

    No automatic generation deletion is provided: callers may safely retain
    an open connection while another publisher advances the manifest.
    """
    directory = Path(store_directory).expanduser()
    manifest_path = directory / _MANIFEST
    metadata = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or metadata.get("schema") != _MANIFEST_SCHEMA:
        raise ValueError("unsupported_generation_manifest")
    generation_name = metadata.get("generation")
    match = _GENERATION.fullmatch(generation_name) if isinstance(generation_name, str) else None
    if match is None:
        raise ValueError("invalid_generation_name")
    expected_digest = metadata.get("sha256")
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("invalid_generation_digest")

    generation = directory / generation_name
    if generation.is_symlink() or not generation.is_file():
        raise FileNotFoundError("published_generation_missing")
    if _sha256(generation) != expected_digest:
        raise ValueError("published_generation_digest_mismatch")

    uri = generation.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise sqlite3.DatabaseError("published_generation_integrity_check_failed")
        yield connection
