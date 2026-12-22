"""Regression coverage for membership revocation at the agent memory-write boundary."""
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID
from humanity_os.workspaces import WorkspaceAccessDenied


def test_agent_memory_proposal_is_blocked_when_membership_is_revoked_before_write(
    tmp_path, monkeypatch
):
    database = tmp_path / "agent-memory-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:memory-proposal-revocation"
    workspace_id = "workspace:memory-proposal-revocation"
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Memory proposal requester', 'active', ?)""",
            (principal_id, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'memory-proposal-revocation', 'Memory proposal revocation',
                         'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (f"membership:{principal_id}", workspace_id, principal_id, now),
        )

    runtime = app.state.agent_runtime
    original_transaction = runtime.store.owned_lease_transaction
    revoked = False

    @contextmanager
    def revoke_before_authorization_check(run_id):
        nonlocal revoked
        with original_transaction(run_id) as connection:
            if not revoked:
                connection.execute(
                    """UPDATE workspace_memberships SET status = 'revoked'
                       WHERE workspace_id = ? AND principal_id = ?""",
                    (workspace_id, principal_id),
                )
                revoked = True
            yield connection

    monkeypatch.setattr(
        runtime.store, "owned_lease_transaction", revoke_before_authorization_check
    )

    with pytest.raises(WorkspaceAccessDenied, match="active membership"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must not persist",
                "content": "A revoked member cannot create this proposal.",
                "rationale": "The membership was revoked before the write authorization check.",
            },
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    with sqlite3.connect(database) as connection:
        proposals = connection.execute(
            "SELECT COUNT(*) FROM memory_proposals WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()[0]
    assert proposals == 0

    runs = runtime.store.list_runs(workspace_id=workspace_id)
    assert len(runs) == 1
    assert runs[0]["status"] == "failed"
    assert runs[0]["error_code"] == "WorkspaceAccessDenied"
    events = runtime.store.list_events(runs[0]["id"], workspace_id=workspace_id)
    assert [event["event_type"] for event in events] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]
