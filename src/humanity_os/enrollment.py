"""Local workspace invitations, account enrollment, and membership administration.

The non-owner data API remains fail-closed until collaborative access validation
and the corresponding user interface are complete.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from humanity_os.schema import record_resource_authorship, run_schema_migrations

_HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_ROLES = frozenset({"owner", "admin", "editor", "reviewer", "viewer"})
_INVITABLE_ROLES = frozenset({"editor", "reviewer", "viewer"})
_password_hasher = PasswordHasher(type=Type.ID)


class EnrollmentError(ValueError):
    """A safe, user-displayable enrollment or invitation error."""


class EnrollmentStore:
    """Manage local invitation lifecycle without exposing bearer tokens at rest."""

    def __init__(self, database_path: str | Path) -> None:
        raw = str(database_path)
        self.database_path = str(Path(raw).expanduser()) if raw != ":memory:" else raw
        with self._connect() as connection:
            run_schema_migrations(connection)
            connection.execute(
                """CREATE TABLE IF NOT EXISTS principal_handles (
                    handle TEXT PRIMARY KEY COLLATE NOCASE,
                    principal_id TEXT NOT NULL UNIQUE REFERENCES principals(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS workspace_invitations (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'editor', 'reviewer', 'viewer')),
                    invited_by_principal_id TEXT NOT NULL REFERENCES principals(id),
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT,
                    accepted_by_principal_id TEXT REFERENCES principals(id)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_workspace_invitations_pending "
                "ON workspace_invitations(workspace_id, expires_at, consumed_at)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _owner_required(connection: sqlite3.Connection, workspace_id: str, actor_id: str) -> None:
        row = connection.execute(
            """SELECT 1
               FROM workspace_memberships AS m
               JOIN principals AS p ON p.id = m.principal_id
               WHERE m.workspace_id = ? AND m.principal_id = ?
                 AND m.role = 'owner' AND m.status = 'active'
                 AND p.kind = 'human' AND p.status = 'active'""",
            (workspace_id, actor_id),
        ).fetchone()
        if row is None:
            raise PermissionError("An active workspace owner is required")

    @staticmethod
    def _record_audit_event(
        connection: sqlite3.Connection,
        occurred_at: str,
        event_type: str,
        workspace_id: str,
        actor_id: str,
    ) -> None:
        """Record an enrollment audit event and attribute it to its actor.

        The event is attributed in the same transaction as the write, so an
        audit trail row can never exist without an author.
        """
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(auth_audit_events)")
        }
        if "workspace_id" not in columns:
            raise PermissionError("Authentication audit workspace scope is unavailable")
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

    def create_invitation(
        self,
        workspace_id: str,
        invited_by_principal_id: str,
        role: str,
        *,
        lifetime: timedelta = timedelta(days=7),
    ) -> dict[str, str]:
        if role not in _INVITABLE_ROLES:
            raise EnrollmentError("Unsupported invitation role; choose editor, reviewer, or viewer")
        if lifetime <= timedelta(0) or lifetime > timedelta(days=30):
            raise EnrollmentError("Invitation lifetime must be positive and no longer than 30 days")
        token = secrets.token_urlsafe(32)
        invitation_id = f"invitation:{uuid4()}"
        now = datetime.now(UTC)
        expires_at = now + lifetime
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._owner_required(connection, workspace_id, invited_by_principal_id)
            connection.execute(
                """INSERT INTO workspace_invitations(
                       id, token_hash, workspace_id, role, invited_by_principal_id,
                       created_at, expires_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (invitation_id, self._digest(token), workspace_id, role,
                 invited_by_principal_id, now.isoformat(), expires_at.isoformat()),
            )
            self._record_audit_event(
                connection, now.isoformat(), "workspace_invitation_created", workspace_id,
                invited_by_principal_id,
            )
        # The raw token is returned exactly once; only its SHA-256 digest is stored.
        return {"id": invitation_id, "token": token, "expires_at": expires_at.isoformat()}

    def accept_invitation(
        self,
        token: str,
        handle: str,
        display_name: str,
        password: str,
    ) -> dict[str, str]:
        normalized = handle.strip().lower()
        name = display_name.strip()
        if not _HANDLE_RE.fullmatch(normalized):
            raise EnrollmentError("Handle must be 3–32 lowercase letters, digits, dots, underscores, or hyphens")
        if not name or len(name) > 80:
            raise EnrollmentError("Display name must contain 1–80 characters")
        if len(password) < 12:
            raise EnrollmentError("Password must contain at least 12 characters")
        if len(token) < 32 or len(token) > 256:
            raise EnrollmentError("Invitation is invalid or expired")

        credential_hash = _password_hasher.hash(password)
        principal_id = f"principal:{uuid4()}"
        credential_id = f"credential:{uuid4()}"
        now = datetime.now(UTC)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            invitation = connection.execute(
                """SELECT id, workspace_id, role, invited_by_principal_id, expires_at, consumed_at
                   FROM workspace_invitations WHERE token_hash = ?""",
                (self._digest(token),),
            ).fetchone()
            if invitation is None or invitation["consumed_at"] is not None:
                raise EnrollmentError("Invitation is invalid, expired, or already used")
            if datetime.fromisoformat(invitation["expires_at"]) <= now:
                raise EnrollmentError("Invitation is invalid, expired, or already used")
            inviter = connection.execute(
                """SELECT 1
                   FROM workspace_memberships AS m
                   JOIN principals AS p ON p.id = m.principal_id
                   WHERE m.workspace_id = ? AND m.principal_id = ?
                     AND m.role = 'owner' AND m.status = 'active'
                     AND p.kind = 'human' AND p.status = 'active'""",
                (invitation["workspace_id"], invitation["invited_by_principal_id"]),
            ).fetchone()
            if inviter is None:
                raise EnrollmentError("Invitation is no longer valid")
            if connection.execute(
                "SELECT 1 FROM principal_handles WHERE handle = ? COLLATE NOCASE",
                (normalized,),
            ).fetchone():
                raise EnrollmentError("Handle is already in use")

            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', ?)""",
                (principal_id, name, now.isoformat()),
            )
            connection.execute(
                "INSERT INTO principal_handles(handle, principal_id, created_at) VALUES (?, ?, ?)",
                (normalized, principal_id, now.isoformat()),
            )
            connection.execute(
                """INSERT INTO principal_credentials(
                       id, principal_id, credential_type, credential_hash,
                       created_at, updated_at, revoked_at
                   ) VALUES (?, ?, 'password', ?, ?, ?, NULL)""",
                (credential_id, principal_id, credential_hash, now.isoformat(), now.isoformat()),
            )
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, ?, 'active', ?)""",
                (f"membership:{uuid4()}", invitation["workspace_id"], principal_id,
                 invitation["role"], now.isoformat()),
            )
            consumed = connection.execute(
                """UPDATE workspace_invitations
                   SET consumed_at = ?, accepted_by_principal_id = ?
                   WHERE id = ? AND consumed_at IS NULL""",
                (now.isoformat(), principal_id, invitation["id"]),
            )
            if consumed.rowcount != 1:
                raise EnrollmentError("Invitation has already been used")
            self._record_audit_event(
                connection, now.isoformat(), "workspace_invitation_accepted",
                invitation["workspace_id"], principal_id,
            )
        return {"principal_id": principal_id, "handle": normalized,
                "workspace_id": invitation["workspace_id"], "role": invitation["role"]}

    def verify_handle_password(self, handle: str, password: str) -> str | None:
        normalized = handle.strip().lower()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT p.id, p.status, c.credential_hash, c.revoked_at
                   FROM principal_handles AS h
                   JOIN principals AS p ON p.id = h.principal_id
                   JOIN principal_credentials AS c ON c.principal_id = p.id
                   WHERE h.handle = ? COLLATE NOCASE AND c.credential_type = 'password'""",
                (normalized,),
            ).fetchone()
        if row is None or row["status"] != "active" or row["revoked_at"] is not None:
            return None
        try:
            return row["id"] if _password_hasher.verify(row["credential_hash"], password) else None
        except (VerifyMismatchError, InvalidHashError):
            return None

    def list_workspaces(self, principal_id: str) -> list[dict[str, str]]:
        """List only active workspace memberships for the authenticated principal."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT w.id AS workspace_id, w.name, w.kind, m.role
                   FROM workspace_memberships AS m
                   JOIN workspaces AS w ON w.id = m.workspace_id
                   WHERE m.principal_id = ? AND m.status = 'active'
                   ORDER BY w.created_at, w.id""",
                (principal_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_invitations(self, workspace_id: str, actor_id: str) -> list[dict[str, str | None]]:
        with self._connect() as connection:
            self._owner_required(connection, workspace_id, actor_id)
            rows = connection.execute(
                """SELECT id, role, created_at, expires_at, consumed_at
                   FROM workspace_invitations WHERE workspace_id = ?
                   ORDER BY created_at DESC""",
                (workspace_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_invitation(self, invitation_id: str, workspace_id: str, actor_id: str) -> bool:
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._owner_required(connection, workspace_id, actor_id)
            cursor = connection.execute(
                """UPDATE workspace_invitations SET consumed_at = ?
                   WHERE id = ? AND workspace_id = ? AND consumed_at IS NULL""",
                (now, invitation_id, workspace_id),
            )
            if cursor.rowcount:
                self._record_audit_event(
                    connection, now, "workspace_invitation_revoked", workspace_id, actor_id
                )
            return cursor.rowcount == 1


    def list_members(self, workspace_id: str, actor_id: str) -> list[dict[str, str]]:
        with self._connect() as connection:
            self._owner_required(connection, workspace_id, actor_id)
            rows = connection.execute(
                """SELECT p.id AS principal_id, p.display_name, p.status AS principal_status,
                          m.role, m.status AS membership_status, m.created_at
                   FROM workspace_memberships AS m
                   JOIN principals AS p ON p.id = m.principal_id
                   WHERE m.workspace_id = ?
                   ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END,
                            m.created_at, p.id""",
                (workspace_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_reviewer_capabilities(
        self, workspace_id: str, actor_id: str, target_principal_id: str
    ) -> list[dict[str, str]]:
        with self._connect() as connection:
            self._owner_required(connection, workspace_id, actor_id)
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
                (workspace_id, target_principal_id),
            ).fetchone()
            if target is None:
                raise EnrollmentError("Reviewer must have an active membership")
            rows = connection.execute(
                """SELECT id, capability, granted_at
                   FROM workspace_capability_grants
                   WHERE workspace_id = ? AND principal_id = ? AND revoked_at IS NULL
                   ORDER BY capability""",
                (workspace_id, target_principal_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def grant_reviewer_capability(
        self, workspace_id: str, actor_id: str, target_principal_id: str,
        capability: str,
    ) -> str:
        allowed = {"memory:approve", "conflicts:resolve", "claims:assess", "evidence:review"}
        if capability not in allowed:
            raise EnrollmentError("Unsupported reviewer capability")
        grant_id = f"grant:{uuid4()}"
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._owner_required(connection, workspace_id, actor_id)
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
                (workspace_id, target_principal_id),
            ).fetchone()
            if target is None:
                raise EnrollmentError("Reviewer must have an active membership")
            try:
                connection.execute(
                    """INSERT INTO workspace_capability_grants(
                           id, workspace_id, principal_id, capability,
                           granted_by_principal_id, granted_at, revoked_at
                       ) VALUES (?, ?, ?, ?, ?, ?, NULL)""",
                    (grant_id, workspace_id, target_principal_id, capability, actor_id, now),
                )
            except sqlite3.IntegrityError as exc:
                raise EnrollmentError("This reviewer capability is already active") from exc
            self._record_audit_event(
                connection, now, "reviewer_capability_granted", workspace_id, actor_id
            )
        return grant_id

    def revoke_reviewer_capability(
        self, workspace_id: str, actor_id: str, target_principal_id: str,
        grant_id: str,
    ) -> bool:
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._owner_required(connection, workspace_id, actor_id)
            cursor = connection.execute(
                """UPDATE workspace_capability_grants
                   SET revoked_at = ?, revoked_by_principal_id = ?
                   WHERE id = ? AND workspace_id = ? AND principal_id = ?
                     AND revoked_at IS NULL""",
                (now, actor_id, grant_id, workspace_id, target_principal_id),
            )
            if cursor.rowcount:
                self._record_audit_event(
                    connection, now, "reviewer_capability_revoked", workspace_id, actor_id
                )
        return cursor.rowcount == 1

    def update_membership(
        self,
        workspace_id: str,
        actor_id: str,
        target_principal_id: str,
        *,
        role: str,
        status: str,
    ) -> bool:
        if role not in _ROLES:
            raise EnrollmentError("Unsupported membership role")
        if status not in {"active", "suspended", "revoked"}:
            raise EnrollmentError("Unsupported membership status")
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._owner_required(connection, workspace_id, actor_id)
            target = connection.execute(
                """SELECT id, role, status FROM workspace_memberships
                   WHERE workspace_id = ? AND principal_id = ?""",
                (workspace_id, target_principal_id),
            ).fetchone()
            if target is None:
                return False
            if target["status"] == "revoked" and (
                status != "revoked" or role != target["role"]
            ):
                raise EnrollmentError(
                    "Revoked membership cannot be changed or reactivated; issue a new invitation"
                )
            if role == "owner" and target["role"] != "owner":
                raise EnrollmentError("Ownership transfer requires a dedicated workflow")
            if (
                target["role"] == "owner"
                and target["status"] == "active"
                and (role != "owner" or status != "active")
            ):
                # Count only owners whose principal is active as well as whose
                # membership is active. A suspended principal must not satisfy
                # the last-active-owner invariant.
                owners = connection.execute(
                    """SELECT COUNT(*)
                       FROM workspace_memberships AS membership
                       JOIN principals AS principal
                         ON principal.id = membership.principal_id
                       WHERE membership.workspace_id = ?
                         AND membership.role = 'owner'
                         AND membership.status = 'active'
                         AND principal.status = 'active'""",
                    (workspace_id,),
                ).fetchone()[0]
                if owners <= 1:
                    raise EnrollmentError("Workspace must retain at least one active owner")
            connection.execute(
                """UPDATE workspace_memberships SET role = ?, status = ?
                   WHERE id = ?""",
                (role, status, target["id"]),
            )
            if role != "reviewer" or status != "active":
                grants_table = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'workspace_capability_grants'"
                ).fetchone()
                revoked = 0
                if grants_table is not None:
                    revoked = connection.execute(
                        """UPDATE workspace_capability_grants
                           SET revoked_at = ?, revoked_by_principal_id = ?
                           WHERE workspace_id = ? AND principal_id = ? AND revoked_at IS NULL""",
                        (now, actor_id, workspace_id, target_principal_id),
                    ).rowcount
                if revoked:
                    self._record_audit_event(
                        connection, now,
                        "reviewer_capabilities_revoked_on_membership_change",
                        workspace_id, actor_id,
                    )
            self._record_audit_event(
                connection, now, "workspace_membership_updated", workspace_id, actor_id
            )
        return True


# HTTP adapters are intentionally thin: all enrollment and membership state
# transitions live in EnrollmentStore and remain transactionally enforced there.
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field


class InvitationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(pattern="^(owner|admin|editor|reviewer|viewer)$")
    lifetime_days: int = Field(default=7, ge=1, le=30)


class InvitationAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=32, max_length=256)
    handle: str = Field(min_length=3, max_length=32)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=1024)


class MembershipUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(pattern="^(owner|admin|editor|reviewer|viewer)$")
    status: str = Field(pattern="^(active|suspended|revoked)$")


class ReviewerCapabilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability: str = Field(pattern="^(memory:approve|conflicts:resolve|claims:assess|evidence:review)$")


class AccountLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=1, max_length=1024)


def build_enrollment_router(
    enrollment: EnrollmentStore,
    auth_store,
    *,
    session_cookie: str,
    session_max_age: int,
) -> APIRouter:
    router = APIRouter()

    def require_owner_session(request: Request) -> tuple[str, str]:
        if not request.state.auth_session_token:
            raise HTTPException(status_code=403, detail="Browser owner session required")
        if request.state.workspace_role != "owner":
            raise HTTPException(status_code=403, detail="Active workspace owner required")
        return request.state.principal_id, request.state.workspace_id

    @router.get("/auth/workspaces")
    def list_current_workspaces(request: Request) -> dict:
        principal_id = getattr(request.state, "principal_id", None)
        if not principal_id:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": enrollment.list_workspaces(principal_id)}

    @router.get("/auth/session")
    def current_session(request: Request) -> dict[str, str]:
        principal_id = getattr(request.state, "principal_id", None)
        workspace_id = getattr(request.state, "workspace_id", None)
        role = getattr(request.state, "workspace_role", None)
        if not principal_id or not workspace_id or not role:
            raise HTTPException(status_code=401, detail="Authenticated workspace session required")
        return {
            "principal_id": principal_id,
            "workspace_id": workspace_id,
            "role": role,
        }

    @router.post("/auth/invitations", status_code=201)
    def create_invitation(
        payload: InvitationCreateRequest, request: Request
    ) -> dict[str, str]:
        actor_id, workspace_id = require_owner_session(request)
        try:
            return enrollment.create_invitation(
                workspace_id, actor_id, payload.role,
                lifetime=timedelta(days=payload.lifetime_days),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except EnrollmentError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/auth/invitations")
    def list_invitations(request: Request) -> dict:
        actor_id, workspace_id = require_owner_session(request)
        try:
            return {"items": enrollment.list_invitations(workspace_id, actor_id)}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.delete("/auth/invitations/{invitation_id}")
    def revoke_invitation(invitation_id: str, request: Request) -> dict[str, bool]:
        actor_id, workspace_id = require_owner_session(request)
        try:
            revoked = enrollment.revoke_invitation(
                invitation_id, workspace_id, actor_id
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"revoked": revoked}

    @router.post("/auth/invitations/accept", status_code=201)
    def accept_invitation(payload: InvitationAcceptRequest) -> dict[str, str]:
        try:
            return enrollment.accept_invitation(
                payload.token, payload.handle, payload.display_name, payload.password
            )
        except EnrollmentError as exc:
            # Do not let the public endpoint reveal whether a token exists,
            # expired, was revoked/consumed, or failed a later enrollment check.
            raise HTTPException(
                status_code=400, detail="Invitation cannot be accepted"
            ) from exc

    @router.get("/auth/members")
    def list_members(request: Request) -> dict:
        actor_id, workspace_id = require_owner_session(request)
        try:
            return {"items": enrollment.list_members(workspace_id, actor_id)}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.patch("/auth/members/{principal_id}")
    def update_member(
        principal_id: str, payload: MembershipUpdateRequest, request: Request
    ) -> dict[str, bool]:
        actor_id, workspace_id = require_owner_session(request)
        try:
            updated = enrollment.update_membership(
                workspace_id, actor_id, principal_id,
                role=payload.role, status=payload.status,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except EnrollmentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"updated": updated}

    @router.get("/auth/members/{principal_id}/capabilities")
    def list_member_capabilities(principal_id: str, request: Request) -> dict:
        actor_id, workspace_id = require_owner_session(request)
        try:
            return {"items": enrollment.list_reviewer_capabilities(
                workspace_id, actor_id, principal_id
            )}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except EnrollmentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/auth/members/{principal_id}/capabilities", status_code=201)
    def grant_member_capability(
        principal_id: str, payload: ReviewerCapabilityRequest, request: Request
    ) -> dict[str, str]:
        actor_id, workspace_id = require_owner_session(request)
        try:
            grant_id = enrollment.grant_reviewer_capability(
                workspace_id, actor_id, principal_id, payload.capability
            )
            return {"id": grant_id, "capability": payload.capability}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except EnrollmentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.delete("/auth/members/{principal_id}/capabilities/{grant_id}")
    def revoke_member_capability(
        principal_id: str, grant_id: str, request: Request
    ) -> dict[str, bool]:
        actor_id, workspace_id = require_owner_session(request)
        try:
            revoked = enrollment.revoke_reviewer_capability(
                workspace_id, actor_id, principal_id, grant_id
            )
            return {"revoked": revoked}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/auth/login/account")
    def login_account(
        payload: AccountLoginRequest, request: Request, response: Response
    ) -> dict[str, str]:
        remote_host = request.client.host if request.client else "unknown"
        ip_bucket = "ip:" + hashlib.sha256(remote_host.encode("utf-8")).hexdigest()
        handle_bucket = "handle:" + hashlib.sha256(
            payload.handle.strip().lower().encode("utf-8")
        ).hexdigest()
        buckets = (handle_bucket, ip_bucket)
        retry_after = auth_store.consume_login_attempts(buckets)
        if retry_after:
            auth_store.record_audit_event("login_rate_limited", handle_bucket)
            raise HTTPException(
                status_code=429,
                detail="Too many login attempts; try again later",
                headers={"Retry-After": str(retry_after)},
            )
        principal_id = enrollment.verify_handle_password(payload.handle, payload.password)
        if principal_id is None:
            auth_store.record_audit_event("login_failed", handle_bucket)
            raise HTTPException(status_code=401, detail="Invalid credentials")
        for bucket in buckets:
            auth_store.clear_login_failures(bucket)
        auth_store.record_audit_event("login_succeeded", principal_id)
        session_token, csrf_token = auth_store.create_session(principal_id)
        response.set_cookie(
            session_cookie,
            session_token,
            max_age=session_max_age,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            path="/",
        )
        return {"authenticated": "true", "csrf_token": csrf_token}

    return router
