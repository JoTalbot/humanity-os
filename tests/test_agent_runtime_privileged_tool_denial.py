"""Agents cannot acquire membership, approval, or cross-workspace authority."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


PRIVILEGED_TOOL_NAMES = (
    "workspace.invite",
    "workspace.membership.grant",
    "workspace.membership.change_role",
    "workspace.membership.suspend",
    "workspace.membership.revoke",
    "workspace.capability.grant",
    "memory.approve",
    "memory.activate",
    "workspace.export",
    "workspace.cross_workspace.read",
)


def _row_counts(database, tables):
    with sqlite3.connect(database) as connection:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }


@pytest.mark.parametrize("agent_id", ["researcher", "curator"])
@pytest.mark.parametrize("tool_name", PRIVILEGED_TOOL_NAMES)
def test_agent_runtime_rejects_ungranted_privileged_tools_without_side_effects(
    tmp_path, agent_id, tool_name
):
    database = tmp_path / "privileged-agent-tool-denial.sqlite3"
    app = create_app(str(database))
    runtime = app.state.agent_runtime
    protected_tables = (
        "agent_runs",
        "agent_events",
        "memory_proposals",
        "memory_events",
        "resource_authorship",
        "auth_audit_events",
    )
    before = _row_counts(database, protected_tables)

    with pytest.raises(PermissionError, match="Tool is not granted"):
        runtime.invoke(
            agent_id,
            tool_name,
            {},
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert _row_counts(database, protected_tables) == before


def test_agent_profiles_and_public_tool_catalog_expose_no_privileged_authority():
    forbidden = set(PRIVILEGED_TOOL_NAMES)
    profiles = app_profiles = {
        profile["id"]: profile for profile in __import__(
            "humanity_os.agent_runtime", fromlist=["AGENT_PROFILES"]
        ).AGENT_PROFILES.values()
    }
    assert set(profiles) == {"researcher", "curator"}
    assert all(not (set(profile["tools"]) & forbidden) for profile in profiles.values())

    from humanity_os.agent_runtime import AgentRuntime

    catalog = {tool["name"] for tool in AgentRuntime.list_tools()}
    assert not (catalog & forbidden)
    assert all(
        not (set(tool["name"] for tool in AgentRuntime.list_tools(agent_id)) & forbidden)
        for agent_id in profiles
    )
