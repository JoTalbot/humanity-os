from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.documents import CHUNK_SIZE, DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


@pytest.fixture(autouse=True)
def use_in_process_parser_for_document_store_contract_tests(monkeypatch, tmp_path):
    """Keep persistence tests independent of host bubblewrap availability.

    The worker boundary and fail-closed behavior are covered in
    test_document_parser_isolation.py; these tests focus on storage semantics.
    """
    # Search now requires canonical authorship metadata. Initialize the coordinated
    # application schema before direct DocumentStore contract tests use this DB.
    create_app(str(tmp_path / "workspace.sqlite3"))
    from humanity_os import document_parsers, documents

    monkeypatch.setattr(
        documents, "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: document_parsers.parse_document(filename, data),
    )




@pytest.mark.parametrize("workspace_id,actor_id", [
    (None, OWNER_PRINCIPAL_ID),
    ("", OWNER_PRINCIPAL_ID),
    (OWNER_WORKSPACE_ID, None),
    (OWNER_WORKSPACE_ID, ""),
])
@pytest.mark.parametrize("binary", [False, True])
def test_document_creation_rejects_empty_identity_before_storage(
    tmp_path, monkeypatch, workspace_id, actor_id, binary
):
    store = DocumentStore(tmp_path / "invalid-document-identity.sqlite3")
    monkeypatch.setattr(
        store, "_connect",
        lambda: pytest.fail("invalid document identity must be rejected before SQLite"),
    )
    with pytest.raises(ValueError, match="non-empty workspace scope and actor identity"):
        if binary:
            store.create_binary(
                "source.pdf", b"not-parsed", "application/pdf",
                workspace_id=workspace_id, actor_id=actor_id,
            )
        else:
            store.create(
                "source.txt", "must not persist",
                workspace_id=workspace_id, actor_id=actor_id,
            )



def test_text_document_is_chunked_with_exact_source_offsets(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    store = DocumentStore(database)
    content = ("A paragraph about local knowledge.\n" * 100).strip()
    document = store.create("notes.md", content, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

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
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    with pytest.raises(ValueError, match="Only"):
        store.create("payload.pdf", "not a supported parser", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="NUL"):
        store.create("bad.txt", "hello\x00world", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty"):
        store.create("empty.txt", "  ", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    store.create("one.txt", "same content", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="identical content"):
        store.create("two.md", "same content", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="1,000,000"):
        store.create("large.txt", "x" * 1_000_001, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)


def test_source_aware_search_returns_document_and_chunk_references(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    document = store.create("research.txt", "Quantum systems preserve source provenance.", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    results = store.search("quantum provenance", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)

    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]
    assert results[0]["chunk_id"] == document["chunks"][0]["id"]
    assert results[0]["excerpt"] == "Quantum systems preserve source provenance."
    assert results[0]["start_offset"] == 0


def test_source_aware_search_casefolds_ukrainian_text(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    document = store.create("ukraine.txt", "КИЇВ зберігає джерела знань.", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    results = store.search("київ джерела", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]


def test_context_packet_is_bounded_and_preserves_exact_citations(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    content = "Context evidence. " * 120
    document = store.create("context.txt", content, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    packet = store.prepare_context("context evidence", passage_limit=1, max_context_chars=512, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)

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
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    store.create("ukrainian.md", "Кропивницький — локальне джерело знань.", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    packet = store.prepare_context("кропивницький знань", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert len(packet["passages"]) == 1
    assert "Кропивницький" in packet["context"]
    assert packet["passages"][0]["end_offset"] > packet["passages"][0]["start_offset"]

    empty = store.prepare_context("nonexistent phrase", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert empty["passages"] == []
    assert empty["context"] == ""
    with pytest.raises(ValueError, match="Context character limit"):
        store.prepare_context("knowledge", max_context_chars=128, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)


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
    response = client.post("/v1/documents/context", json=payload)
    assert response.status_code == 200
    assert response.json()["processing"]["model_called"] is False
    assert response.json()["processing"]["external_processing"] is False
    assert response.json()["passages"][0]["chunk_id"]


def test_document_delete_and_search_reject_anonymous_requests_without_side_effects(tmp_path):
    database = tmp_path / "anonymous-document-access.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    document = store.create(
        "protected.txt",
        "This document must survive anonymous deletion attempts.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    strict = TestClient(
        create_app(str(database)),
        client=("127.0.0.1", 50000),
    )

    assert strict.delete(f"/v1/documents/{document['id']}").status_code == 401
    assert strict.post(
        "/v1/documents/search", json={"query": "survive anonymous deletion"}
    ).status_code == 401
    assert store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None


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

    exported = KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert exported["schema_version"] == "1.5.0"
    assert len(exported["tables"]["documents"]) == 1
    assert len(exported["tables"]["document_chunks"]) == 1
    export_path = tmp_path / "workspace.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "target.sqlite3"
    target_app = create_app(str(target), allow_unauthenticated_local=True)
    TestClient(target_app, client=("127.0.0.1", 50000))
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    imported = DocumentStore(target).get(
        created["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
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
    exported = KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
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

    exported = KnowledgeStore(database).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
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
    imported = DocumentStore(target).get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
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
    database = tmp_path / "atomic.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    store.create_binary("first.docx", binary, media_type, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="identical content"):
        store.create_binary("second.docx", binary, media_type, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert len(store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)) == 1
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
    DocumentStore(database)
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
    create_app(str(source_db))
    store = DocumentStore(source_db)
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    created = store.create_binary("legacy.docx", binary, media_type, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    exported = KnowledgeStore(source_db).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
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
    create_app(str(target))
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "legacy-safety.sqlite3")
    imported = DocumentStore(target).get(
        created["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert imported["source"]["source_locators"] == []
    assert base64.b64decode(exported["tables"]["document_sources"][0]["source_bytes_base64"]) == binary


def test_binary_parser_runtime_failure_leaves_database_empty(tmp_path, monkeypatch):
    from humanity_os import documents

    def fail_closed(filename, data, *, ocr_enabled=False):
        raise RuntimeError("sandbox unavailable")

    monkeypatch.setattr(documents, "parse_document_isolated", fail_closed)
    store = DocumentStore(tmp_path / "parser-failure.sqlite3")
    with pytest.raises(RuntimeError, match="sandbox unavailable"):
        store.create_binary("source.pdf", b"%PDF-1.7", "application/pdf", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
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
    create_app(str(database))
    store = DocumentStore(database)
    pdf_bytes = b"%PDF-1.7\\nsource fixture"
    pdf = store.create("source.txt", "PDF source fixture", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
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
        from humanity_os.schema import record_resource_authorship

        record_resource_authorship(
            connection,
            resource_type="document_sources",
            resource_id=pdf["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="human",
            actor_id=OWNER_PRINCIPAL_ID,
            created_at="now",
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
    
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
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
    create_app(str(database))
    store = DocumentStore(database)
    output = io.BytesIO()
    word = Document()
    word.add_paragraph("Delete this original document.")
    word.save(output)
    created = store.create_binary(
        "delete.docx",
        output.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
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
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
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

    exported = KnowledgeStore(database).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    export_path = tmp_path / "detached-workspace.json"
    export_path.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
    target = tmp_path / "imported.sqlite3"
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "pre-import.sqlite3")
    imported_app = create_app(str(target), allow_unauthenticated_local=True)
    imported_client = TestClient(imported_app, client=("127.0.0.1", 50000))
    imported_events = imported_client.get(
        "/v1/memory/events", params={"proposal_id": proposal["id"]}
    ).json()["items"]
    assert any(event["event_type"] == "source_detached" for event in imported_events)
    assert imported_client.get(f"/v1/documents/{document['id']}").status_code == 404



def test_document_search_and_context_enforce_personal_private_authorship(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    author_id = "principal:document-author"
    admin_id = "principal:document-search-admin"
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', 'now')""",
            [
                (author_id, "Document author"),
                (admin_id, "Workspace administrator"),
            ],
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'admin', 'active', 'now')""",
            ("membership:document-search-admin", admin_id),
        )

    owner_document = store.create(
        "owner-private.txt", "owneronlytoken source material",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    author_document = store.create(
        "author-private.txt",
        "authoronlytoken source material",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )

    assert [
        item["document_id"] for item in store.search("owneronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    ] == [owner_document["id"]]
    assert [
        item["document_id"]
        for item in store.search("authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id)
    ] == [author_document["id"]]
    assert store.search("owneronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id) == []
    assert store.search("authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.search("authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=None) == []
    # Workspace Admin rights do not reveal another principal's personal-private source.
    assert store.search("authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id) == []

    assert store.prepare_context(
        "authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )["passages"][0]["document_id"] == author_document["id"]
    assert store.prepare_context(
        "authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["passages"] == []
    assert store.prepare_context(
        "authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id
    )["passages"] == []

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'document_chunks' AND resource_id = ?""",
            (author_document["chunks"][0]["id"],),
        )

    # Missing chunk authorship is fail-closed even when document authorship matches.
    assert store.search("authoronlytoken", workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id) == []



def test_document_read_apis_hide_personal_private_documents_and_sources(tmp_path):
    import io
    import sqlite3

    from docx import Document
    from fastapi.testclient import TestClient

    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-document-read.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    author_id = "principal:private-document-reader-test"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private document author', 'active', 'now')""",
            (author_id,),
        )

    output = io.BytesIO()
    source_doc = Document()
    source_doc.add_paragraph("private source bytes")
    source_doc.save(output)
    private_document = app.state.document_store.create_binary(
        "private-source.docx",
        output.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    assert app.state.document_store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id)[0]["id"] == private_document["id"]
    assert app.state.document_store.get(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) is not None
    assert app.state.document_store.get_source_file(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) is not None

    assert app.state.document_store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert app.state.document_store.get(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert app.state.document_store.get_source_file(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert app.state.document_store.get(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None

    assert client.get("/v1/documents").json()["items"] == []
    assert client.get(f"/v1/documents/{private_document['id']}").status_code == 404
    assert client.get(
        f"/v1/documents/{private_document['id']}/source"
    ).status_code == 404

def test_get_source_file_fails_closed_when_authorship_registry_is_missing(tmp_path):
    import base64
    import hashlib
    import sqlite3

    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "missing-source-authorship.sqlite3"
    create_app(str(database))
    source_bytes = b"private source payload"
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO documents(
                   id, filename, media_type, content_hash, character_count,
                   chunk_count, status, created_at, content, workspace_id
               ) VALUES (?, ?, ?, ?, 0, 0, 'ready', 'now', '', ?)""",
            (
                "doc:missing-authorship", "private.pdf", "application/pdf",
                source_hash, OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, 'test', '1', 1, ?, '[]', ?)""",
            (
                "doc:missing-authorship", source_hash, "application/pdf",
                base64.b64encode(source_bytes).decode("ascii"), OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute("DROP TABLE resource_authorship")

    store = DocumentStore(database)
    with pytest.raises(TypeError):
        store.get_source_file("doc:missing-authorship")
    with pytest.raises(TypeError):
        store.get_source_file("doc:missing-authorship", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.get_source_file("doc:missing-authorship", principal_id=None)
    assert store.get_source_file(
        "doc:missing-authorship", workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None


def test_document_search_fails_closed_when_authorship_registry_is_missing(tmp_path):
    import sqlite3

    from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest

    database = tmp_path / "missing-search-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    store.create("private.txt", "searchable private source text", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.search("private source", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    context = AnswerContextBuilder(store).build(
        AnswerContextRequest(query="private source"), workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert context.sources == []


def test_document_writes_fail_closed_when_authorship_registry_is_missing(tmp_path, monkeypatch):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    database = tmp_path / "missing-write-authorship.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    binary = b"%PDF-1.7 private source fixture"
    parsed_text = "Parsed private source fixture."

    def fake_parser(filename, data, *, ocr_enabled=False):
        return ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=parsed_text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[],
        )

    monkeypatch.setattr(documents, "parse_document_isolated", fake_parser)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(RuntimeError, match="authorship registry is required"):
        store.create("private.txt", "private text that must not persist", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(RuntimeError, match="authorship registry is required"):
        store.create_binary("private.pdf", binary, "application/pdf", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 0


def test_original_binary_source_is_private_to_its_recorded_author(tmp_path, monkeypatch):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    database = tmp_path / "private-original.sqlite3"
    create_app(str(database))
    binary = b"%PDF-1.7 private author fixture"
    author_id = "principal:private-binary-author"
    admin_id = "principal:private-binary-admin"
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', 'now')""",
            [
                (author_id, "Private binary author"),
                (admin_id, "Workspace administrator"),
            ],
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            (
                "membership:private-binary-admin",
                OWNER_WORKSPACE_ID,
                admin_id,
            ),
        )
    extracted_text = f"Private binary source {tmp_path.name}."

    def fake_parser(filename, data, *, ocr_enabled=False):
        return ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=extracted_text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(extracted_text),
            }],
        )

    monkeypatch.setattr(documents, "parse_document_isolated", fake_parser)
    store = DocumentStore(database)
    document = store.create_binary(
        "private.pdf",
        binary,
        "application/pdf",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )

    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )["content"] == binary
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    # Workspace administration is not an implicit grant to personal-private bytes.
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id
    ) is None
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None


def test_document_and_binary_source_routes_do_not_resolve_foreign_workspace_parent(tmp_path):
    import io
    import sqlite3

    from docx import Document

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "document-source-route-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    workspace_id = "workspace:document-source-route-isolated"
    now = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    output = io.BytesIO()
    source_document = Document()
    source_document.add_paragraph("Workspace-isolated original source bytes.")
    source_document.save(output)
    source_bytes = output.getvalue()

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
        "Content-Type": (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
    }
    created = client.post(
        "/v1/documents/file",
        params={"filename": "workspace-source.docx"},
        headers=selected_headers,
        content=source_bytes,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    foreign_document = client.get(
        f"/v1/documents/{document_id}", headers=owner_headers
    )
    assert foreign_document.status_code == 404

    foreign_source = client.get(
        f"/v1/documents/{document_id}/source", headers=owner_headers
    )
    assert foreign_source.status_code == 404

    selected_document = client.get(
        f"/v1/documents/{document_id}",
        headers={"X-Humanity-Workspace": workspace_id},
    )
    assert selected_document.status_code == 200
    assert selected_document.json()["id"] == document_id

    selected_source = client.get(
        f"/v1/documents/{document_id}/source",
        headers={"X-Humanity-Workspace": workspace_id},
    )
    assert selected_source.status_code == 200
    assert selected_source.content == source_bytes



def test_document_list_search_and_context_are_scoped_to_selected_workspace(tmp_path):
    import sqlite3

    from fastapi.testclient import TestClient

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "document-search-context-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    workspace_id = "workspace:document-search-context-isolated"
    now = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    marker = "isolatedworkspacecontexttoken"
    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    created = client.post(
        "/v1/documents",
        headers=selected_headers,
        json={
            "filename": "workspace-context.txt",
            "content": f"Only this workspace contains {marker} in its source text.",
        },
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    owner_list = client.get("/v1/documents", headers=owner_headers)
    assert owner_list.status_code == 200
    assert document_id not in {item["id"] for item in owner_list.json()["items"]}

    owner_search = client.post(
        "/v1/documents/search",
        headers=owner_headers,
        json={"query": marker},
    )
    assert owner_search.status_code == 200
    assert owner_search.json()["items"] == []

    owner_context = client.post(
        "/v1/documents/context",
        headers=owner_headers,
        json={"query": marker},
    )
    assert owner_context.status_code == 200
    assert owner_context.json()["passages"] == []
    assert marker not in owner_context.json()["context"]

    selected_list = client.get(
        "/v1/documents", headers=selected_headers
    )
    assert selected_list.status_code == 200
    assert document_id in {item["id"] for item in selected_list.json()["items"]}

    selected_search = client.post(
        "/v1/documents/search",
        headers=selected_headers,
        json={"query": marker},
    )
    assert selected_search.status_code == 200
    assert selected_search.json()["items"][0]["document_id"] == document_id

    selected_context = client.post(
        "/v1/documents/context",
        headers=selected_headers,
        json={"query": marker},
    )
    assert selected_context.status_code == 200
    assert selected_context.json()["passages"][0]["document_id"] == document_id
    assert marker in selected_context.json()["context"]


def test_document_delete_respects_personal_private_authorship(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-document-delete.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    author_id = "principal:private-document-delete-author"
    admin_id = "principal:private-document-delete-admin"
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', 'now')""",
            [(author_id, "Private document author"), (admin_id, "Workspace admin")],
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            ("membership:private-document-delete-admin", OWNER_WORKSPACE_ID, admin_id),
        )

    private_document = store.create(
        "private-delete.txt",
        "Only its author may delete this personal-private document.",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )
    document_id = private_document["id"]

    # Owner/Admin membership is not an override for personal-private authorship.
    assert store.delete(document_id, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID) is False
    assert store.delete(document_id, workspace_id=OWNER_WORKSPACE_ID, actor_id=admin_id) is False
    assert store.get(
        document_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) is not None

    # The recorded human author retains the ability to delete their own document.
    assert store.delete(document_id, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id) is True
    assert store.get(
        document_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) is None


def test_document_delete_fails_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "private-document-delete-no-registry.sqlite3"
    create_app(str(database))
    store = DocumentStore(database)
    created = store.create("private.txt", "Document that must not be deleted blindly.", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.delete(created["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID) is False
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def test_document_creation_requires_explicit_workspace_and_actor_before_database_access(tmp_path, monkeypatch):
    store = DocumentStore(tmp_path / "missing-document-identity.sqlite3")
    monkeypatch.setattr(
        store, "_connect",
        lambda: pytest.fail("missing document identity must be rejected before SQLite"),
    )
    with pytest.raises(TypeError):
        store.create("missing.txt", "must not persist", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.create("missing.txt", "must not persist", actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError):
        store.create_binary(
            "missing.pdf", b"invalid", "application/pdf",
            workspace_id=OWNER_WORKSPACE_ID,
        )
    with pytest.raises(TypeError):
        store.create_binary(
            "missing.pdf", b"invalid", "application/pdf",
            actor_id=OWNER_PRINCIPAL_ID,
        )
