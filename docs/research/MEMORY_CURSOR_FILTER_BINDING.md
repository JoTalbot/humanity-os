The v4 prototype authenticates the full cursor and supports key rotation, but
a valid token remains replayable for as long as its signing key remains in
the verifier keyring. Key retirement is a coarse revocation mechanism and
does not provide a bounded exposure window for an individual leaked cursor.

The research-only `research_prototypes/memory_cursor_v5_expiring.py` adds
signed integer `iat` and `exp` claims. Issuance requires a positive TTL no
greater than one hour (default 15 minutes); verification receives an explicit
clock value for deterministic tests and independently enforces a verifier
maximum TTL. It rejects future-issued, expired, overlong, malformed, and
wrong-scope tokens while preserving HMAC-SHA-256, key IDs/keyrings, and
constant-time MAC comparison. The prototype remains disconnected from
production request handling.

Focused tests cover the valid interval, the exact expiry boundary, future
issuance, verifier-side maximum lifetime, invalid issuer TTLs, scope mismatch,
and key removal. Production adoption still requires an operational clock
skew policy, key provisioning/rotation, and a decision on whether cursor
expiry should be absolute or sliding. Short TTLs can interrupt long-running
pagination, so clients need a documented restart behavior. Expiry is not
authorization: all SQL workspace, principal, and resource-visibility
predicates remain mandatory.


## Bounded payload follow-up

A final issuer/verifier consistency check found that v5 bounded the encoded
token on decode but did not bound payload size during issuance. Large but
otherwise valid identifier strings could therefore produce a token that the
same prototype would reject on its next decode. The reference now enforces a
6,000-byte canonical payload ceiling at both boundaries, while retaining the
8,192-character token ceiling. The issuer regression verifies that oversized
scope data fails closed before a token is returned.

This is a prototype robustness bound, not a production wire-format decision.
Production limits should be derived from actual identifier contracts and
documented API response behavior; callers should receive a stable invalid-
cursor response rather than a server error.

Decision: implement

Implement the query-bound, authenticated, expiring cursor design as a
research-approved direction only. This PR contributes reference prototypes
and evidence; production adoption remains gated on API/identifier contracts,
clock-skew and key-management policy, client restart semantics, and a separate
production implementation review. Existing SQL authorization predicates
remain required.
