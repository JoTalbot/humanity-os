"""HTTP tenant-isolation regressions for decisions and knowledge conflicts."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import DecisionRecord, KnowledgeConflict, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_decisions_and_conflicts_are_isolated_between_valid_workspaces(tmp_path):
    database = tmp_path / "decision-conflict-http-tenant-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    foreign_workspace = "workspace:decision-conflict-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # The same authenticated human is an active owner in both workspaces.
    # This isolates tenant scoping from membership-denial behavior.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'decision-conflict-foreign', 'Decision Conflict Foreign',
                         'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:decision-conflict-foreign', ?, ?, 'owner', 'active', ?
               )""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )

    records = [
        KnowledgeRecord(
            id="decision-conflict-record-a",
            kind="observation",
            title="FOREIGN-DECISION-CONFLICT-RECORD-A",
            content="FOREIGN-DECISION-CONFLICT-CONTENT-A",
            visibility="shared",
        ),
        KnowledgeRecord(
            id="decision-conflict-record-b",
            kind="observation",
            title="FOREIGN-DECISION-CONFLICT-RECORD-B",
            content="FOREIGN-DECISION-CONFLICT-CONTENT-B",
            visibility="shared",
        ),
    ]
    for record in records:
        store.create(
            record,
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    decision = DecisionRecord(
        id="decision-conflict-foreign-decision",
        title="FOREIGN-DECISION-PRIVATE-TITLE",
        question="Which foreign workspace option should be selected?",
        context="FOREIGN-DECISION-PRIVATE-CONTEXT",
        alternatives=["Option A", "Option B"],
        selected_option="Option A",
        rationale="FOREIGN-DECISION-PRIVATE-RATIONALE",
        related_knowledge_ids=[records[0].id],
        actor="owner",
    )
    store.create_decision(
        decision,
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    record_a_id, record_b_id = sorted(record.id for record in records)
    conflict = KnowledgeConflict(
        id="decision-conflict-foreign-conflict",
        record_a_id=record_a_id,
        record_b_id=record_b_id,
        reason="FOREIGN-CONFLICT-PRIVATE-REASON",
    )
    store.create_conflict(
        conflict,
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50731))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    headers = {"X-CSRF-Token": csrf}

    # Known foreign IDs must be indistinguishable from genuinely missing IDs
    # while the same principal has selected the other valid workspace.
    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_decision = client.get(
        f"/v1/decisions/{decision.id}", headers=owner_headers
    )
    missing_decision = client.get(
        "/v1/decisions/decision-conflict-does-not-exist",
        headers=owner_headers,
    )
    assert foreign_decision.status_code == missing_decision.status_code == 404
    assert foreign_decision.content == missing_decision.content
    assert decision.id not in foreign_decision.text
    assert "FOREIGN-DECISION-PRIVATE" not in foreign_decision.text

    listed_decisions = client.get("/v1/decisions", headers=owner_headers)
    assert listed_decisions.status_code == 200
    assert decision.id not in listed_decisions.text
    assert "FOREIGN-DECISION-PRIVATE" not in listed_decisions.text

    listed_conflicts = client.get("/v1/conflicts", headers=owner_headers)
    assert listed_conflicts.status_code == 200
    assert listed_conflicts.json() == {"items": []}

    foreign_conflict_decision = client.post(
        f"/v1/conflicts/{conflict.id}/decision",
        headers={**owner_headers, **headers},
        json={
            "status": "resolved",
            "resolution_note": "Unauthorized cross-workspace mutation attempt.",
        },
    )
    missing_conflict_decision = client.post(
        "/v1/conflicts/decision-conflict-does-not-exist/decision",
        headers={**owner_headers, **headers},
        json={
            "status": "resolved",
            "resolution_note": "Missing conflict control.",
        },
    )
    assert foreign_conflict_decision.status_code == 404
    assert missing_conflict_decision.status_code == 404
    assert foreign_conflict_decision.content == missing_conflict_decision.content
    assert conflict.id not in foreign_conflict_decision.text
    assert "FOREIGN-CONFLICT-PRIVATE" not in foreign_conflict_decision.text

    rejected_conflict_create = client.post(
        "/v1/conflicts",
        headers={**owner_headers, **headers},
        json={
            "record_a_id": record_a_id,
            "record_b_id": record_b_id,
            "reason": "Attempt to bind foreign records into the owner workspace.",
        },
    )
    assert rejected_conflict_create.status_code == 404
    assert rejected_conflict_create.json() == {
        "detail": "Both knowledge records must exist"
    }

    # The denied write did not mutate the source workspace's pending conflict.
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}
    owner_view = client.get(
        f"/v1/conflicts?limit=100", headers=foreign_headers
    )
    assert owner_view.status_code == 200
    assert [item["id"] for item in owner_view.json()["items"]] == [conflict.id]
    assert owner_view.json()["items"][0]["status"] == "pending_review"

    own_decision = client.get(
        f"/v1/decisions/{decision.id}", headers=foreign_headers
    )
    assert own_decision.status_code == 200
    assert own_decision.json()["title"] == decision.title
    assert own_decision.json()["related_knowledge_ids"] == [records[0].id]
