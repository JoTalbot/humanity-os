"""Research-only canonical binding for KnowledgeStore search filters.

This helper is deliberately not imported by production code. A digest binds a
cursor to a query shape; it is not an authenticator or an authorization check.
"""

from __future__ import annotations

import hashlib
import json


def knowledge_query_scope_digest(query: str | None) -> str:
    """Return a stable digest for the exact effective KnowledgeStore query.

    KnowledgeStore.list currently treats None and the empty string as no filter
    and otherwise passes the query verbatim to SQLite LIKE. Preserve that
    behavior: do not trim, lowercase, or Unicode-normalize the query here.
    """
    effective_query = query if query else None
    canonical = json.dumps(
        {"collection": "knowledge", "query": effective_query},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
