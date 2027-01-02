"""Deny-by-default workspace membership and capability authorization."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from humanity_os.schema import record_resource_authorship

REVIEW_CAPABILITIES = frozenset(
    {"memory:approve", "conflicts:resolve", "claims:assess", "evidence:review"}
)
ALL_CAPABILITIES = REVIEW_CAPABILITIES | frozenset(
    {
        "workspace:read",
        "workspace:manage",
        "members:manage",
        "resources:read",
        "resources:create",
        "resources:update",
        "resources:delete",
        "agents:invoke",
    }
)
ROLE_CAPABILITIES = {
    "owner": ALL_CAPABILITIES,
    "admin": ALL_CAPABILITIES,
    "editor": frozenset(
        {"workspace:read", "resources:read", "resources:create", "resources:update", "agents:invoke"}
    ),
    "reviewer": frozenset({"workspace:read", "resources:read"}),
    "viewer": frozenset({"workspace:read", "resources:read"}),
}


class WorkspaceAccessDenied(PermissionError):
    """The principal has no active membership or capability in the workspace."""


class WorkspaceSelectionRequired(WorkspaceAccessDenied):
    """The principal belongs to multiple workspaces and must select one."""


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_id: str
    name: str
    kind: str
    privacy_mode: str
    role: str


class WorkspaceAuthorizer:
    """Resolve active memberships and enforce explicit role/capability grants."""

    def __init__(self, database_path: str | Path) -> None:
        raw_path = str(database_path)
        self.database_path = str(Path(raw_path).expanduser()) if raw_path != ":memory:" else raw_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _record_capability_audit(
        connection: sqlite3.Connection,
        *,
        occurred_at: str,
        event_type: str,
        workspace_id: str,
        actor_id: str,
    ) -> None:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(auth_audit_events)")
        }
        if "workspace_id" not in columns:
            raise WorkspaceAccessDenied(
                "Authentication audit workspace scope is unavailable"
            )
        authorship_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if authorship_table is None:
            raise WorkspaceAccessDenied(
                "Resource authorship audit schema is unavailable"
            )
        cursor = connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, ?, ?, ?)""",
            (occurred_at, event_type, workspace_id, workspace_id),
        )
        record_resource_authorship(
            connection,
            resource_type="auth_audit_events",
            resource_id=str(cursor.lastrowid),
            workspace_id=workspace_id,
            actor_kind="human",
            actor_id=actor_id,
            visibility="workspace",
            created_at=occurred_at,
        )

    def resolve_workspace(
        self, principal_id: str, requested_workspace_id: str | None = None
    ) -> WorkspaceContext:
        if not principal_id:
            raise WorkspaceAccessDenied("An authenticated principal is required")
        with self._connect() as connection:
            principal = connection.execute(
                "SELECT 1 FROM principals WHERE id = ? AND status = 'active'",
                (principal_id,),
            ).fetchone()
            if principal is None:
                raise WorkspaceAccessDenied("Principal is missing or inactive")
            rows = connection.execute(
                """SELECT w.id, w.name, w.kind, w.privacy_mode, m.role
                   FROM workspace_memberships AS m
                   JOIN workspaces AS w ON w.id = m.workspace_id
                   WHERE m.principal_id = ? AND m.status = 'active'
                   ORDER BY w.created_at, w.id""",
                (principal_id,),
            ).fetchall()

        if requested_workspace_id is not None:
            selected = next(
                (row for row in rows if row["id"] == requested_workspace_id), None
            )
            if selected is None:
                raise WorkspaceAccessDenied("No active membership in the requested workspace")
        elif len(rows) == 1:
            selected = rows[0]
        elif not rows:
            raise WorkspaceAccessDenied("Principal has no active workspace membership")
        else:
            raise WorkspaceSelectionRequired("Select a workspace using X-Humanity-Workspace")

        return WorkspaceContext(
            workspace_id=selected["id"],
            name=selected["name"],
            kind=selected["kind"],
            privacy_mode=selected["privacy_mode"],
            role=selected["role"],
        )

    def require_capability(
        self,
        principal_id: str,
        workspace_id: str,
        capability: str,
    ) -> WorkspaceContext:
        if capability not in ALL_CAPABILITIES:
            raise WorkspaceAccessDenied("Unknown workspace capability")
        if capability in REVIEW_CAPABILITIES:
            with self._connect() as connection:
                principal = connection.execute(
                    """SELECT 1 FROM principals
                       WHERE id = ? AND kind = 'human' AND status = 'active'""",
                    (principal_id,),
                ).fetchone()
            if principal is None:
                raise WorkspaceAccessDenied(
                    "Human principal is required for reviewer authority"
                )
        context = self.resolve_workspace(principal_id, workspace_id)
        if capability in ROLE_CAPABILITIES[context.role]:
            return context
        if context.role == "reviewer" and capability in REVIEW_CAPABILITIES:
            with self._connect() as connection:
                grant = connection.execute(
                    """SELECT 1 FROM workspace_capability_grants
                       WHERE workspace_id = ? AND principal_id = ?
                         AND capability = ? AND revoked_at IS NULL""",
                    (workspace_id, principal_id, capability),
                ).fetchone()
            if grant is not None:
                return context
        raise WorkspaceAccessDenied(
            f"Role '{context.role}' does not have capability '{capability}'"
        )

    def grant_reviewer_capability(
        self,
        workspace_id: str,
        principal_id: str,
        capability: str,
        granted_by_principal_id: str,
    ) -> str:
        if capability not in REVIEW_CAPABILITIES:
            raise ValueError("Only declared review capabilities can be granted")
        # Grantor and target are checked under the same write lock as the
        # insert. A concurrent suspension/demotion cannot race the authority
        # checks and leave a grant created from stale membership state.
        grant_id = f"grant:{uuid4()}"
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            grantor = connection.execute(
                """SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal
                     ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = ?
                     AND membership.principal_id = ?
                     AND membership.role IN ('owner', 'admin')
                     AND membership.status = 'active'
                     AND principal.kind = 'human'
                     AND principal.status = 'active'""",
                (workspace_id, granted_by_principal_id),
            ).fetchone()
            if grantor is None:
                raise WorkspaceAccessDenied(
                    "An active human workspace owner or admin is required"
                )
            target = connection.execute(
                """SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal
                     ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = ?
                     AND membership.principal_id = ?
                     AND membership.role = 'reviewer'
                     AND membership.status = 'active'
                     AND principal.kind = 'human'
                     AND principal.status = 'active'""",
                (workspace_id, principal_id),
            ).fetchone()
            if target is None:
                raise WorkspaceAccessDenied(
                    "An active human reviewer membership is required"
                )
            connection.execute(
                """INSERT INTO workspace_capability_grants(
                       id, workspace_id, principal_id, capability,
                       granted_by_principal_id, granted_at, revoked_at
                   ) VALUES (?, ?, ?, ?, ?, ?, NULL)""",
                (
                    grant_id,
                    workspace_id,
                    principal_id,
                    capability,
                    granted_by_principal_id,
                    now,
                ),
            )
            self._record_capability_audit(
                connection,
                occurred_at=now,
                event_type="reviewer_capability_granted",
                workspace_id=workspace_id,
                actor_id=granted_by_principal_id,
            )
        return grant_id

    def revoke_capability(
        self, grant_id: str, revoked_by_principal_id: str
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            # Resolve the grant and authorize its human administrator under the
            # same write lock as revocation. This direct helper must not become
            # a service-principal bypass around EnrollmentStore's owner checks.
            connection.execute("BEGIN IMMEDIATE")
            grant = connection.execute(
                """SELECT workspace_id
                   FROM workspace_capability_grants
                   WHERE id = ? AND revoked_at IS NULL""",
                (grant_id,),
            ).fetchone()
            if grant is None:
                raise LookupError("Active capability grant was not found")
            grantor = connection.execute(
                """SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal
                     ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = ?
                     AND membership.principal_id = ?
                     AND membership.role IN ('owner', 'admin')
                     AND membership.status = 'active'
                     AND principal.kind = 'human'
                     AND principal.status = 'active'""",
                (grant["workspace_id"], revoked_by_principal_id),
            ).fetchone()
            if grantor is None:
                raise sqlite3.IntegrityError(
                    "active owner or admin membership required to revoke capability"
                )
            cursor = connection.execute(
                """UPDATE workspace_capability_grants
                   SET revoked_at = ?, revoked_by_principal_id = ?
                   WHERE id = ? AND workspace_id = ? AND revoked_at IS NULL""",
                (now, revoked_by_principal_id, grant_id, grant["workspace_id"]),
            )
            if cursor.rowcount != 1:
                raise LookupError("Active capability grant was not found")
            self._record_capability_audit(
                connection,
                occurred_at=now,
                event_type="reviewer_capability_revoked",
                workspace_id=grant["workspace_id"],
                actor_id=revoked_by_principal_id,
            )
