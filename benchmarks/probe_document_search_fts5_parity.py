"""Check FTS5 trigram candidate parity against the real DocumentStore.search(). 

This is a research-only integration probe. It builds an ephemeral shadow FTS5
index over real DocumentStore rows and compares ordered result payloads. It
never modifies production schema or runtime code.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import tempfile
from pathlib import Path

from humanity_os.documents import DocumentStore

TERM_RE = re.compile(r"[\w-]{2,}", re.UNICODE)
ALICE = "principal:fts-alice"
BOB = "principal:fts-bob"
WORKSPACE_A = "workspace:fts-a"
WORKSPACE_B = "workspace:fts-b"


def create_authorship_registry(database: Path) -> None:
    """Install the smallest real-shaped registry before DocumentStore setup."""
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE resource_authorship (
                resource_type TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                actor_kind TEXT NOT NULL,
                actor_id TEXT,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(resource_type, resource_id)
            )"""
        )


def add_fixture(
    store: DocumentStore,
    database: Path,
    *,
    filename: str,
    content: str,
    workspace_id: str = WORKSPACE_A,
    visibility: str = "workspace",
    actor_id: str = ALICE,
    created_at: str,
    remove_chunk_authorship: bool = False,
) -> str:
    document = store.create(
        filename, content, workspace_id=workspace_id, actor_id=actor_id
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE documents SET created_at = ? WHERE id = ?",
            (created_at, document["id"]),
        )
        if visibility == "workspace":
            connection.execute(
                """UPDATE resource_authorship SET visibility = 'workspace'
                   WHERE resource_type = 'documents' AND resource_id = ?""",
                (document["id"],),
            )
            connection.execute(
                """UPDATE resource_authorship SET visibility = 'workspace'
                   WHERE resource_type = 'document_chunks' AND resource_id IN (
                       SELECT id FROM document_chunks WHERE document_id = ?
                   )""",
                (document["id"],),
            )
        if remove_chunk_authorship:
            connection.execute(
                """DELETE FROM resource_authorship
                   WHERE resource_type = 'document_chunks' AND resource_id = (
                       SELECT id FROM document_chunks
                       WHERE document_id = ? ORDER BY ordinal LIMIT 1
                   )""",
                (document["id"],),
            )
    return document["id"]


def build_shadow_index(database: Path) -> None:
    """Build an ephemeral trigram index; no production tables are changed."""
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE chunk_search_map (id INTEGER PRIMARY KEY, chunk_id TEXT UNIQUE NOT NULL)"
        )
        connection.execute(
            "CREATE VIRTUAL TABLE chunk_search USING fts5(content, tokenize='trigram')"
        )
        rows = connection.execute(
            "SELECT id, content FROM document_chunks ORDER BY id"
        ).fetchall()
        for row_id, (chunk_id, content) in enumerate(rows, start=1):
            connection.execute(
                "INSERT INTO chunk_search_map(id, chunk_id) VALUES (?, ?)",
                (row_id, chunk_id),
            )
            connection.execute(
                "INSERT INTO chunk_search(rowid, content) VALUES (?, ?)",
                (row_id, content.casefold()),
            )


def terms_for(query: str) -> list[str]:
    return TERM_RE.findall(query.casefold())[:12]


def fts_search(
    database: Path,
    query: str,
    *,
    limit: int,
    workspace_id: str | None,
    principal_id: str,
) -> tuple[list[dict], str, int]:
    # Preserve DocumentStore.search() validation order and edge behavior.
    if workspace_id is None:
        return [], "workspace-none", 0
    if not 1 <= limit <= 50:
        raise ValueError("Search limit must be between 1 and 50")
    terms = terms_for(query)
    if not terms:
        raise ValueError("Search query must contain at least one word")
    if any(len(term) < 3 for term in terms):
        # Trigram MATCH cannot safely narrow a term shorter than 3 code points.
        store = DocumentStore(database)
        return (
            store.search(
                query, limit=limit, workspace_id=workspace_id,
                principal_id=principal_id,
            ),
            "production-scan-fallback",
            0,
        )

    expression = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
    sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                    d.content_hash AS document_hash, d.created_at,
                    c.id AS chunk_id, c.ordinal, c.start_offset, c.end_offset,
                    c.content_hash AS chunk_hash, c.content AS excerpt
             FROM chunk_search
             JOIN chunk_search_map m ON m.id = chunk_search.rowid
             JOIN document_chunks c ON c.id = m.chunk_id
             JOIN documents d ON d.id = c.document_id
             WHERE chunk_search MATCH ?
               AND d.workspace_id = ? AND c.workspace_id = ?"""
    params: list[object] = [expression, workspace_id, workspace_id]
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Match the production store's migrated-database and principal checks.
        # A table-existence check alone would silently bypass fail-closed behavior
        # when a migrated database loses the authorship registry.
        has_authorship = DocumentStore._has_authorship_registry(
            connection, principal_id
        )
        if has_authorship:
            sql += """ AND EXISTS (
                SELECT 1 FROM resource_authorship a
                WHERE a.resource_type = 'documents' AND a.resource_id = d.id
                  AND a.workspace_id = d.workspace_id
                  AND (a.visibility != 'personal_private'
                       OR (a.actor_kind = 'human' AND a.actor_id = ?))
            ) AND EXISTS (
                SELECT 1 FROM resource_authorship a
                WHERE a.resource_type = 'document_chunks' AND a.resource_id = c.id
                  AND a.workspace_id = c.workspace_id
                  AND (a.visibility != 'personal_private'
                       OR (a.actor_kind = 'human' AND a.actor_id = ?))
            )"""
            params.extend((principal_id, principal_id))
        sql += " ORDER BY d.created_at DESC, c.ordinal ASC"

        results: list[dict] = []
        candidates = 0
        for row in connection.execute(sql, params):
            candidates += 1
            item = dict(row)
            if all(term in item["excerpt"].casefold() for term in terms):
                item.pop("created_at")
                results.append(item)
                if len(results) == limit:
                    break
    return results, "fts5-trigram", candidates



def assert_missing_registry_fails_closed() -> None:
    """Both paths must deny access when a migrated DB loses its registry."""
    with tempfile.TemporaryDirectory(prefix="humanity-fts-missing-authorship-") as directory:
        database = Path(directory) / "documents.sqlite3"
        store = DocumentStore(database)
        with sqlite3.connect(database) as connection:
            connection.execute(
                "CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)"
            )

        operations = (
            (
                "DocumentStore.search",
                lambda: store.search(
                    "common phrase", workspace_id=WORKSPACE_A, principal_id=BOB
                ),
            ),
            (
                "FTS candidate path",
                lambda: fts_search(
                    database, "common phrase", limit=20,
                    workspace_id=WORKSPACE_A, principal_id=BOB,
                ),
            ),
        )
        for label, operation in operations:
            try:
                operation()
            except PermissionError:
                continue
            raise AssertionError(
                f"{label} did not fail closed without resource_authorship"
            )


def assert_search_contract_validation(database: Path) -> None:
    """Keep FTS helper validation order and limits aligned with DocumentStore."""
    store = DocumentStore(database)

    # Production returns early for a missing workspace, before validating
    # either the limit or query. The candidate path must preserve that contract.
    expected = store.search("C++", limit=0, workspace_id=None, principal_id=BOB)
    actual, mode, candidates = fts_search(
        database, "C++", limit=0, workspace_id=None, principal_id=BOB
    )
    if expected != actual or actual != [] or mode != "workspace-none" or candidates != 0:
        raise AssertionError("workspace=None early-return contract mismatch")

    # For a real workspace, both implementations reject limits outside 1..50.
    for invalid_limit in (0, 51):
        for label, operation in (
            (
                "DocumentStore.search",
                lambda invalid_limit=invalid_limit: store.search(
                    "common phrase", limit=invalid_limit,
                    workspace_id=WORKSPACE_A, principal_id=BOB,
                ),
            ),
            (
                "FTS candidate path",
                lambda invalid_limit=invalid_limit: fts_search(
                    database, "common phrase", limit=invalid_limit,
                    workspace_id=WORKSPACE_A, principal_id=BOB,
                ),
            ),
        ):
            try:
                operation()
            except ValueError:
                continue
            raise AssertionError(
                f"{label} accepted out-of-range limit {invalid_limit}"
            )


def fixtures(database: Path) -> DocumentStore:
    create_authorship_registry(database)
    store = DocumentStore(database)
    cases = [
        ("ascii.txt", "A common phrase and a rarealpha marker."),
        ("ukrainian.txt", "КИЇВ зберігає джерела знань."),
        ("casefold.txt", "The Straße has a café near İstanbul."),
        ("hyphen.txt", "A state-of-the-art alpha-beta design."),
        ("underscore.txt", "A foo_bar identifier and quoted terms."),
        ("operators.txt", "ORANGE AND NOT NEAR are ordinary stored words."),
        ("punctuation.txt", "C++ and a+b are punctuation-heavy examples."),
        ("substring.txt", "A partial result contains art inside a word."),
        ("combining.txt", "A decomposed cafe\u0301 marker."),
        ("emoji.txt", "An emoji 😀 accompanies searchable text."),
        ("long-query.txt", "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"),
        ("short-term.txt", "id 42 is a short-token fallback example."),
    ]
    for index, (filename, content) in enumerate(cases, start=1):
        add_fixture(
            store, database, filename=filename,
            content=content + f" fixture-{index}",
            created_at=f"2026-01-{index:02d}T00:00:00+00:00",
        )

    # Same matching content in a different workspace must not leak into A.
    add_fixture(
        store, database, filename="other-workspace.txt",
        content="A common phrase and a rarealpha marker. other workspace",
        workspace_id=WORKSPACE_B, created_at="2026-02-01T00:00:00+00:00",
    )
    # A private document authored by Alice is not visible to Bob.
    add_fixture(
        store, database, filename="private.txt",
        content="A common phrase and a rarealpha marker. private",
        visibility="personal_private", created_at="2026-02-02T00:00:00+00:00",
    )
    # A missing chunk-authorship row must exclude the chunk from both paths.
    add_fixture(
        store, database, filename="orphan-chunk.txt",
        content="A common phrase and a rarealpha marker. orphan",
        remove_chunk_authorship=True, created_at="2026-02-03T00:00:00+00:00",
    )
    return store


def assert_non_finite_migration_version_fails_closed() -> None:
    """A non-finite SQLite REAL version must normalize to PermissionError."""
    from humanity_os.memory import MemoryStore

    with tempfile.TemporaryDirectory(prefix="humanity-invalid-migration-version-") as directory:
        database = Path(directory) / "damaged.sqlite3"
        with sqlite3.connect(database) as connection:
            connection.execute(
                "CREATE TABLE schema_migrations (version REAL, name TEXT)"
            )
            connection.execute(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                (float("inf"), "unexpected_future_migration"),
            )

        with sqlite3.connect(database) as connection:
            connection.row_factory = sqlite3.Row
            try:
                MemoryStore._require_event_authorship_registry(connection)
            except PermissionError:
                return
        raise AssertionError(
            "non-finite migration version escaped the fail-closed PermissionError boundary"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limits", default="1,5,20,50")
    args = parser.parse_args()
    limits = [int(value) for value in args.limits.split(",")]
    if not limits or any(not 1 <= value <= 50 for value in limits):
        parser.error("--limits must be comma-separated integers from 1 to 50")

    queries = [
        "common phrase",
        "rarealpha marker",
        "київ джерела",
        "STRASSE café",
        "state-of-the-art alpha-beta",
        "foo_bar quoted",
        "ORANGE AND NOT NEAR",
        "---",
        "C++",
        "a+b",
        "art",
        "café",
        "cafe\u0301",
        "emoji searchable",
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu",
        "id 42",
        "nonexistent marker",
    ]
    assert_missing_registry_fails_closed()
    assert_non_finite_migration_version_fails_closed()

    with tempfile.TemporaryDirectory(prefix="humanity-fts-parity-") as directory:
        database = Path(directory) / "documents.sqlite3"
        store = fixtures(database)
        build_shadow_index(database)
        assert_search_contract_validation(database)
        reports = []
        for query in queries:
            for limit in limits:
                try:
                    expected = store.search(
                        query, limit=limit, workspace_id=WORKSPACE_A,
                        principal_id=BOB,
                    )
                except ValueError as exc:
                    try:
                        fts_search(
                            database, query, limit=limit,
                            workspace_id=WORKSPACE_A, principal_id=BOB,
                        )
                    except ValueError:
                        reports.append({
                            "query": query, "limit": limit,
                            "parity": True, "mode": "same-validation-error",
                        })
                        continue
                    raise AssertionError(
                        f"FTS accepted query rejected by DocumentStore: {query!r}"
                    ) from exc

                actual, mode, candidates = fts_search(
                    database, query, limit=limit,
                    workspace_id=WORKSPACE_A, principal_id=BOB,
                )
                expected_ids = [item["chunk_id"] for item in expected]
                actual_ids = [item["chunk_id"] for item in actual]
                if actual_ids != expected_ids:
                    raise AssertionError(
                        f"ordered result mismatch query={query!r} limit={limit}: "
                        f"DocumentStore={expected_ids!r} FTS={actual_ids!r}"
                    )
                if actual != expected:
                    raise AssertionError(
                        f"result payload mismatch query={query!r} limit={limit}"
                    )
                reports.append({
                    "query": query, "limit": limit, "parity": True,
                    "mode": mode, "candidate_rows_examined": candidates,
                    "result_count": len(expected),
                })

        print(json.dumps({
            "probe": "actual-DocumentStore.search-vs-ephemeral-FTS5",
            "sqlite_version": sqlite3.sqlite_version,
            "query_count": len(queries),
            "limit_count": len(limits),
            "comparisons": len(reports),
            "all_parity_assertions_passed": all(row["parity"] for row in reports),
            "workspace_scope": WORKSPACE_A,
            "principal": BOB,
            "fixtures": [
                "workspace-visible documents",
                "different workspace exclusion",
                "personal-private document exclusion",
                "missing chunk-authorship exclusion",
                "ASCII, Ukrainian, Unicode casefold, hyphen, underscore",
                "FTS operators, punctuation, combining mark, emoji",
                "substring collision, first-12-term cap, short-term fallback",
            ],
            "results": reports,
            "limitations": [
                "The FTS index is ephemeral and rebuilt from current rows; update/delete synchronization is not tested.",
                "This small fixture proves only enumerated parity, not corpus-level recall or production performance.",
                "No persistent schema, runtime search path, or production code is changed.",
                "The shadow index does not model multi-process concurrency or disk-backed index maintenance.",
            ],
        }, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
