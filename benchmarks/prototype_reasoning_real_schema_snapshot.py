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
        query_only = int(connection.execute("PRAGMA query_only").fetchone()[0])
        if query_only != 1:
            connection.close()
            raise AssertionError(f"Expected PRAGMA query_only=1, got {query_only}")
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


def create_relation(
    client: TestClient, source_claim_id: str, target_claim_id: str
) -> dict[str, Any]:
    response = client.post(
        "/v1/claim-relations",
        json={
            "source_claim_id": source_claim_id,
            "target_claim_id": target_claim_id,
            "relation": "supports",
            "rationale": "Snapshot fixture relation.",
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Claim relation creation failed: {response.text}")
    return response.json()


def create_claim_assessment(client: TestClient, claim_id: str) -> dict[str, Any]:
    response = client.post(
        f"/v1/claims/{claim_id}/assessments",
        json={
            "classification": "hypothesis",
            "rationale": "Snapshot fixture assessment.",
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Claim assessment creation failed: {response.text}")
    return response.json()


def create_evidence_assessment(
    client: TestClient, knowledge_id: str
) -> dict[str, Any]:
    response = client.post(
        "/v1/evidence-assessments",
        json={
            "knowledge_id": knowledge_id,
            "source_id": "source-1",
            "evidence_id": "evidence-1",
            "stance": "supports",
            "status": "review_required",
            "method": "cross_check",
            "notes": "Snapshot fixture evidence assessment.",
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Evidence assessment creation failed: {response.text}")
    return response.json()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-read-session-") as folder:
        database = Path(folder) / "reasoning.sqlite3"
        with sqlite3.connect(database) as setup:
            setup.execute("PRAGMA journal_mode = WAL")

        app = create_app(str(database), allow_unauthenticated_local=True)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            initial_record = create_knowledge(client, "Initial snapshot")
            initial_claim = create_claim(
                client, initial_record["id"], "Initial claim"
            )
            initial_peer = create_claim(
                client, initial_record["id"], "Initial peer claim"
            )
            create_relation(client, initial_claim["id"], initial_peer["id"])
            create_claim_assessment(client, initial_claim["id"])
            create_evidence_assessment(client, initial_record["id"])

            with ReadSnapshot(database) as snapshot:
                before = snapshot.counts()
                expected_initial = {
                    "knowledge": 1,
                    "claims": 2,
                    "claim_relations": 1,
                    "claim_assessments": 1,
                    "evidence_assessments": 1,
                }
                for table, expected in expected_initial.items():
                    if before[table] != expected:
                        raise AssertionError(
                            f"Expected {expected} initial {table} rows, got {before}"
                        )

                if snapshot.connection is None:
                    raise AssertionError("Read snapshot did not open")
                try:
                    snapshot.connection.execute(
                        "INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id) "
                        "VALUES ('forbidden', 'missing', 'now', '{}', ?)",
                        (WORKSPACE_ID,),
                    )
                except sqlite3.OperationalError as exc:
                    message = str(exc).lower()
                    if "readonly" not in message and "read-only" not in message:
                        raise AssertionError(
                            f"Write failed for an unexpected reason: {exc}"
                        ) from exc
                else:
                    raise AssertionError("Read-only/query_only guards did not reject a write")

                concurrent_record = create_knowledge(client, "Concurrent writer")
                concurrent_claim = create_claim(
                    client, concurrent_record["id"], "Concurrent claim"
                )
                concurrent_peer = create_claim(
                    client, concurrent_record["id"], "Concurrent peer claim"
                )
                create_relation(
                    client, concurrent_claim["id"], concurrent_peer["id"]
                )
                create_claim_assessment(client, concurrent_claim["id"])
                create_evidence_assessment(client, concurrent_record["id"])

                during = snapshot.counts()
                if during != before:
                    raise AssertionError(
                        f"Read transaction drifted across writer commit: {before} -> {during}"
                    )

            if snapshot.connection is not None:
                raise AssertionError("Read snapshot connection was not closed")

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

            expected_increments = {
                "knowledge": 1,
                "knowledge_revisions": 1,
                "claims": 2,
                "claim_relations": 1,
                "claim_assessments": 1,
                "evidence_assessments": 1,
            }
            for table, increment in expected_increments.items():
                if after[table] != before[table] + increment:
                    raise AssertionError(
                        f"Unexpected fresh-reader delta for {table}: "
                        f"{before[table]} -> {after[table]}, expected +{increment}"
                    )
            if after["resource_authorship"] <= before["resource_authorship"]:
                raise AssertionError(
                    "Fresh reader did not observe new resource authorship rows"
                )

            print("PASS: real application tables retain one WAL snapshot across API writes")
            print(f"snapshot before/during writer: {before}")
            print(f"fresh snapshot after reader close: {after}")
            print("read-only mode + query_only=1: write rejected; reader rollback/close: completed")


if __name__ == "__main__":
    main()
