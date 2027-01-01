"""Direct AgentRuntime calls must reject service identities, even with owner membership."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def _count_rows(database, table):
    with sqlite3.connect(database) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize(
    ("agent_id", "tool_name", "arguments"),
    [
        ("researcher", "knowledge.search", {"query": "private"}),
        (
            "curator",
            "memory.propose",
            {
                "title": "Must remain uncreated",
                "content": "A service identity cannot propose durable memory.",
                "rationale": "Exercise the internal service boundary directly.",
            },
        ),
    ],
)
def test_agent_runtime_rejects_service_principal_with_forged_owner_membership(
    tmp_path, agent_id, tool_name, arguments
):
    database = tmp_path / "service-principal-agent-authority.sqlite3"
    app = create_app(str(database))
    service_principal_id = "principal:agent-service-authority"

    # Simulate a stale or forged service membership with the strongest role.
    # Agent invocation still requires a real human initiator, not merely an
    # active membership row whose role happens to be owner.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'service', 'Agent Service', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (service_principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-01T00:00:00+00:00')""",
            (
                "membership:agent-service-authority",
                OWNER_WORKSPACE_ID,
                service_principal_id,
            ),
        )

    protected_tables = (
        "agent_runs",
        "agent_events",
        "memory_proposals",
        "memory_events",
        "resource_authorship",
        "auth_audit_events",
    )
    before = {
        table: _count_rows(database, table) for table in protected_tables
    }

    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.invoke(
            agent_id,
            tool_name,
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=service_principal_id,
        )

    after = {
        table: _count_rows(database, table) for table in protected_tables
    }
    assert after == before
