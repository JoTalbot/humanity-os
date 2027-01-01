from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize("revocation_target", ["membership", "principal"])
def test_agent_runtime_authority_revocation_inside_write_transaction_blocks_proposal(
    tmp_path, monkeypatch, revocation_target
):
    database = tmp_path / "agent-authority-revocation-race.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime = app.state.agent_runtime
    original_transaction = runtime.store.owned_lease_transaction
    race_principal_id = "principal:race-actor"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO principals(id, kind, display_name, status, created_at)
            VALUES (?, 'human', 'Race actor', 'active', '2026-12-31T00:00:00+00:00')
            """,
            (race_principal_id,),
        )
        connection.execute(
            """
            INSERT INTO workspace_memberships(
                id, workspace_id, principal_id, role, status, created_at
            ) VALUES ('membership:race-actor', ?, ?, 'editor', 'active',
                      '2026-12-31T00:00:00+00:00')
            """,
            (OWNER_WORKSPACE_ID, race_principal_id),
        )

    @contextmanager
    def revoke_authority_before_tool_write(run_id, *, workspace_id):
        # Commit revocation after invoke's preflight check but before the
        # write transaction acquires its SQLite lock.
        with sqlite3.connect(database) as connection:
            if revocation_target == "membership":
                connection.execute(
                    """
                    UPDATE workspace_memberships
                       SET status = 'suspended'
                     WHERE workspace_id = ? AND principal_id = ?
                    """,
                    (OWNER_WORKSPACE_ID, race_principal_id),
                )
            else:
                connection.execute(
                    "UPDATE principals SET status = 'suspended' WHERE id = ?",
                    (race_principal_id,),
                )
        with original_transaction(run_id, workspace_id=workspace_id) as connection:
            yield connection

    monkeypatch.setattr(
        runtime.store, "owned_lease_transaction", revoke_authority_before_tool_write
    )

    with pytest.raises(PermissionError, match="active workspace membership"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must not persist",
                "content": "Authority changed after the initial authorization check.",
                "rationale": "The write transaction must revalidate current authority.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=race_principal_id,
        )

    assert runtime.memory.list_proposals() == []
    runs = runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=race_principal_id
    )
    if revocation_target == "principal":
        # Suspended humans lose history access as well as write authority.
        assert runs == []
    else:
        # Membership revocation alone does not erase an active human's own history.
        assert len(runs) == 1
        assert runs[0]["status"] == "failed"
        assert runs[0]["error_code"] == "PermissionError"
        events = runtime.store.list_events(
            run_id=runs[0]["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=race_principal_id,
        )
        assert [event["event_type"] for event in events] == [
            "tool_invocation_started",
            "tool_invocation_failed",
        ]
    with sqlite3.connect(database) as connection:
        membership_status = connection.execute(
            """
            SELECT status FROM workspace_memberships
             WHERE workspace_id = ? AND principal_id = ?
            """,
            (OWNER_WORKSPACE_ID, race_principal_id),
        ).fetchone()[0]
        principal_status = connection.execute(
            "SELECT status FROM principals WHERE id = ?", (race_principal_id,)
        ).fetchone()[0]
        owner_membership_status = connection.execute(
            """
            SELECT status FROM workspace_memberships
             WHERE workspace_id = ? AND principal_id = ?
            """,
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()[0]
    assert owner_membership_status == "active"
    assert membership_status == (
        "suspended" if revocation_target == "membership" else "active"
    )
    assert principal_status == (
        "suspended" if revocation_target == "principal" else "active"
    )
