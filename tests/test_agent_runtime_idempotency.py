from __future__ import annotations

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_idempotent_memory_proposal_retry_rechecks_current_authorization(tmp_path):
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        api_token="test-owner-token-" + ("x" * 32),
        allow_unauthenticated_local=True,
    )
    runtime = app.state.agent_runtime
    arguments = {
        "title": "Authorization remains current",
        "content": "A stored receipt must not bypass a later permission revocation.",
        "rationale": "Idempotency is not an authorization grant.",
    }

    first = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        authorization_check=lambda: None,
        idempotency_key="authorization-replay-key",
    )
    assert first["result"]["status"] == "pending_review"
    assert len(app.state.memory_store.list_proposals()) == 1

    authorization_checks = 0

    def revoke_after_preflight():
        nonlocal authorization_checks
        authorization_checks += 1
        if authorization_checks == 2:
            raise PermissionError("Agent invocation capability was revoked")

    with pytest.raises(PermissionError, match="capability was revoked"):
        runtime.invoke(
            "curator",
            "memory.propose",
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
            authorization_check=revoke_after_preflight,
            idempotency_key="authorization-replay-key",
        )

    assert authorization_checks == 2

    assert len(app.state.memory_store.list_proposals()) == 1
    runs = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 2
    assert runs[0]["status"] == "failed"
    assert runs[0]["error_code"] == "PermissionError"
    assert runs[1]["status"] == "completed"
