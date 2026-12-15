import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import DecisionRecord, KnowledgeConflict, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_and_derived_writes_reject_explicit_null_workspace_without_side_effects(
    tmp_path,
):
    database = tmp_path / "knowledge-null-workspace-writes.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store

    knowledge = KnowledgeRecord(
        kind="observation",
        title="Unscoped knowledge",
        content="This record must not be persisted without a workspace.",
    )
    decision = DecisionRecord(
        title="Unscoped decision",
        question="Which option should be selected?",
        context="A decision with no related knowledge still requires a workspace.",
        alternatives=["Option A", "Option B"],
        selected_option="Option A",
        rationale="The test verifies the workspace write boundary.",
        actor="owner",
    )
    conflict = KnowledgeConflict(
        record_a_id="knowledge:missing-a",
        record_b_id="knowledge:missing-b",
        reason="An unscoped conflict must be rejected before source lookup.",
    )

    with pytest.raises(ValueError, match="explicit workspace"):
        store.create(knowledge, workspace_id=None)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.create_decision(decision, workspace_id=None)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.create_conflict(conflict, workspace_id=None)

    with sqlite3.connect(database) as connection:
        for table in (
            "knowledge",
            "knowledge_revisions",
            "decisions",
            "knowledge_conflicts",
            "resource_authorship",
        ):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    # Omitting the argument retains the documented legacy owner-workspace default.
    owner_record = KnowledgeRecord(
        kind="observation",
        title="Owner-scoped knowledge",
        content="The legacy default remains supported.",
    )
    owner_decision = DecisionRecord(
        title="Owner-scoped decision",
        question="Which option should be selected?",
        context="The default scope is the local owner workspace.",
        alternatives=["Option A", "Option B"],
        selected_option="Option B",
        rationale="Backward compatibility must remain intact.",
        actor="owner",
    )
    assert store.create(owner_record).id == owner_record.id
    assert store.create_decision(owner_decision).id == owner_decision.id
    assert store.get(
        owner_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
