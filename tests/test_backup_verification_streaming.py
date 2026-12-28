"""Regression tests for streaming backup verification.

``docs/research/SQLITE_BACKUP_VERIFICATION_MEMORY.md`` established that the
previous implementation fetched every payload of every table before it
validated anything, so the memory needed to verify a backup grew with the
size of the store. Verification now streams one payload at a time.

These tests pin the properties that the change has to keep: the returned
knowledge-record count, the optional-table behaviour for older backups, the
mandatory knowledge table, the fail-closed boundary for a malformed payload,
and the absence of a full materialization of the payloads.
"""

import sqlite3
import tracemalloc
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from humanity_os.models import KnowledgeRecord
from humanity_os.store import KnowledgeStore

OPTIONAL_PAYLOAD_TABLES = (
    "knowledge_conflicts",
    "knowledge_revisions",
    "decisions",
    "evidence_assessments",
    "claims",
    "claim_relations",
    "reasoning_runs",
    "claim_assessments",
)


def _record(index: int, content: str) -> KnowledgeRecord:
    return KnowledgeRecord(
        kind="observation",
        title=f"Record {index}",
        content=content,
    )


def _payload_bytes(database: Path, table: str) -> int:
    with closing(sqlite3.connect(database)) as connection:
        return sum(
            len(row[0]) for row in connection.execute(f'SELECT payload FROM "{table}"')
        )


def test_verify_backup_does_not_materialize_every_payload(tmp_path):
    store = KnowledgeStore(tmp_path / "store.sqlite3")
    content = "x" * 20_000
    for index in range(120):
        store.create(_record(index, content))
    backup = tmp_path / "backup.sqlite3"
    store.backup(backup)

    total = _payload_bytes(backup, "knowledge") + _payload_bytes(
        backup, "knowledge_revisions"
    )
    assert total > 2_000_000, "the fixture must carry enough payload to measure"

    tracemalloc.start()
    try:
        KnowledgeStore.verify_backup(backup)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert peak < total / 4, (
        f"verification peaked at {peak} bytes for {total} payload bytes; "
        "the payloads must be validated one row at a time, not materialized"
    )


def test_verify_backup_detects_corruption_in_a_later_table(tmp_path):
    store = KnowledgeStore(tmp_path / "store.sqlite3")
    record = store.create(_record(1, "A user-owned knowledge record."))
    backup = tmp_path / "backup.sqlite3"
    store.backup(backup)

    # The revisions table refuses updates and deletes, so a damaged backup is
    # modelled the way corruption actually reaches a file: an appended row that
    # does not parse. The valid revision streams first, the malformed one is
    # detected afterwards.
    with closing(sqlite3.connect(backup)) as connection:
        connection.execute(
            """INSERT INTO knowledge_revisions(
                   record_id, revision, actor, change_reason, created_at,
                   payload, workspace_id
               )
               SELECT record_id, 2, actor, change_reason, created_at, ?, workspace_id
               FROM knowledge_revisions WHERE record_id = ?""",
            ('{"not": "a revision"', record.id),
        )
        connection.commit()

    with pytest.raises(ValidationError):
        KnowledgeStore.verify_backup(backup)

    with closing(sqlite3.connect(tmp_path / "store.sqlite3")) as connection:
        assert connection.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0] == 1
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM knowledge_revisions"
            ).fetchone()[0]
            == 1
        )


def test_verify_backup_rejects_a_backup_without_the_knowledge_table(tmp_path):
    unrelated = tmp_path / "unrelated.sqlite3"
    with closing(sqlite3.connect(unrelated)) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.commit()

    with pytest.raises(sqlite3.OperationalError):
        KnowledgeStore.verify_backup(unrelated)


def test_verify_backup_accepts_a_backup_without_the_optional_tables(tmp_path):
    store = KnowledgeStore(tmp_path / "store.sqlite3")
    store.create(_record(1, "A user-owned knowledge record."))
    backup = tmp_path / "backup.sqlite3"
    store.backup(backup)

    with closing(sqlite3.connect(backup)) as connection:
        for table in OPTIONAL_PAYLOAD_TABLES:
            connection.execute(f'DROP TABLE IF EXISTS "{table}"')
        connection.commit()

    assert KnowledgeStore.verify_backup(backup) == 1


def test_verify_backup_returns_the_knowledge_record_count(tmp_path):
    store = KnowledgeStore(tmp_path / "store.sqlite3")
    for index in range(3):
        store.create(_record(index, f"Record {index}"))
    backup = tmp_path / "backup.sqlite3"
    store.backup(backup)

    assert KnowledgeStore.verify_backup(backup) == 3
