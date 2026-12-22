import pytest

from humanity_os.documents import DocumentStore


def test_document_create_rejects_explicit_null_scope_before_normalization_or_database(
    tmp_path, monkeypatch,
):
    store = DocumentStore(tmp_path / "document-create-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("unscoped document creation must not access the database")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.create("invalid.exe", "", workspace_id=None)


def test_binary_document_create_rejects_explicit_null_scope_before_parsing_or_database(
    tmp_path, monkeypatch,
):
    store = DocumentStore(tmp_path / "binary-document-create-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("unscoped binary document creation must not access the database")

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("unscoped binary document creation must not parse input")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    monkeypatch.setattr("humanity_os.documents.parse_document_isolated", unexpected_parse)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.create_binary("invalid.pdf", b"", "application/pdf", workspace_id=None)
