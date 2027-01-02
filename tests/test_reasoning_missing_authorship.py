import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.reasoning import ReasoningComparisonQuery, ReasoningQuery


def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)


@pytest.mark.parametrize("damage", ["missing_registry", "invalid_v5_marker"])
@pytest.mark.parametrize("operation", ["run", "compare"])
def test_reasoning_writes_fail_closed_when_authorship_history_is_damaged(
    tmp_path, damage, operation
):
    database = tmp_path / f"reasoning-damaged-{damage}-{operation}.sqlite3"
    application = create_app(str(database))
    client = TestClient(application)

    claims = []
    for title in ("First reasoning source", "Second reasoning source"):
        created = client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": "A source-backed proposition.",
            "sources": [{
                "id": "source-1",
                "uri": "https://example.org/" + title.lower().replace(" ", "-"),
                "title": "Primary source",
                "publisher": "Example publisher",
            }],
            "evidence": [{
                "id": "evidence-1",
                "source_id": "source-1",
                "relation": "supports",
                "excerpt": "A short supporting excerpt.",
                "locator": "page 2",
            }],
        })
        assert created.status_code == 201
        claim = client.post("/v1/claims", json={
            "knowledge_id": created.json()["id"],
            "statement": f"{title} proposition",
            "scope": "test-scope",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        })
        assert claim.status_code == 201
        claims.append(claim.json()["id"])

    with sqlite3.connect(database) as connection:
        if damage == "missing_registry":
            connection.execute("DROP TABLE resource_authorship")
        else:
            connection.execute(
                "UPDATE schema_migrations SET name = 'renamed_authorship_registry' "
                "WHERE version = 5"
            )
        assert connection.execute("SELECT COUNT(*) FROM reasoning_runs").fetchone()[0] == 0

    with pytest.raises(PermissionError, match="Reasoning runs require an intact"):
        if operation == "run":
            application.state.reasoning_engine.run(
                ReasoningQuery(
                    query="Explain the source-backed proposition",
                    root_claim_id=claims[0],
                ),
                actor="owner",
            )
        else:
            application.state.reasoning_engine.compare(
                ReasoningComparisonQuery(
                    query="Compare source-backed propositions",
                    root_claim_ids=claims,
                    max_depth=0,
                ),
                actor="owner",
            )

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM reasoning_runs").fetchone()[0] == 0

def test_reasoning_run_rolls_back_when_authorship_insert_is_ignored(tmp_path):
    database = tmp_path / "reasoning-ignored-authorship-insert.sqlite3"
    application = create_app(str(database))
    client = TestClient(application)

    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": "Reasoning authorship source",
            "content": "A source-backed proposition.",
        },
    )
    assert created.status_code == 201, created.text
    claim = client.post(
        "/v1/claims",
        json={
            "knowledge_id": created.json()["id"],
            "statement": "The reasoning run must be attributed.",
            "scope": "test-scope",
            "temporal_scope": "2026",
        },
    )
    assert claim.status_code == 201, claim.text

    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER ignore_reasoning_run_authorship
               BEFORE INSERT ON resource_authorship
               WHEN NEW.resource_type = 'reasoning_runs'
               BEGIN SELECT RAISE(IGNORE); END"""
        )

    with pytest.raises(
        PermissionError,
        match="confirmed persisted resource authorship record",
    ):
        application.state.reasoning_engine.run(
            ReasoningQuery(
                query="Explain the source-backed proposition",
                root_claim_id=claim.json()["id"],
                max_depth=0,
            ),
            actor="owner",
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM reasoning_runs"
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'reasoning_runs'"""
        ).fetchone()[0] == 0

