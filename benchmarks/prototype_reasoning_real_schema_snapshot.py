"""Real-schema SQLite snapshot prototype for the Reasoning Engine read phase.

Run: python benchmarks/prototype_reasoning_real_schema_snapshot.py

This is an executable lifecycle/consistency experiment, not a production adapter.
"""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import AbstractContextManager
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from fastapi.testclient import TestClient

from humanity_os.app import create_app

WORKSPACE_ID = "workspace:local-owner"
TABLES = (
    "knowledge",
    "knowledge_revisions",
    "claims",
    "claim_relations",
    "claim_assessments",
    "evidence_assessments",
    "resource_authorship",
)


class ReadSnapshot(AbstractContextManager["ReadSnapshot"]):
    """Own one query-only connection and one bounded read transaction."""

    def __init__(self, database: Path) -> None:
        self.database = database
        self.connection: sqlite3.Connection | None = None

    def __enter__(self) -> Self:
        connection = sqlite3.connect(
            f"file:{self.database}?mode=ro", uri=True, timeout=10
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        self.connection = connection
        return self

    def counts(self) -> dict[str, int]:
        if self.connection is None:
            raise RuntimeError("Read snapshot is not open")
        result: dict[str, int] = {}
        for table in TABLES:
            result[table] = int(
                self.connection.execute(
                    f'SELECT COUNT(*) FROM "{table}" WHERE workspace_id = ?',
                    (WORKSPACE_ID,),
                ).fetchone()[0]
            )
        return result

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        if self.connection is not None:
            try:
                self.connection.rollback()
            finally:
                self.connection.close()
                self.connection = None
        return False


def create_knowledge(client: TestClient, title: str) -> dict[str, Any]:
    response = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": title,
            "content": "A source-backed proposition for snapshot testing.",
            "sources": [
                {
                    "id": "source-1",
                    "uri": f"https://example.org/{title.lower().replace(' ', '-')}",
                    "title": "Primary source",
                    "publisher": "Example publisher",
                }
            ],
            "evidence": [
                {
                    "id": "evidence-1",
                    "source_id": "source-1",
                    "relation": "supports",
                    "excerpt": "A short supporting excerpt.",
                    "locator": "page 2",
                }
            ],
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Knowledge fixture creation failed: {response.text}")
    return response.json()


def create_claim(client: TestClient, knowledge_id: str, statement: str) -> dict[str, Any]:
    response = client.post(
        "/v1/claims",
        json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "scope": "real-schema-prototype",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Claim fixture creation failed: {response.text}")
    return response.json()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-read-session-") as folder:
        database = Path(folder) / "reasoning.sqlite3"
        with sqlite3.connect(database) as setup:
            setup.execute("PRAGMA journal_mode = WAL")

        app = create_app(str(database), allow_unauthenticated_local=True)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            initial_record = create_knowledge(client, "Initial snapshot")
            create_claim(client, initial_record["id"], "Initial claim")

            with ReadSnapshot(database) as snapshot:
                before = snapshot.counts()
                if before["knowledge"] != 1 or before["claims"] != 1:
                    raise AssertionError(f"Unexpected initial fixture: {before}")

                try:
                    snapshot.connection.execute(
                        "INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id) "
                        "VALUES ('forbidden', 'missing', 'now', '{}', ?)",
                        (WORKSPACE_ID,),
                    )
                except sqlite3.OperationalError:
                    pass
                else:
                    raise AssertionError("query_only did not reject a write")

                concurrent_record = create_knowledge(client, "Concurrent writer")
                create_claim(
                    client, concurrent_record["id"], "Concurrent committed claim"
                )

                during = snapshot.counts()
                if during != before:
                    raise AssertionError(
                        f"Read transaction drifted across writer commit: {before} -> {during}"
                    )

            with sqlite3.connect(database) as fresh:
                fresh.row_factory = sqlite3.Row
                after = {
                    table: int(
                        fresh.execute(
                            f'SELECT COUNT(*) FROM "{table}" WHERE workspace_id = ?',
                            (WORKSPACE_ID,),
                        ).fetchone()[0]
                    )
                    for table in TABLES
                }

            if after["knowledge"] != before["knowledge"] + 1:
                raise AssertionError(f"Fresh reader missed knowledge commit: {after}")
            if after["claims"] != before["claims"] + 1:
                raise AssertionError(f"Fresh reader missed claim commit: {after}")
            if after["knowledge_revisions"] <= before["knowledge_revisions"]:
                raise AssertionError(f"Knowledge revision write was not observed: {after}")
            if after["resource_authorship"] <= before["resource_authorship"]:
                raise AssertionError(f"Authorship writes were not observed: {after}")

            print("PASS: real application tables retain one WAL snapshot across API writes")
            print(f"snapshot before/during writer: {before}")
            print(f"fresh snapshot after reader close: {after}")
            print("query_only: write rejected; reader rollback/close: completed")


if __name__ == "__main__":
    main()
