"""Direct AgentRuntime callers must not receive administrative capabilities."""

import sqlite3

import pytest

from humanity_os.app import create_app


@pytest.mark.parametrize(
    ("agent_id", "tool_name"),
    [
        (agent_id, tool_name)
        for agent_id in ("researcher", "curator")
        for tool_name in (
            "workspace.capability.grant",
            "workspace.invitation.create",
            "workspace.membership.update",
            "workspace.role.change",
            "memory.approve",
            "workspace.switch",
        )
    ],
)
def test_direct_agent_runtime_denies_privilege_and_workspace_tools_without_side_effects(
    tmp_path, agent_id, tool_name
):
    database = tmp_path / "direct-agent-privilege-denial.sqlite3"
    app = create_app(str(database))
    runtime = app.state.agent_runtime
    protected_tables = (
        "agent_runs",
        "agent_events",
        "workspace_invitations",
        "workspace_memberships",
        "workspace_capability_grants",
        "memory_proposals",
        "memory_events",
        "auth_audit_events",
    )

    def counts():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in protected_tables
            }

    before = counts()
    with pytest.raises(PermissionError, match="Tool is not granted to this agent profile"):
        runtime.invoke(agent_id, tool_name, {})
    assert counts() == before
