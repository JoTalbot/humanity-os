"""Fail-closed regressions for derived decision authorship metadata."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import DecisionRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


@pytest.mark.parametrize("damage", ["missing_registry", "renamed_v5_marker"])
def test_decision_create_fails_closed_on_damaged_authorship_schema(tmp_path, damage):
    database = tmp_path / f"decision-authorship-{damage}.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)

    with sqlite3.connect(database) as connection:
        if damage == "missing_registry":
            connection.execute("DROP TABLE resource_authorship")
        else:
            connection.execute(
                "UPDATE schema_migrations SET name = 'renamed_authorship_marker' WHERE version = 5"
            )

    decision = DecisionRecord(
        title="Must not be committed",
        question="Can a decision be attributed?",
        context="A migrated database has damaged authorship metadata.",
        alternatives=["A", "B"],
        selected_option="A",
        rationale="Fail-closed regression.",
        related_knowledge_ids=[],
        actor="owner",
    )

    with pytest.raises(PermissionError, match="authorship"):
        store.create_decision(
            decision, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM decisions WHERE id = ?", (decision.id,)
        ).fetchone()[0] == 0
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "resource_authorship" in tables:
            assert connection.execute(
                "SELECT COUNT(*) FROM resource_authorship "
                "WHERE resource_type = 'decisions' AND resource_id = ?",
                (decision.id,),
            ).fetchone()[0] == 0
