"""Agent proposals preserve human initiation without granting human authority."""

import sqlite3

import pytest
from pydantic import ValidationError

from humanity_os.agent_runtime import AgentRuntime
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _proposal_arguments():
    return {
        "title": "Agent proposal attribution",
        "content": "A proposal remains pending until a human reviews it.",
        "rationale": "Verify separate initiator and agent attribution.",
    }


def test_agent_proposal_records_human_initiator_and_system_agent_actor(tmp_path):
    database = tmp_path / "agent-proposal-attribution.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)

    result = app.state.agent_runtime.invoke(
        "curator",
        "memory.propose",
        _proposal_arguments(),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    proposal_id = result["result"]["proposal_id"]
    run_id = result["run_id"]

    with sqlite3.connect(database) as connection:
        run = connection.execute(
            """SELECT agent_id, tool_name, status, workspace_id,
                      initiating_principal_id
               FROM agent_runs WHERE id = ?""",
            (run_id,),
        ).fetchone()
        run_events = connection.execute(
            """SELECT event_type, workspace_id, initiating_principal_id
               FROM agent_events WHERE run_id = ? ORDER BY occurred_at, id""",
            (run_id,),
        ).fetchall()
        proposal_authorship = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'memory_proposals' AND resource_id = ?""",
            (proposal_id,),
        ).fetchone()
        proposal_event = connection.execute(
            """SELECT event_type, actor, workspace_id
               FROM memory_events
               WHERE proposal_id = ? ORDER BY occurred_at, id""",
            (proposal_id,),
        ).fetchall()
        proposal_event_authorship = connection.execute(
            """SELECT a.actor_kind, a.actor_id, a.workspace_id
               FROM resource_authorship AS a
               JOIN memory_events AS e ON e.id = a.resource_id
               WHERE a.resource_type = 'memory_events' AND e.proposal_id = ?""",
            (proposal_id,),
        ).fetchall()
        proposal_status = connection.execute(
            "SELECT status FROM memory_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()

    assert run == (
        "curator",
        "memory.propose",
        "completed",
        OWNER_WORKSPACE_ID,
        OWNER_PRINCIPAL_ID,
    )
    assert run_events == [
        ("tool_invocation_started", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ("tool_invocation_completed", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
    ]
    assert proposal_authorship == (
        OWNER_WORKSPACE_ID,
        "system",
        None,
        "workspace",
    )
    assert proposal_event == [
        ("proposal_created", "curator", OWNER_WORKSPACE_ID)
    ]
    assert proposal_event_authorship == [
        ("system", None, OWNER_WORKSPACE_ID)
    ]
    assert proposal_status == ("pending_review",)


def test_agent_cannot_forge_human_or_delegation_attribution_in_proposal_input(tmp_path):
    database = tmp_path / "agent-proposal-forged-attribution.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime: AgentRuntime = app.state.agent_runtime
    arguments = {
        **_proposal_arguments(),
        "actor": "owner",
        "actor_id": OWNER_PRINCIPAL_ID,
        "actor_kind": "human",
        "principal_id": OWNER_PRINCIPAL_ID,
    }

    with sqlite3.connect(database) as connection:
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in ("memory_proposals", "memory_events")
        }
        before_authorship = connection.execute(
            """SELECT resource_type, resource_id, actor_kind, actor_id, workspace_id
               FROM resource_authorship
               WHERE resource_type IN ('memory_proposals', 'memory_events')
               ORDER BY resource_type, resource_id"""
        ).fetchall()

    with pytest.raises(ValidationError):
        runtime.invoke(
            "curator",
            "memory.propose",
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in ("memory_proposals", "memory_events")
        }
        after_authorship = connection.execute(
            """SELECT resource_type, resource_id, actor_kind, actor_id, workspace_id
               FROM resource_authorship
               WHERE resource_type IN ('memory_proposals', 'memory_events')
               ORDER BY resource_type, resource_id"""
        ).fetchall()
        failed_run = connection.execute(
            """SELECT agent_id, tool_name, status, workspace_id,
                      initiating_principal_id
               FROM agent_runs ORDER BY started_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        failed_events = connection.execute(
            """SELECT event_type, workspace_id, initiating_principal_id
               FROM agent_events
               WHERE run_id = (
                   SELECT id FROM agent_runs
                   ORDER BY started_at DESC, id DESC LIMIT 1
               )
               ORDER BY occurred_at, id"""
        ).fetchall()

    assert after == before
    assert after_authorship == before_authorship
    assert failed_run == (
        "curator",
        "memory.propose",
        "failed",
        OWNER_WORKSPACE_ID,
        OWNER_PRINCIPAL_ID,
    )
    assert failed_events == [
        ("tool_invocation_started", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ("tool_invocation_failed", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
    ]



@pytest.mark.parametrize(
    ("forged_field", "forged_value"),
    [
        ("workspace_id", "attacker-workspace"),
        ("initiating_principal_id", "attacker-principal"),
        ("agent_id", "owner"),
        ("tool_name", "memory.approve"),
    ],
)
def test_agent_cannot_override_runtime_context_through_tool_input(
    tmp_path, forged_field, forged_value
):
    database = tmp_path / f"agent-proposal-forged-{forged_field}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime: AgentRuntime = app.state.agent_runtime
    arguments = {**_proposal_arguments(), forged_field: forged_value}

    with sqlite3.connect(database) as connection:
        before_proposals = connection.execute(
            "SELECT * FROM memory_proposals ORDER BY rowid"
        ).fetchall()
        before_events = connection.execute(
            "SELECT * FROM memory_events ORDER BY rowid"
        ).fetchall()
        before_authorship = connection.execute(
            """SELECT resource_type, resource_id, actor_kind, actor_id, workspace_id
               FROM resource_authorship
               WHERE resource_type IN ('memory_proposals', 'memory_events')
               ORDER BY resource_type, resource_id"""
        ).fetchall()

    with pytest.raises(ValidationError):
        runtime.invoke(
            "curator",
            "memory.propose",
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT * FROM memory_proposals ORDER BY rowid"
        ).fetchall() == before_proposals
        assert connection.execute(
            "SELECT * FROM memory_events ORDER BY rowid"
        ).fetchall() == before_events
        assert connection.execute(
            """SELECT resource_type, resource_id, actor_kind, actor_id, workspace_id
               FROM resource_authorship
               WHERE resource_type IN ('memory_proposals', 'memory_events')
               ORDER BY resource_type, resource_id"""
        ).fetchall() == before_authorship
        failed_run = connection.execute(
            """SELECT agent_id, tool_name, status, workspace_id,
                      initiating_principal_id
               FROM agent_runs ORDER BY started_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        failed_events = connection.execute(
            """SELECT event_type, workspace_id, initiating_principal_id
               FROM agent_events
               WHERE run_id = (
                   SELECT id FROM agent_runs
                   ORDER BY started_at DESC, id DESC LIMIT 1
               )
               ORDER BY occurred_at, id"""
        ).fetchall()

    assert failed_run == (
        "curator",
        "memory.propose",
        "failed",
        OWNER_WORKSPACE_ID,
        OWNER_PRINCIPAL_ID,
    )
    assert failed_events == [
        ("tool_invocation_started", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ("tool_invocation_failed", OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
    ]

@pytest.mark.parametrize(
    ("agent_id", "forbidden_tool", "arguments"),
    [
        (
            agent_id,
            forbidden_tool,
            arguments,
        )
        for agent_id in ("researcher", "curator")
        for forbidden_tool, arguments in (
            (
                "workspace.invite",
                {"workspace_id": OWNER_WORKSPACE_ID, "role": "admin"},
            ),
            (
                "workspace.members.update",
                {
                    "workspace_id": OWNER_WORKSPACE_ID,
                    "principal_id": "principal:other-human",
                    "role": "owner",
                },
            ),
            (
                "memory.approve",
                {"proposal_id": "proposal:untrusted"},
            ),
        )
    ]
    + [
        (
            "researcher",
            "memory.propose",
            _proposal_arguments(),
        )
    ],
)
def test_agents_cannot_grant_membership_role_or_approval_authority(
    tmp_path, agent_id, forbidden_tool, arguments
):
    database = tmp_path / (
        f"agent-{agent_id}-forbidden-authority-"
        f"{forbidden_tool.replace('.', '-')}.sqlite3"
    )
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime: AgentRuntime = app.state.agent_runtime

    with sqlite3.connect(database) as connection:
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in (
                "workspace_memberships",
                "workspace_invitations",
                "workspace_capability_grants",
                "memory_proposals",
                "memory_events",
                "agent_runs",
                "agent_events",
            )
        }

    with pytest.raises(PermissionError, match="not granted"):
        runtime.invoke(
            agent_id,
            forbidden_tool,
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in (
                "workspace_memberships",
                "workspace_invitations",
                "workspace_capability_grants",
                "memory_proposals",
                "memory_events",
                "agent_runs",
                "agent_events",
            )
        }

    assert after == before

def test_agent_invocation_cannot_cross_into_workspace_without_initiator_membership(
    tmp_path,
):
    """An agent inherits only the initiating human's active workspace membership."""
    database = tmp_path / "agent-cross-workspace-denial.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    foreign_workspace_id = "workspace:agent-isolation-target"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   ?, 'agent-isolation-target', 'Agent isolation target',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        assert connection.execute(
            """SELECT 1 FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ? AND status = 'active'""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        ).fetchone() is None
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in (
                "agent_runs",
                "agent_events",
                "memory_proposals",
                "memory_events",
            )
        }

    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.invoke(
            "curator",
            "memory.propose",
            _proposal_arguments(),
            workspace_id=foreign_workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in (
                "agent_runs",
                "agent_events",
                "memory_proposals",
                "memory_events",
            )
        }

    assert after == before


def test_read_only_agent_tool_cannot_search_workspace_without_initiator_membership(tmp_path):
    """A profile-granted read tool must not bypass the initiator's workspace scope."""
    database = tmp_path / "agent-cross-workspace-search-denial.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    foreign_workspace_id = "workspace:agent-search-isolation-target"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   ?, 'agent-search-isolation-target', 'Agent search isolation target',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        assert connection.execute(
            """SELECT 1 FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ? AND status = 'active'""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        ).fetchone() is None
    # Positive control: the same profile-granted read tool works in the
    # initiator's actual workspace, proving the denial below is scope-specific.
    allowed = app.state.agent_runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "foreign private marker"},
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert allowed["run_id"]

    with sqlite3.connect(database) as connection:
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in ("agent_runs", "agent_events")
        }

    # documents.search is intentionally granted to researcher; this exercises
    # the workspace boundary independently of the privileged-tool allowlist.
    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "foreign private marker"},
            workspace_id=foreign_workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in ("agent_runs", "agent_events")
        }

    assert after == before
