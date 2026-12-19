from __future__ import annotations

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import (
    ALL_CAPABILITIES,
    REVIEW_CAPABILITIES,
    WorkspaceAccessDenied,
)


BASELINE_CAPABILITIES = {
    "owner": set(ALL_CAPABILITIES),
    "admin": set(ALL_CAPABILITIES),
    "editor": {
        "workspace:read",
        "resources:read",
        "resources:create",
        "resources:update",
        "agents:invoke",
    },
    "reviewer": {"workspace:read", "resources:read"},
    "viewer": {"workspace:read", "resources:read"},
}


def _add_member(database, principal_id: str, role: str) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-19T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', '2026-12-19T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id, role),
        )


@pytest.mark.parametrize("role", ["owner", "admin", "editor", "reviewer", "viewer"])
def test_every_role_has_exactly_its_declared_baseline_capabilities(tmp_path, role):
    database = tmp_path / f"capability-matrix-{role}.sqlite3"
    app = create_app(str(database))
    authorizer = app.state.workspace_authorizer
    principal_id = OWNER_PRINCIPAL_ID if role == "owner" else f"principal:{role}"
    if role != "owner":
        _add_member(database, principal_id, role)

    for capability in sorted(ALL_CAPABILITIES):
        if capability in BASELINE_CAPABILITIES[role]:
            context = authorizer.require_capability(
                principal_id, OWNER_WORKSPACE_ID, capability
            )
            assert context.role == role
        else:
            with pytest.raises(WorkspaceAccessDenied):
                authorizer.require_capability(
                    principal_id, OWNER_WORKSPACE_ID, capability
                )

    with pytest.raises(WorkspaceAccessDenied, match="Unknown workspace capability"):
        authorizer.require_capability(
            principal_id, OWNER_WORKSPACE_ID, "resources:future-unregistered"
        )


def test_reviewer_grants_cover_each_review_capability_and_revoke_immediately(tmp_path):
    database = tmp_path / "reviewer-capability-matrix.sqlite3"
    create_app(str(database))
    reviewer_id = "principal:reviewer-matrix"
    _add_member(database, reviewer_id, "reviewer")
    authorizer = create_app(str(database)).state.workspace_authorizer

    for capability in sorted(REVIEW_CAPABILITIES):
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.require_capability(
                reviewer_id, OWNER_WORKSPACE_ID, capability
            )

        grant_id = authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            reviewer_id,
            capability,
            OWNER_PRINCIPAL_ID,
        )
        context = authorizer.require_capability(
            reviewer_id, OWNER_WORKSPACE_ID, capability
        )
        assert context.role == "reviewer"

        authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.require_capability(
                reviewer_id, OWNER_WORKSPACE_ID, capability
            )


def test_reviewer_cannot_receive_non_review_capability_grant(tmp_path):
    database = tmp_path / "reviewer-invalid-grant.sqlite3"
    app = create_app(str(database))
    reviewer_id = "principal:reviewer-invalid-grant"
    _add_member(database, reviewer_id, "reviewer")

    with pytest.raises(ValueError, match="Only declared review capabilities"):
        app.state.workspace_authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            reviewer_id,
            "resources:delete",
            OWNER_PRINCIPAL_ID,
        )
