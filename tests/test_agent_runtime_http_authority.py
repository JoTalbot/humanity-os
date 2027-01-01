from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app


@pytest.mark.parametrize(
    ("agent_id", "tool_name"),
    [
        ("researcher", "workspace.capability.grant"),
        ("researcher", "workspace.switch"),
        ("curator", "workspace.capability.grant"),
        ("curator", "workspace.switch"),
    ],
)
def test_http_agent_authority_operations_are_denied_before_run_creation(
    tmp_path, agent_id, tool_name
):
    """Agents cannot grant capabilities or switch workspaces through HTTP."""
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
