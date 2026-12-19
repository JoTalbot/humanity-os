# Workspace onboarding and membership execution contract

Status: implementation contract for the 0.3c delivery slice. This document does not enable additional accounts or relax the current non-owner API deny gate.

## 1. Scope and explicit non-goals

0.3c introduces local multi-principal account enrollment through owner-created workspace invitations, authenticated account selection, membership administration, and a workspace switcher.

Included:
- single-use, expiring invitations created only by an active workspace Owner;
- local account enrollment from a valid invitation;
- principal-aware login and logout while preserving existing owner login compatibility;
- owner-controlled membership role changes, suspension, revocation, and invitation revocation;
- a workspace list/switcher based only on active memberships;
- append-only audit events for invitation and membership lifecycle operations;
- server-side authorization tests for every new route.

Not included:
- public registration, email-based account discovery, password recovery, MFA, remote hosting, federation, or public workspaces;
- automatic invitation delivery or external notifications;
- any weakening of the current non-owner `/v1/*` deny gate before the complete acceptance suite passes.

The service remains loopback-only. Invitations are local capabilities, not proof of a verified external identity.

## 2. Enrollment and invitation contract

An invitation is created by an active Owner of the target workspace. Admin, Editor, Reviewer, and Viewer cannot create invitations. Invitation creation must verify the inviter's current membership and Owner role inside the same transaction that writes the invitation.

Required invitation fields:
- opaque stable invitation ID;
- target workspace ID;
- cryptographic token digest (never the raw token);
- role to grant on acceptance;
- creator principal ID;
- creation, expiry, acceptance, and revocation timestamps;
- accepted principal ID, nullable until consumed.

Token requirements:
- generate at least 256 bits of cryptographically secure randomness;
- return the raw token exactly once to the creating Owner;
- store only a one-way SHA-256 digest of the token;
- compare digests using constant-time comparison where applicable;
- never log or include the raw token in audit events, errors, analytics, or exports;
- expire invitations and reject expired, revoked, already-consumed, or unknown tokens with indistinguishable public errors;
- consume the invitation and create the principal, credential, membership, and audit event atomically;
- concurrent acceptance attempts must result in exactly one successful enrollment.

Initial invited roles are Editor, Reviewer, and Viewer. Owner cannot be granted through an invitation. Admin elevation is a separate explicit Owner action after enrollment. Ownership transfer must use a dedicated atomic workflow that preserves at least one active Owner.

Invitation lifetime must be bounded. The exact default lifetime is a configuration constant with a conservative default and a documented maximum; it must not be caller-controlled without an upper bound.

The first implementation displays a one-time invitation URL to the Owner for manual out-of-band sharing. No email, messaging, or external notification integration is introduced.

## 3. Local account identity and login

The current schema already has principal-scoped password credentials and principal-bound sessions, but the login UI and password verification are owner-specific. The 0.3c implementation must add a stable, unique local login handle for each human principal.

- Normalize handles consistently before uniqueness checks.
- Reject blank, overlong, and control-character-containing handles.
- Do not use display names as authentication identifiers.
- Do not require an email address or phone number.
- Passwords continue to use Argon2id; plaintext passwords are never persisted.
- Login throttling must be keyed so that changing the handle or source bucket cannot trivially bypass limits.
- Session creation must bind the authenticated principal; workspace membership is resolved on every request, not frozen into the session.
- Password changes revoke the principal's sessions. The existing owner password-change flow remains owner-only.
- Existing local-owner credentials and sessions must remain compatible; migration must not reset the owner's password.

## 4. Membership administration

Only an active Owner may:
- list workspace members and pending invitations;
- create or revoke invitations;
- change a member's role;
- suspend or revoke a member;
- restore a suspended membership;
- grant or revoke explicit Reviewer capabilities;
- promote an existing member to Admin, subject to audit and last-owner invariants.

The service must reject:
- self-promotion;
- role changes by non-owners;
- removing, suspending, or demoting the last active Owner;
- duplicate active membership for the same principal/workspace;
- reactivation of a revoked membership without a deliberate new invitation/acceptance path;
- changes against a workspace where the acting principal is no longer an active Owner.

Membership revocation and suspension take effect on the next request, including requests made with an existing valid browser session. A session is an identity credential, not a durable workspace permission.

## 5. Workspace selection and privacy

The workspace switcher lists only workspaces with an active membership for the authenticated principal. A requested workspace ID must be revalidated server-side on every request. The selected workspace is a navigation preference, never an authorization grant.

- No workspace is selected by trusting an arbitrary client-supplied ID.
- If a principal has one active membership, the server may select it as the default.
- If a principal has multiple active memberships, require explicit selection and return a clear selection-required response when absent.
- Switching workspace must not copy, merge, or expose data.
- Personal-private resources remain visible only to their author by default. Owner/Admin do not receive implicit inspection rights.
- Workspace exports, searches, document reads, agent tools, citations, and history remain scoped to the selected authorized workspace.

## 6. Proposed API surface

Route names may be adjusted to match existing conventions, but semantics and authorization are binding:

- `POST /v1/auth/login` — authenticate by local handle and password.
- `POST /v1/auth/logout` — revoke the current session.
- `GET /v1/auth/me` — return the current principal's safe profile and active workspace memberships.
- `GET /v1/workspaces` — list only active memberships.
- `POST /v1/workspaces/{workspace_id}/invitations` — Owner-only invitation creation; return raw URL once.
- `GET /v1/workspaces/{workspace_id}/invitations` — Owner-only pending invitation metadata, never token material.
- `DELETE /v1/workspaces/{workspace_id}/invitations/{invitation_id}` — Owner-only revocation.
- `POST /v1/invitations/accept` — consume a valid invitation and enroll one principal.
- `GET /v1/workspaces/{workspace_id}/members` — Owner-only member listing.
- `PATCH /v1/workspaces/{workspace_id}/members/{principal_id}` — Owner-only role/status update with last-owner protection.
- `POST /v1/workspaces/select` — select a workspace only after active membership validation.

All mutation routes require the existing CSRF protection when cookie-authenticated, strict request models, bounded inputs, and audit events. Error responses must not reveal whether an invitation token was valid, expired, revoked, or previously consumed.

## 7. Data migration and transaction design

Use an additive, versioned SQLite migration. Do not rewrite existing domain rows, portable export schema, revision history, or legacy owner credentials.

Recommended invitation table constraints:
- primary key on invitation ID;
- unique token digest;
- foreign keys to workspace and creator principal;
- constrained role enum excluding Owner;
- nullable accepted principal and lifecycle timestamps;
- checks preventing accepted and revoked states from coexisting;
- indexes for workspace/status/expiry lookup.

Enrollment transaction:
1. Begin an immediate write transaction.
2. Resolve the token digest and lock the matching invitation row.
3. Verify pending state, expiry, workspace active state, and creator/role invariants.
4. Validate the normalized local handle is unused.
5. Insert principal and Argon2id credential metadata.
6. Insert active membership with the invited role.
7. Mark the invitation consumed and bind the accepted principal.
8. Append audit metadata without token or password material.
9. Commit; on any failure, roll back every step.

The migration must be idempotent and safe on fresh and existing databases. Legacy owner login must remain usable after migration. No secrets are added to portable workspace exports.

## 8. Mandatory acceptance tests

### Invitation lifecycle
- Owner can create a bounded, expiring invitation.
- Non-owner roles cannot create invitations.
- Raw token is returned once and never stored.
- Unknown, expired, revoked, and consumed tokens fail without distinguishable responses.
- Two concurrent acceptance attempts create exactly one principal and membership.
- Failed enrollment leaves no orphan principal, credential, or membership.
- Revoked invitation cannot be accepted.
- Invitation metadata endpoints never disclose token digests or raw tokens.

### Identity and sessions
- Existing owner login/password remains valid after migration.
- Two principals can authenticate independently.
- Sessions resolve the correct principal and are revoked on password change/logout.
- Login throttling cannot be bypassed by handle casing or trivial handle variation.
- A suspended principal cannot create or use a session.
- No password, token, or credential hash appears in responses or audit events.

### Membership and workspace boundaries
- Owner can manage members; Admin/Editor/Reviewer/Viewer cannot.
- Last active Owner cannot be removed, suspended, or demoted.
- Role changes take effect on the next request.
- Revocation takes effect despite an existing session.
- Workspace list and switch reject non-member workspace IDs.
- A principal cannot use resource IDs, search, cursors, exports, citations, document references, or agent tools to cross workspace boundaries.
- Personal-private records remain author-only, including for Owner/Admin unless an explicit future policy grant exists.

### Compatibility and release boundary
- Fresh database migration succeeds.
- Populated legacy database migration preserves owner credential, record IDs, content, provenance, and revision history.
- Re-running migration is safe.
- Existing owner-only UI and API behavior remains functional.
- Non-owner API access stays denied until all tests above and the broader route/store matrix pass.
- The service remains loopback-only; no public registration or remote deployment is enabled.

## 9. Delivery order

1. Add schema migration and invitation store with atomic lifecycle operations.
2. Add principal handle and multi-principal authentication while preserving owner compatibility.
3. Add invitation acceptance and Owner-only membership API.
4. Add workspace list/select API and UI.
5. Add member/invitation management UI.
6. Add cross-workspace and role-matrix regression tests.
7. Only after the complete acceptance matrix passes, propose a separate change to relax the non-owner API deny gate. Do not combine that gate removal with initial enrollment implementation.

## 10. Exit criteria

0.3c is complete only when every mandatory acceptance test passes on the exact PR head, migration compatibility is demonstrated, no secrets are exposed, and the owner can create an invitation, enroll a second local principal, assign/revoke membership, and switch between authorized workspaces without cross-workspace disclosure.

This contract does not certify production readiness and does not authorize remote or hosted deployment.
