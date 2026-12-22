#!/usr/bin/env python3
"""Reproduce partial persistence through the real ReasoningEngine compare route.

This is a controlled failure-injection research probe, not a production fix.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from humanity_os.app import create_app


def create_root(client: TestClient, title: str) -> str:
    record = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": title,
            "content": "A source-backed proposition.",
            "sources": [{
                "id": "source-1",
                "uri": f"https://example.org/{title.lower()}",
                "title": "Primary source",
                "publisher": "Example publisher",
            }],
            "evidence": [{
                "id": "evidence-1",
                "source_id": "source-1",
                "relation": "supports",
                "excerpt": "A short supporting excerpt.",
            }],
        },
    )
    assert record.status_code == 201, record.text
    claim = client.post(
        "/v1/claims",
        json={
            "knowledge_id": record.json()["id"],
            "statement": f"{title} proposition",
            "evidence_ids": ["evidence-1"],
        },
    )
    assert claim.status_code == 201, claim.text
    return claim.json()["id"]


def persisted_counts(database: Path) -> tuple[int, int]:
    with sqlite3.connect(database) as connection:
        runs = connection.execute(
            "SELECT count(*) FROM reasoning_runs"
        ).fetchone()[0]
        authorship = connection.execute(
            """SELECT count(*) FROM resource_authorship
               WHERE resource_type = 'reasoning_runs'"""
        ).fetchone()[0]
    return runs, authorship


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "comparison.sqlite3"
        app = create_app(str(database), allow_unauthenticated_local=True)
        # The app enforces loopback at the ASGI middleware boundary. Starlette's
        # default TestClient host is "testclient", which is intentionally rejected.
        with TestClient(
            app,
            client=("127.0.0.1", 50000),
            raise_server_exceptions=False,
        ) as client:
            roots = [
                create_root(client, "Comparison A"),
                create_root(client, "Comparison B"),
            ]
            engine = app.state.reasoning_engine
            original_run = engine.run
            calls = 0

            def fail_second_run(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise RuntimeError("injected second-root build failure")
                return original_run(*args, **kwargs)

            engine.run = fail_second_run
            response = client.post(
                "/v1/reasoning/compare",
                json={
                    "query": "Compare two hypotheses",
                    "root_claim_ids": roots,
                },
            )

            assert response.status_code == 500, response.text
            assert calls == 2, calls
            counts = persisted_counts(database)
            assert counts == (1, 1), counts

    print("PASS: real application schema and /v1/reasoning/compare route were used")
    print("PASS: first component run committed before the injected second-root failure")
    print("PASS: failed comparison left exactly 1 reasoning_run and 1 authorship row")
    print("LIMIT: failure is injected at the second run() boundary; no production code changed")


if __name__ == "__main__":
    main()
