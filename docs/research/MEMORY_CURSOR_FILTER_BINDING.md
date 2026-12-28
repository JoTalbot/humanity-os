# Memory pagination cursor filter/collection binding

Decision: implement

## Research question
Does the Memory API reject a cursor when it is replayed with a different
status filter or against the other Memory collection?

## Code-path finding
The current cursor envelope is version 2 and carries only the timestamp,
record ID, workspace ID, and principal ID. `_decode_cursor` validates the
workspace and principal, but it receives neither a collection identifier nor
the active status filter.

Both `MemoryStore.list_proposals_page` and
`MemoryStore.list_memories_page` decode the same envelope and then apply
the decoded timestamp/ID as a keyset boundary. Their SQL predicates
independently apply the requested status and workspace. The proposals
endpoint sorts by `(created_at DESC, id DESC)`; the memory library sorts by
`(updated_at DESC, id DESC)`.

This means the existing workspace/principal binding protects those two
dimensions, but does not bind the cursor to the query that produced it.

## Reproduction probe
`benchmarks/probe_memory_cursor_filter_binding.py` creates a disposable
application database and exercises the real `MemoryStore` methods:

1. Create two approved and two still-pending proposals with controlled,
   distinct `created_at` positions.
2. Request the first pending page and retain its cursor.
3. Reuse that cursor for the approved-proposal filter, then compare the
   returned IDs with a fresh approved listing.
4. Reuse the proposal cursor against the active-memory collection and compare
   with a fresh active-memory listing.
5. Generate a cursor from the active-memory collection and replay it against
   approved proposals, recording whether the cross-collection token is
   accepted.

The probe asserts that the status-filter replay and proposal-to-memory replay
omit rows. It also asserts that the reverse memory-to-proposal replay is
accepted, even though the token came from a different collection. This
direction is not expected to omit rows in this fixture because memory
`updated_at` values are newer than proposal `created_at` values; that
asymmetry is important evidence that a shared cursor format is not
query-bound. The probe uses only a temporary database; it does not alter
production code, defaults, schemas, or user data.

## Candidate v3 reference prototype
`research_prototypes/memory_cursor_v3_scope.py` is an isolated reference
implementation; it is not imported by application code. It keeps workspace
and principal binding and adds a SHA-256 digest over canonical JSON containing
the collection identifier and normalized status filter. Status normalization
uses whitespace trimming and case-folding, while `None` remains distinct
from a named status. Decoding rejects a legacy v2 envelope and rejects a
collection, filter, workspace, or principal mismatch with the same generic
invalid-cursor error.

The digest is a query-identity check, not a signature or authorization
mechanism. The current cursor format is likewise an opaque encoding rather
than a cryptographic integrity guarantee. Production adoption must preserve
the existing SQL authorization predicates and should not treat this digest
as a substitute for authentication or tenant isolation.

Focused prototype tests cover:
- same-scope continuation with equivalent normalized status spelling;
- status-filter and collection mismatch rejection;
- workspace and principal mismatch rejection;
- legacy v2 and malformed token rejection.

## Expected interpretation
A cursor is a continuation token for a particular ordered query, not merely
a timestamp bookmark. A cursor from one filter/collection must not silently
truncate another query. This is a completeness/correctness concern; the
workspace and principal SQL predicates remain independently enforced, so
this finding is not evidence of cross-workspace or cross-principal data
exposure.

The original runtime probe and the v3 reference tests are CI-backed. Their
results must be observed on the exact CI head before treating this expanded
batch as validated.

## Candidate production remediation
Version the cursor envelope again and include a stable collection identifier
plus the normalized filter value (or a canonical query-scope digest). Require
both to match during decoding. Preserve the existing workspace/principal
checks and SQL authorization predicates. A mismatched cursor should fail
closed with the existing invalid-cursor response (HTTP 400).

Additional production acceptance cases:
- pending-review proposal cursor reused with approved/rejected filter: reject;
- active-memory cursor reused with archived filter: reject;
- proposal cursor reused for memory collection, and vice versa: reject;
- same collection, filter, workspace, and principal: normal pagination still
  returns every row exactly once;
- workspace/principal mismatch: existing rejection behavior remains intact.

## Limits
This is a research finding, reproduction harness, and reference prototype,
not a production fix. The prototype does not establish token authenticity
and is not wired into application request handling. Agent 4 retains
integration authority; no production source, shared board, or other agent
branch is modified by this PR.


## Cursor tampering boundary

The v3 reference prototype binds a token to a collection and normalized status
filter, but it deliberately does not authenticate the timestamp or record ID.
Because the envelope is only base64-encoded JSON and the scope digest is
unkeyed, a caller can alter the keyset boundary while retaining a valid scope
digest. The regression suite records this limitation explicitly: scope binding
prevents accidental cross-query replay, but it is not an integrity control.

If cursor tampering is in scope for a deployment threat model, production
tokens need an authenticated envelope (for example, HMAC over the complete
canonical payload using a server-held, rotatable key), with constant-time
verification and a defined key-rotation/expiry policy. This is separate from
the collection/filter binding change. SQL workspace, principal, and resource
visibility predicates must remain authoritative even after token
authentication. No production security claim should be based on the unkeyed
prototype.


## Authenticated v4 reference prototype

The follow-up prototype in `research_prototypes/memory_cursor_v4_hmac.py`
addresses the separate integrity question using HMAC-SHA-256 over the entire
canonical JSON payload. It carries a key identifier (`kid`), collection,
normalized status, workspace, principal, timestamp, and record ID. Verification
uses `hmac.compare_digest`; decoding rejects unknown keys, malformed or
duplicate-key JSON, altered boundaries, altered scope, and unexpected fields.
The decoder accepts a keyring so an operator can retain old verification keys
during rotation while issuing new cursors with the active key.

The associated tests prove that timestamp and record-ID edits fail signature
verification, that collection/filter/tenant/principal scope is enforced, and
that a token signed by a retired key fails after that key is removed. The
prototype requires at least 256-bit key material and uses only the Python
standard library. It is research-only and is not imported by production
request handling.

The follow-up also hardens parser structure independently of MAC verification:
even a correctly signed payload is rejected when required fields have the wrong
JSON types, the key identifier is empty, or duplicate JSON object keys occur.
This guards against malformed tokens produced by a faulty or inconsistent
trusted signer; authentication alone does not guarantee a well-formed envelope.
The regression tests sign malformed payloads with the test key to exercise this
boundary rather than relying only on unauthenticated attacker input.

Production adoption still needs an explicit key provisioning/rotation policy,
token expiry policy, and deployment threat-model review. HMAC authenticates
the cursor payload; it does not authorize access to records. Existing SQL
workspace, principal, and resource-visibility predicates remain mandatory.


## Expiring authenticated v5 follow-up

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
