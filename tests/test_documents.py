from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app
from humanity_os.documents import CHUNK_SIZE, DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


class TestClient(_TestClient):
    """Authenticate local-mode test clients unless a test explicitly asks for anonymity."""

    def __init__(self, app, *, authenticated=True, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        if authenticated and not app.state.authentication_enabled:
            token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
            self.cookies.set("humanity_session", token)
            self.headers.update({
                "X-CSRF-Token": csrf,
                "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            })


class _OwnerScopedDocumentStore(DocumentStore):
    """Test adapter: make legacy direct-store assertions explicit about owner scope."""

    def _scope(self, kwargs):
        kwargs.setdefault("workspace_id", "workspace:local-owner")
        kwargs.setdefault("principal_id", "principal:local-owner")
        return kwargs

    def get(self, *args, **kwargs):
        return super().get(*args, **self._scope(kwargs))

    def get_source_file(self, *args, **kwargs):
        return super().get_source_file(*args, **self._scope(kwargs))

    def get_source_chunk(self, *args, **kwargs):
        return super().get_source_chunk(*args, **self._scope(kwargs))

    def verify_source(self, *args, **kwargs):
        return super().verify_source(*args, **self._scope(kwargs))

    def list(self, *args, **kwargs):
        return super().list(*args, **self._scope(kwargs))

    def search(self, *args, **kwargs):
        return super().search(*args, **self._scope(kwargs))

    def prepare_context(self, *args, **kwargs):
        return super().prepare_context(*args, **self._scope(kwargs))

    def delete(self, *args, **kwargs):
        return super().delete(*args, **self._scope(kwargs))


def _document_store(path):
    create_app(str(path))
    return _OwnerScopedDocumentStore(path)


@pytest.fixture(autouse=True)
def use_in_process_parser_for_document_store_contract_tests(monkeypatch):
    """Keep persistence tests independent of host bubblewrap availability.

    The worker boundary and fail-closed behavior are covered in
    test_document_parser_isolation.py; these tests focus on storage semantics.
    """
    from humanity_os import document_parsers, documents

    monkeypatch.setattr(
        documents, "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: document_parsers.parse_document(filename, data),
    )



def test_text_document_is_chunked_with_exact_source_offsets(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    store = _document_store(database)
    content = ("A paragraph about local knowledge.\n" * 100).strip()
    document = store.create("notes.md", content)

    assert document["status"] == "ready"
    assert document["media_type"] == "text/markdown"
    assert document["content_hash"] == hashlib.sha256(content.encode()).hexdigest()
    assert document["chunk_count"] == len(document["chunks"])
    assert document["chunks"][0]["start_offset"] == 0
    for chunk in document["chunks"]:
        assert content[chunk["start_offset"]:chunk["end_offset"]] == chunk["content"]
        assert chunk["content_hash"] == hashlib.sha256(chunk["content"].encode()).hexdigest()
    if len(document["chunks"]) > 1:
        assert document["chunks"][1]["start_offset"] <= CHUNK_SIZE
        assert document["chunks"][1]["start_offset"] < document["chunks"][0]["end_offset"]


def test_document_input_is_allowlisted_bounded_and_deduplicated(tmp_path):
    store = _document_store(tmp_path / "workspace.sqlite3")
    with pytest.raises(ValueError, match="Only"):
        store.create("payload.pdf", "not a supported parser")
    with pytest.raises(ValueError, match="NUL"):
        store.create("bad.txt", "hello\x00world")
    with pytest.raises(ValueError, match="non-empty"):
        store.create("empty.txt", "  ")
    store.create("one.txt", "same content")
    with pytest.raises(ValueError, match="identical content"):
        store.create("two.md", "same content")
    with pytest.raises(ValueError, match="1,000,000"):
        store.create("large.txt", "x" * 1_000_001)


def test_document_reads_fail_closed_without_workspace_or_principal(tmp_path):
    database = tmp_path / "document-scope.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    document = store.create(
        "private.txt", "A private source chunk.",
        workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]

    assert store.get(document["id"]) is None
    assert store.get(document["id"], workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.get(document["id"], principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID,
    ) is None
    assert store.verify_source({
        "document_id": document["id"], "chunk_id": chunk_id,
    }) is False
    assert store.list() == []
    assert store.search("private") == []
    assert store.prepare_context("private")["passages"] == []

    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:outsider",
    ) is None
    assert store.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:outsider",
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:outsider"
    ) == []
    assert store.search(
        "private", workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:outsider",
    ) == []

    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert store.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None


def test_source_aware_search_returns_document_and_chunk_references(tmp_path):
    store = _document_store(tmp_path / "workspace.sqlite3")
    document = store.create("research.txt", "Quantum systems preserve source provenance.")
    results = store.search("quantum provenance")

    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]
    assert results[0]["chunk_id"] == document["chunks"][0]["id"]
    assert results[0]["excerpt"] == "Quantum systems preserve source provenance."
    assert results[0]["start_offset"] == 0


def test_source_aware_search_casefolds_ukrainian_text(tmp_path):
    store = _document_store(tmp_path / "workspace.sqlite3")
    document = store.create("ukraine.txt", "КИЇВ зберігає джерела знань.")
    results = store.search("київ джерела")
    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]


def test_context_packet_is_bounded_and_preserves_exact_citations(tmp_path):
    store = _document_store(tmp_path / "workspace.sqlite3")
    content = "Context evidence. " * 120
    document = store.create("context.txt", content)
    packet = store.prepare_context("context evidence", passage_limit=1, max_context_chars=512)

    assert len(packet["context"]) <= 512
    assert packet["processing"] == {
        "model_called": False,
        "external_processing": False,
        "retrieval": "local_lexical",
    }
    passage = packet["passages"][0]
    assert passage["citation_id"] == "S1"
    assert passage["document_id"] == document["id"]
    assert passage["chunk_id"] == document["chunks"][0]["id"]
    assert content[passage["start_offset"]:passage["end_offset"]] == passage["excerpt"]
    assert passage["truncated"] is True


def test_context_packet_supports_unicode_and_empty_results(tmp_path):
    store = _document_store(tmp_path / "workspace.sqlite3")
    store.create("ukrainian.md", "Кропивницький — локальне джерело знань.")
    packet = store.prepare_context("кропивницький знань")
    assert len(packet["passages"]) == 1
    assert "Кропивницький" in packet["context"]
    assert packet["passages"][0]["end_offset"] > packet["passages"][0]["start_offset"]

    empty = store.prepare_context("nonexistent phrase")
    assert empty["passages"] == []
    assert empty["context"] == ""
    with pytest.raises(ValueError, match="Context character limit"):
        store.prepare_context("knowledge", max_context_chars=128)


def test_document_context_api_requires_auth_and_never_calls_a_model(tmp_path):
    strict = TestClient(
        create_app(str(tmp_path / "strict.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    payload = {"query": "source context", "passage_limit": 2, "max_context_chars": 512}
    assert strict.post("/v1/documents/context", json=payload).status_code == 401

    client = TestClient(
        create_app(str(tmp_path / "local.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    client.post(
        "/v1/documents",
        json={"filename": "context.txt", "content": "A source context packet remains local."},
    )
    anonymous = TestClient(client.app, client=("127.0.0.1", 50001), authenticated=False)
    assert anonymous.post("/v1/documents/context", json=payload).status_code == 404
    token, csrf = client.app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    response = client.post("/v1/documents/context", json=payload)
    assert response.status_code == 200
    assert response.json()["processing"]["model_called"] is False
    assert response.json()["processing"]["external_processing"] is False
    assert response.json()["passages"][0]["chunk_id"]


def test_document_api_is_authenticated_by_default_and_supports_search(tmp_path):
    strict = TestClient(create_app(str(tmp_path / "strict.sqlite3")), client=("127.0.0.1", 50000))
    assert strict.post(
        "/v1/documents", json={"filename": "notes.txt", "content": "Private text"}
    ).status_code == 401

    app = create_app(str(tmp_path / "local.sqlite3"), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/documents",
        json={"filename": "notes.txt", "content": "Humanity needs traceable knowledge."},
    )
    assert created.status_code == 201
    document = created.json()
    assert client.get(f"/v1/documents/{document['id']}").json()["id"] == document["id"]
    found = client.post("/v1/documents/search", json={"query": "traceable knowledge"})
    assert found.status_code == 200
    assert found.json()["items"][0]["document_id"] == document["id"]
    assert found.json()["items"][0]["chunk_id"] == document["chunks"][0]["id"]
    assert client.post(
        "/v1/documents", json={"filename": "scan.pdf", "content": "binary omitted"}
    ).status_code == 422



def test_pdf_upload_ocr_is_explicit_and_persists_page_confidence(tmp_path, monkeypatch):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    calls = []

    def fake_parser(filename, data, *, ocr_enabled=False):
        calls.append(ocr_enabled)
        parser = "pypdf+tesseract" if ocr_enabled else "pypdf"
        text = "[Page 1]\\nOCR evidence." if ocr_enabled else "[Page 1]\\nNative evidence."
        locator = {
            "kind": "pdf_page_ocr" if ocr_enabled else "pdf_page",
            "page": 1,
            "start_offset": 0,
            "end_offset": len(text),
        }
        if ocr_enabled:
            locator.update({
                "ocr_engine": "tesseract",
                "ocr_renderer": "pdfium",
                "ocr_languages": "eng+ukr",
                "ocr_confidence": 91.25,
            })
        return ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser=parser,
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[locator],
        )

    monkeypatch.setattr(documents, "parse_document_isolated", fake_parser)
    client = TestClient(
        create_app(str(tmp_path / "ocr.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    response = client.post(
        "/v1/documents/file",
        params={"filename": "scan.pdf", "ocr": "true"},
        content=b"%PDF-1.7 fake",
        headers={"Content-Type": "application/pdf"},
    )
    assert response.status_code == 201, response.text
    assert calls == [True]
    source = response.json()["source"]
    assert source["parser"] == "pypdf+tesseract"
    assert source["source_locators"][0]["page"] == 1
    assert source["source_locators"][0]["ocr_confidence"] == 91.25


def test_pdf_upload_ocr_defaults_to_disabled(tmp_path, monkeypatch):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    calls = []

    def fake_parser(filename, data, *, ocr_enabled=False):
        calls.append(ocr_enabled)
        text = "[Page 1]\\nNative PDF text."
        return ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page", "page": 1,
                "start_offset": 0, "end_offset": len(text),
            }],
        )

    monkeypatch.setattr(documents, "parse_document_isolated", fake_parser)
    client = TestClient(
        create_app(str(tmp_path / "no-ocr.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    response = client.post(
        "/v1/documents/file",
        params={"filename": "native.pdf"},
        content=b"%PDF-1.7 fake",
        headers={"Content-Type": "application/pdf"},
    )
    assert response.status_code == 201, response.text
    assert calls == [False]


def test_workspace_export_and_import_round_trip_document_content(tmp_path):
    source = tmp_path / "source.sqlite3"
    source_app = create_app(str(source), allow_unauthenticated_local=True)
    client = TestClient(source_app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/documents",
        json={"filename": "handover.md", "content": "A locally stored source document."},
    ).json()

    exported = KnowledgeStore(source).export_workspace()
    assert exported["schema_version"] == "1.5.0"
    assert len(exported["tables"]["documents"]) == 1
    assert len(exported["tables"]["document_chunks"]) == 1
    export_path = tmp_path / "workspace.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "target.sqlite3"
    target_app = create_app(str(target), allow_unauthenticated_local=True)
    TestClient(target_app, client=("127.0.0.1", 50000))
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    imported = _document_store(target).get(created["id"])
    assert imported["content_hash"] == created["content_hash"]
    assert imported["chunks"][0]["content"] == "A locally stored source document."


def test_document_export_tampering_is_rejected_before_import(tmp_path):
    source = tmp_path / "source.sqlite3"
    client = TestClient(
        create_app(str(source), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    client.post(
        "/v1/documents", json={"filename": "notes.txt", "content": "original content"}
    )
    exported = KnowledgeStore(source).export_workspace()
    exported["tables"]["documents"][0]["content"] = "tampered"
    export_path = tmp_path / "tampered.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    with pytest.raises(ValueError, match="integrity"):
        KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    assert not (tmp_path / "safety.sqlite3").exists()



def test_binary_docx_upload_retains_original_and_round_trips_workspace(tmp_path):
    import base64
    import io
    import sqlite3

    from docx import Document

    output = io.BytesIO()
    source_doc = Document()
    source_doc.add_paragraph("Binary source provenance survives export.")
    table = source_doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Table evidence"
    table.cell(0, 1).text = "Cell provenance"
    source_doc.save(output)
    binary = output.getvalue()
    database = tmp_path / "binary.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    response = client.post(
        "/v1/documents/file",
        params={"filename": "source.docx"},
        content=binary,
        headers={"Content-Type": media_type},
    )
    assert response.status_code == 201, response.text
    document = response.json()
    assert document["source"]["source_media_type"] == media_type
    assert document["source"]["parser"] == "python-docx"
    assert document["source"]["source_sha256"] == hashlib.sha256(binary).hexdigest()
    locators = document["source"]["source_locators"]
    assert [item["kind"] for item in locators] == ["docx_paragraph", "docx_table_row"]
    for locator in locators:
        extracted = document["chunks"][0]["content"][locator["start_offset"]:locator["end_offset"]]
        assert extracted
    assert locators[0]["paragraph"] == 0
    assert (locators[1]["table"], locators[1]["row"]) == (0, 0)
    assert locators[1]["cells"][1]["text"] == "Cell provenance"
    assert "Binary source provenance survives export." in document["chunks"][0]["content"]

    exported = KnowledgeStore(database).export_workspace()
    assert exported["schema_version"] == "1.5.0"
    assert len(exported["tables"]["document_sources"]) == 1
    source_row = exported["tables"]["document_sources"][0]
    assert base64.b64decode(source_row["source_bytes_base64"]) == binary
    assert [item["kind"] for item in json.loads(source_row["source_locators_json"])] == [
        "docx_paragraph", "docx_table_row"
    ]
    export_path = tmp_path / "binary-export.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "binary-target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "binary-safety.sqlite3")
    imported = _document_store(target).get(document["id"])
    assert imported["source"]["source_sha256"] == document["source"]["source_sha256"]
    with sqlite3.connect(target) as connection:
        retained = connection.execute(
            "SELECT source_bytes_base64 FROM document_sources WHERE document_id = ?",
            (document["id"],),
        ).fetchone()[0]
    assert base64.b64decode(retained) == binary


def test_binary_document_endpoint_requires_auth_and_checks_content_type(tmp_path):
    strict = TestClient(
        create_app(str(tmp_path / "strict-binary.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    assert strict.post(
        "/v1/documents/file",
        params={"filename": "fake.pdf"},
        content=b"%PDF-1.7",
        headers={"Content-Type": "application/pdf"},
    ).status_code == 401

    client = TestClient(
        create_app(str(tmp_path / "local-binary.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    mismatch = client.post(
        "/v1/documents/file",
        params={"filename": "fake.pdf"},
        content=b"%PDF-1.7",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert mismatch.status_code == 422


def test_binary_duplicate_failure_is_atomic(tmp_path):
    import io

    from docx import Document

    output = io.BytesIO()
    source = Document()
    source.add_paragraph("Atomic binary ingestion duplicate.")
    source.save(output)
    binary = output.getvalue()
    store = _document_store(tmp_path / "atomic.sqlite3")
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    store.create_binary("first.docx", binary, media_type)
    with pytest.raises(ValueError, match="identical content"):
        store.create_binary("second.docx", binary, media_type)
    assert len(store.list()) == 1
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] > 0


def test_document_sources_schema_migrates_existing_database(tmp_path):
    import sqlite3

    database = tmp_path / "legacy-document-sources.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE documents (
                id TEXT PRIMARY KEY, filename TEXT NOT NULL, media_type TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE, character_count INTEGER NOT NULL,
                chunk_count INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                content TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE document_chunks (
                id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
                ordinal INTEGER NOT NULL, start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL,
                content_hash TEXT NOT NULL, content TEXT NOT NULL, UNIQUE(document_id, ordinal)
            )"""
        )
        connection.execute(
            """CREATE TABLE document_sources (
                document_id TEXT PRIMARY KEY REFERENCES documents(id),
                source_sha256 TEXT NOT NULL, media_type TEXT NOT NULL, parser TEXT NOT NULL,
                parser_version TEXT NOT NULL, page_count INTEGER, source_bytes_base64 TEXT NOT NULL
            )"""
        )
    _document_store(database)
    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(document_sources)")}
    assert "source_locators_json" in columns


def test_schema_1_4_binary_export_import_defaults_missing_locators(tmp_path):
    import base64
    import io

    from docx import Document

    output = io.BytesIO()
    source_doc = Document()
    source_doc.add_paragraph("Legacy schema binary source.")
    source_doc.save(output)
    binary = output.getvalue()
    source_db = tmp_path / "legacy-source.sqlite3"
    store = _document_store(source_db)
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    created = store.create_binary("legacy.docx", binary, media_type)
    exported = KnowledgeStore(source_db).export_workspace()
    exported["schema_version"] = "1.4.0"
    for row in exported["tables"]["document_sources"]:
        row.pop("source_locators_json", None)
    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(canonical).hexdigest()
    export_path = tmp_path / "schema-1.4.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "legacy-target.sqlite3"
    _document_store(target)
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "legacy-safety.sqlite3")
    imported = _document_store(target).get(created["id"])
    assert imported["source"]["source_locators"] == []
    assert base64.b64decode(exported["tables"]["document_sources"][0]["source_bytes_base64"]) == binary


def test_binary_parser_runtime_failure_leaves_database_empty(tmp_path, monkeypatch):
    from humanity_os import documents

    def fail_closed(filename, data, *, ocr_enabled=False):
        raise RuntimeError("sandbox unavailable")

    monkeypatch.setattr(documents, "parse_document_isolated", fail_closed)
    store = _document_store(tmp_path / "parser-failure.sqlite3")
    with pytest.raises(RuntimeError, match="sandbox unavailable"):
        store.create_binary("source.pdf", b"%PDF-1.7", "application/pdf")
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 0


def test_binary_endpoint_returns_503_when_sandbox_is_unavailable(tmp_path, monkeypatch):
    from humanity_os import documents

    def fail_closed(filename, data, *, ocr_enabled=False):
        raise RuntimeError("Binary document parsing is disabled: install bubblewrap")

    monkeypatch.setattr(documents, "parse_document_isolated", fail_closed)
    client = TestClient(
        create_app(str(tmp_path / "sandbox-unavailable.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    response = client.post(
        "/v1/documents/file",
        params={"filename": "source.pdf"},
        content=b"%PDF-1.7",
        headers={"Content-Type": "application/pdf"},
    )
    assert response.status_code == 503
    assert "bubblewrap" in response.json()["detail"]


def test_original_binary_source_is_verified_and_served_with_safe_disposition(tmp_path):
    import base64
    import hashlib
    import io

    from docx import Document

    database = tmp_path / "originals.sqlite3"
    store = _document_store(database)
    pdf_bytes = b"%PDF-1.7\\nsource fixture"
    pdf = store.create("source.txt", "PDF source fixture")
    with store._connect() as connection:
        connection.execute("UPDATE documents SET filename = 'source.pdf' WHERE id = ?", (pdf["id"],))
        connection.execute(
            """INSERT INTO document_sources(
                document_id, source_sha256, media_type, parser, parser_version,
                page_count, source_bytes_base64, source_locators_json
            ) VALUES (?, ?, 'application/pdf', 'test-fixture', '1', 1, ?, '[]')""",
            (
                pdf["id"],
                hashlib.sha256(pdf_bytes).hexdigest(),
                base64.b64encode(pdf_bytes).decode("ascii"),
            ),
        )

    docx_output = io.BytesIO()
    word = Document()
    word.add_paragraph("Original Word document.")
    word.save(docx_output)
    docx_bytes = docx_output.getvalue()
    docx = store.create_binary(
        "source.docx",
        docx_bytes,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    pdf_response = client.get(f"/v1/documents/{pdf['id']}/source")
    assert pdf_response.status_code == 200
    assert pdf_response.content == pdf_bytes
    assert pdf_response.headers["content-type"] == "application/pdf"
    assert pdf_response.headers["content-disposition"].startswith("inline;")
    assert pdf_response.headers["x-content-type-options"] == "nosniff"
    assert pdf_response.headers["cache-control"] == "no-store"

    docx_response = client.get(f"/v1/documents/{docx['id']}/source")
    assert docx_response.status_code == 200
    assert docx_response.content == docx_bytes
    assert docx_response.headers["content-disposition"].startswith("attachment;")

    with store._connect() as connection:
        connection.execute(
            "UPDATE document_sources SET source_bytes_base64 = ? WHERE document_id = ?",
            ("bm90LXRoZS1vcmlnaW5hbA==", pdf["id"]),
        )
    corrupted = client.get(f"/v1/documents/{pdf['id']}/source")
    assert corrupted.status_code == 500
    assert "integrity" in corrupted.json()["detail"].lower()


def test_document_delete_removes_text_chunks_and_original_binary(tmp_path):
    import io

    from docx import Document

    database = tmp_path / "delete-document.sqlite3"
    store = _document_store(database)
    output = io.BytesIO()
    word = Document()
    word.add_paragraph("Delete this original document.")
    word.save(output)
    created = store.create_binary(
        "delete.docx",
        output.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )

    deleted = client.delete(f"/v1/documents/{created['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/v1/documents/{created['id']}").status_code == 404
    assert client.get(f"/v1/documents/{created['id']}/source").status_code == 404
    assert client.post(
        "/v1/documents/search", json={"query": "Delete original"}
    ).json()["items"] == []
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 0


def test_document_delete_requires_explicit_memory_source_detachment_and_exports_event(tmp_path):
    database = tmp_path / "detach-document.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID})
    document = client.post(
        "/v1/documents",
        json={"filename": "linked.txt", "content": "A source used by durable memory."},
    ).json()
    chunk_id = document["chunks"][0]["id"]
    proposal = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Linked memory",
            "content": "A durable memory supported by a local document.",
            "rationale": "Preserve the owner-approved knowledge.",
            "source_document_id": document["id"],
            "source_chunk_id": chunk_id,
        },
    ).json()
    memory = client.post(f"/v1/memory/proposals/{proposal['id']}/approve").json()

    refused = client.delete(f"/v1/documents/{document['id']}")
    assert refused.status_code == 409
    assert client.get(f"/v1/documents/{document['id']}").status_code == 200

    deleted = client.delete(
        f"/v1/documents/{document['id']}?detach_memory_sources=true"
    )
    assert deleted.status_code == 204
    detached_proposal = client.get(
        f"/v1/memory/proposals/{proposal['id']}"
    ).json()
    detached_memory = client.get(f"/v1/memories/{memory['id']}").json()
    assert detached_proposal["source_document_id"] is None
    assert detached_proposal["source_chunk_id"] is None
    assert detached_memory["source_document_id"] is None
    assert detached_memory["source_chunk_id"] is None

    events = client.get("/v1/memory/events", params={"proposal_id": proposal["id"]}).json()["items"]
    detachment = [event for event in events if event["event_type"] == "source_detached"]
    assert len(detachment) == 1
    details = json.loads(detachment[0]["details"])
    assert details["document_id"] == document["id"]
    assert chunk_id in details["source_chunk_ids"]

    exported = KnowledgeStore(database).export_workspace()
    export_path = tmp_path / "detached-workspace.json"
    export_path.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
    target = tmp_path / "imported.sqlite3"
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "pre-import.sqlite3")
    imported_app = create_app(str(target))
    imported_client = TestClient(imported_app, client=("127.0.0.1", 50000))
    token, csrf = imported_app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    imported_client.cookies.set("humanity_session", token)
    imported_client.headers.update({"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID})
    imported_events = imported_client.get(
        "/v1/memory/events", params={"proposal_id": proposal["id"]}
    ).json()["items"]
    assert any(event["event_type"] == "source_detached" for event in imported_events)
    assert imported_client.get(f"/v1/documents/{document['id']}").status_code == 404


def test_document_search_and_context_api_respect_private_authorship(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-search-api.sqlite3"
    owner_app = create_app(str(database), allow_unauthenticated_local=True)
    owner_client = TestClient(owner_app, client=("127.0.0.1", 50603))
    owner_token, owner_csrf = owner_app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    owner_client.cookies.set("humanity_session", owner_token)
    owner_client.headers.update({
        "X-CSRF-Token": owner_csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    private_author = "principal:private-search-api-author"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private Search Author', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (private_author,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            ("membership:private-search-api-author", OWNER_WORKSPACE_ID, private_author),
        )

    document = owner_app.state.document_store.create(
        "private-search-api.txt",
        "Cobalt private retrieval evidence belongs to its author alone.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
    )
    store = owner_app.state.document_store
    payload = {"query": "cobalt private retrieval evidence"}

    # Store-level retrieval must enforce authorship even for the workspace owner.
    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    ) is not None
    assert store.search(
        payload["query"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert [item["document_id"] for item in store.search(
        payload["query"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    )] == [document["id"]]
    assert store.prepare_context(
        payload["query"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["passages"] == []
    assert [item["document_id"] for item in store.prepare_context(
        payload["query"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    )["passages"]] == [document["id"]]

    owner_search = owner_client.post("/v1/documents/search", json=payload)
    owner_context = owner_client.post("/v1/documents/context", json=payload)
    assert owner_search.status_code == 200
    assert owner_search.json()["items"] == []
    assert owner_context.status_code == 200
    assert owner_context.json()["passages"] == []
    assert document["id"] not in str(owner_search.json())
    assert document["id"] not in str(owner_context.json())

    author_app = create_app(str(database))
    author_token, author_csrf = author_app.state.auth_store.create_session(private_author)
    author_client = TestClient(author_app, client=("127.0.0.1", 50604))
    author_client.cookies.set("humanity_session", author_token)
    author_headers = {"X-CSRF-Token": author_csrf}
    author_search = author_client.post(
        "/v1/documents/search", json=payload, headers=author_headers
    )
    author_context = author_client.post(
        "/v1/documents/context", json=payload, headers=author_headers
    )

    # Store authorization is implemented, but non-owner API access remains
    # fail-closed until the full workspace acceptance matrix is approved.
    assert author_search.status_code == 403
    assert author_context.status_code == 403


def test_document_api_requires_explicit_authenticated_scope_for_reads_and_writes(tmp_path):
    app = create_app(
        str(tmp_path / "document-api-scope.sqlite3"),
        allow_unauthenticated_local=True,
    )
    owner = TestClient(app, client=("127.0.0.1", 50701))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    owner.cookies.set("humanity_session", token)
    owner.headers.update({
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    created = owner.post(
        "/v1/documents",
        json={"filename": "private-scope.txt", "content": "Owner scoped document evidence."},
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    anonymous = TestClient(app, client=("127.0.0.1", 50702), authenticated=False)
    requests = [
        ("POST", "/v1/documents", {
            "filename": "anonymous.txt", "content": "Must not be stored.",
        }),
        ("POST", "/v1/documents/file?filename=anonymous.txt", b"untrusted upload"),
        ("GET", "/v1/documents", None),
        ("GET", f"/v1/documents/{document_id}", None),
        ("GET", f"/v1/documents/{document_id}/source", None),
        ("POST", "/v1/documents/search", {"query": "owner scoped"}),
        ("DELETE", f"/v1/documents/{document_id}", None),
    ]
    for method, path, body in requests:
        response = anonymous.request(
            method, path, content=body if isinstance(body, bytes) else None,
            json=body if body is not None and not isinstance(body, bytes) else None,
            headers={"Content-Type": "text/plain"} if isinstance(body, bytes) else None,
        )
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["detail"] == "Request context not found"

    assert owner.get(f"/v1/documents/{document_id}").status_code == 200
    assert owner.get("/v1/documents").json()["items"][0]["id"] == document_id
    assert owner.post(
        "/v1/documents/search", json={"query": "owner scoped"}
    ).json()["items"][0]["document_id"] == document_id


def test_document_chunk_and_citation_reads_cannot_cross_parent_workspace(tmp_path):
    import sqlite3

    database = tmp_path / "document-nested-workspace.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    second_workspace = "workspace:document-nested-second"
    now = "2026-12-17T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'document-nested-second', 'Document Nested Second',
                         'shared', 'workspace', ?, ?)""",
            (second_workspace, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:document-nested-second",
                second_workspace,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    document = store.create(
        "foreign-parent.txt",
        "Nebula evidence belongs to the second workspace only.",
        workspace_id=second_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'documents' AND resource_id = ?""",
            (document["id"],),
        )

    # The authorized workspace can resolve the parent and its child citation.
    source = store.get_source_chunk(
        document["id"],
        chunk_id,
        workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert source is not None
    assert source["document_id"] == document["id"]
    assert source["chunk_id"] == chunk_id
    assert store.verify_source(
        source,
        workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is True

    # Knowing both foreign IDs must not bypass the selected parent workspace.
    assert store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_chunk(
        document["id"],
        chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.verify_source(
        source,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.search(
        "nebula evidence",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.prepare_context(
        "nebula evidence",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["passages"] == []
