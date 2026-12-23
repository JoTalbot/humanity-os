from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def bootstrap_schema_for_standalone_document_store_contracts(request, monkeypatch):
    """Give direct DocumentStore tests the same schema bootstrap as the app.

    These modules intentionally construct DocumentStore without create_app().
    The production store must still fail closed if an existing database loses
    its authorship registry; the dedicated registry tests exercise that case.
    """
    modules = {
        "tests.test_documents",
        "tests.test_answer_context",
        "tests.test_citation_verification",
        "tests.test_memory",
    }
    if request.module.__name__ not in modules:
        return

    from humanity_os import documents
    from humanity_os.app import create_app

    original_init = documents.DocumentStore.__init__
    bootstrapping: set[str] = set()

    def initialized_store(self, database_path: str | Path) -> None:
        key = str(database_path)
        if key not in bootstrapping:
            bootstrapping.add(key)
            try:
                create_app(key, allow_unauthenticated_local=True)
            finally:
                bootstrapping.remove(key)
        original_init(self, database_path)

    monkeypatch.setattr(documents.DocumentStore, "__init__", initialized_store)
