from __future__ import annotations

import pytest

from fastapi.testclient import TestClient

from humanity_os.app import create_app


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


@pytest.mark.parametrize("agent_id", ["researcher", "curator"])
@pytest.mark.parametrize("tool_name", PRIVILEGED_TOOL_NAMES)
def test_http_agent_authority_operations_are_denied_before_run_creation(
    tmp_path, agent_id, tool_name
):
    """Every privileged tool name is denied at HTTP before run creation."""
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    response = client.post(
        f"/v1/agents/{agent_id}/invoke",
        json={"tool_name": tool_name, "arguments": {}},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Tool is not granted to this agent profile"
    assert client.get("/v1/agents/runs").json()["items"] == []
    assert client.get("/v1/agents/events").json()["items"] == []
