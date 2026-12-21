"""Real-schema proof that ReasoningEngine comparisons need one shared snapshot.

Run: python benchmarks/prototype_reasoning_comparison_snapshot.py

Research fixture only: this does not modify or invoke the production ReasoningEngine.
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


class ReadSnapshot(AbstractContextManager["ReadSnapshot"]):
    """Own a query-only connection and a single explicit WAL read transaction."""

    def __init__(self, database: Path) -> None:
        self.database = database
        self.connection: sqlite3.Connection | None = None

    def __enter__(self) -> Self:
        connection = sqlite3.connect(
            f"file:{self.database}?mode=ro", uri=True, timeout=10
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        if int(connection.execute("PRAGMA query_only").fetchone()[0]) != 1:
            connection.close()
            raise AssertionError("query_only guard was not enabled")
        connection.execute("BEGIN")
        self.connection = connection
        return self

    def read_alternative(
        self, root_claim_id: str, knowledge_id: str
    ) -> tuple[int, int]:
        if self.connection is None:
            raise RuntimeError("Comparison snapshot is not open")
        root_count = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM claims WHERE id = ? AND workspace_id = ?",
                (root_claim_id, WORKSPACE_ID),
            ).fetchone()[0]
        )
        assessment_count = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM evidence_assessments "
                "WHERE knowledge_id = ? AND workspace_id = ?",
                (knowledge_id, WORKSPACE_ID),
            ).fetchone()[0]
        )
        return root_count, assessment_count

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


def create_knowledge(client: TestClient) -> dict[str, Any]:
    response = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": "Comparison snapshot fixture",
            "content": "Shared source-backed knowledge for two alternatives.",
            "sources": [
                {
                    "id": "source-1",
                    "uri": "https://example.org/comparison-snapshot",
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
                    "locator": "page 1",
                }
            ],
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Knowledge fixture creation failed: {response.text}")
    return response.json()


def create_claim(
    client: TestClient, knowledge_id: str, statement: str
) -> dict[str, Any]:
    response = client.post(
        "/v1/claims",
        json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "scope": "comparison-snapshot-prototype",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Claim fixture creation failed: {response.text}")
    return response.json()


def create_evidence_assessment(client: TestClient, knowledge_id: str) -> None:
    response = client.post(
        "/v1/evidence-assessments",
        json={
            "knowledge_id": knowledge_id,
            "source_id": "source-1",
            "evidence_id": "evidence-1",
            "stance": "supports",
            "status": "review_required",
            "method": "cross_check",
            "notes": "Comparison snapshot fixture assessment.",
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Evidence assessment creation failed: {response.text}")


def independent_reads(
    database: Path, root_id: str, knowledge_id: str
) -> tuple[int, int]:
    with ReadSnapshot(database) as snapshot:
        return snapshot.read_alternative(root_id, knowledge_id)


def run_case(
    shared_snapshot: bool,
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    with tempfile.TemporaryDirectory(
        prefix="humanity-os-comparison-snapshot-"
    ) as folder:
        database = Path(folder) / "comparison.sqlite3"
        with sqlite3.connect(database) as setup:
            setup.execute("PRAGMA journal_mode = WAL")

        app = create_app(str(database), allow_unauthenticated_local=True)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            knowledge = create_knowledge(client)
            first_root = create_claim(client, knowledge["id"], "Alternative A")
            second_root = create_claim(client, knowledge["id"], "Alternative B")
            create_evidence_assessment(client, knowledge["id"])

            if shared_snapshot:
                with ReadSnapshot(database) as snapshot:
                    first = snapshot.read_alternative(first_root["id"], knowledge["id"])
                    create_evidence_assessment(client, knowledge["id"])
                    second = snapshot.read_alternative(
                        second_root["id"], knowledge["id"]
                    )
            else:
                first = independent_reads(database, first_root["id"], knowledge["id"])
                create_evidence_assessment(client, knowledge["id"])
                second = independent_reads(database, second_root["id"], knowledge["id"])

            fresh = independent_reads(database, first_root["id"], knowledge["id"])
            return first, second, fresh


def main() -> None:
    mixed_first, mixed_second, mixed_fresh = run_case(shared_snapshot=False)
    stable_first, stable_second, stable_fresh = run_case(shared_snapshot=True)

    if mixed_first != (1, 1) or mixed_second != (1, 2):
        raise AssertionError(
            f"Expected independent alternatives to drift from 1 to 2 assessments: "
            f"{mixed_first}, {mixed_second}"
        )
    if stable_first != (1, 1) or stable_second != (1, 1):
        raise AssertionError(
            f"Shared comparison snapshot drifted: {stable_first}, {stable_second}"
        )
    if mixed_fresh != (1, 2) or stable_fresh != (1, 2):
        raise AssertionError(
            f"Fresh readers did not see both committed assessments: "
            f"{mixed_fresh}, {stable_fresh}"
        )

    print("PASS: independent comparison reads can mix evidence-assessment snapshots")
    print(f"independent alternatives: {mixed_first} -> {mixed_second}")
    print(f"shared-snapshot alternatives: {stable_first} -> {stable_second}")
    print(f"fresh reader after writer commit: {stable_fresh}")


if __name__ == "__main__":
    main()
