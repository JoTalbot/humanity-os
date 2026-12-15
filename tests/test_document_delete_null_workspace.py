import pytest

from humanity_os.documents import DocumentStore


def test_document_delete_rejects_explicit_null_scope_before_database_or_detachment(
    tmp_path, monkeypatch,
):
    store = DocumentStore(tmp_path / "document-delete-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("unscoped document deletion must not access the database")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    assert store.delete(
        "document:unknown",
        detach_memory_sources=True,
        workspace_id=None,
    ) is False
