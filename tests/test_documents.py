from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.documents import CHUNK_SIZE, DocumentStore
from humanity_os.store import KnowledgeStore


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
    store = DocumentStore(database)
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
    store = DocumentStore(tmp_path / "workspace.sqlite3")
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

def test_source_aware_search_returns_document_and_chunk_references(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    document = store.create("research.txt", "Quantum systems preserve source provenance.")
    results = store.search("quantum provenance")

    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]
    assert results[0]["chunk_id"] == document["chunks"][0]["id"]
    assert results[0]["excerpt"] == "Quantum systems preserve source provenance."
    assert results[0]["start_offset"] == 0

def test_source_aware_search_casefolds_ukrainian_text(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    document = store.create("ukraine.txt", "КИЇВ зберігає джерела знань.")
    results = store.search("київ джерела")
    assert len(results) == 1
    assert results[0]["document_id"] == document["id"]

def test_context_packet_is_bounded_and_preserves_exact_citations(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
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
    store = DocumentStore(tmp_path / "workspace.sqlite3")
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
    imported = DocumentStore(target).get(created["id"])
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
    imported = DocumentStore(target).get(document["id"])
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
    store = DocumentStore(tmp_path / "atomic.sqlite3")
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
    store = DocumentStore(source_db)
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
    DocumentStore(target)
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "legacy-safety.sqlite3")
    imported = DocumentStore(target).get(created["id"])
    assert imported["source"]["source_locators"] == []
    assert base64.b64decode(exported["tables"]["document_sources"][0]["source_bytes_base64"]) == binary

def test_binary_parser_runtime_failure_leaves_database_empty(tmp_path, monkeypatch):
    from humanity_os import documents

    def fail_closed(filename, data, *, ocr_enabled=False):
        raise RuntimeError("sandbox unavailable")

    monkeypatch.setattr(documents, "parse_document_isolated", fail_closed)
    store = DocumentStore(tmp_path / "parser-failure.sqlite3")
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
    store = DocumentStore(database)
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
    store = DocumentStore(database)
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

    exported = KnowledgeStore(database).export_workspace()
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

@pytest.mark.parametrize("damage", ["missing_v5_marker", "wrong_v5_marker"])
def test_document_delete_fails_closed_before_detaching_memory_when_event_history_is_damaged(
    tmp_path, damage
):
    database = tmp_path / f"damaged-memory-event-history-{damage}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    document = client.post(
        "/v1/documents",
        json={"filename": "linked.txt", "content": "A source used by durable memory."},
    ).json()
    proposal = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Linked memory",
            "content": "A durable memory supported by a local document.",
            "rationale": "Preserve the owner-approved knowledge.",
            "source_document_id": document["id"],
            "source_chunk_id": document["chunks"][0]["id"],
        },
    ).json()
    memory = client.post(f"/v1/memory/proposals/{proposal['id']}/approve").json()

    with sqlite3.connect(database) as connection:
        if damage == "missing_v5_marker":
            cursor = connection.execute(
                "DELETE FROM schema_migrations WHERE version = 5"
            )
        else:
            cursor = connection.execute(
                "UPDATE schema_migrations SET name = ? WHERE version = 5",
                ("damaged_resource_authorship_marker",),
            )
        assert cursor.rowcount == 1

    def snapshot():
        with sqlite3.connect(database) as connection:
            return {
                "documents": connection.execute(
                    "SELECT * FROM documents ORDER BY id"
                ).fetchall(),
                "proposals": connection.execute(
                    "SELECT * FROM memory_proposals ORDER BY id"
                ).fetchall(),
                "memories": connection.execute(
                    "SELECT * FROM memory_items ORDER BY id"
                ).fetchall(),
                "events": connection.execute(
                    "SELECT * FROM memory_events ORDER BY id"
                ).fetchall(),
            }

    before = snapshot()
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        app.state.document_store.delete(
            document["id"], detach_memory_sources=True
        )
    assert snapshot() == before
    assert before["documents"]
    assert before["proposals"][0][0] == proposal["id"]
    assert before["memories"][0][0] == memory["id"]

def test_document_search_context_and_source_reads_are_workspace_scoped(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "document-workspace-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:documents-second', 'documents-second', 'Documents second',
                   'shared', 'workspace', ?, '2026-12-08T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:documents-second', 'workspace:documents-second',
                   ?, 'owner', 'active', '2026-12-08T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    document = store.create(
        "private-research.txt",
        "Orchid workspace isolation phrase must never leak.",
        workspace_id="workspace:documents-second",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk = document["chunks"][0]
    query = "orchid isolation phrase"

    # Original binary bytes are a separate source-file read path and must obey
    # the same workspace boundary as extracted text and chunks.
    import base64
    import hashlib

    original_bytes = b"private binary source bytes"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                document["id"],
                hashlib.sha256(original_bytes).hexdigest(),
                "application/octet-stream",
                "test-parser",
                "1",
                None,
                base64.b64encode(original_bytes).decode("ascii"),
                "[]",
                "workspace:documents-second",
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'document_sources', ?, 'workspace:documents-second',
                   'human', ?, 'personal_private', '2026-12-09T00:00:00+00:00'
               )""",
            (document["id"], OWNER_PRINCIPAL_ID),
        )

    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_source_file(document["id"], workspace_id=None) is None
    assert store.get_source_file(
        document["id"], workspace_id="workspace:unknown"
    ) is None
    assert store.get_source_file(
        document["id"], workspace_id="workspace:documents-second"
    )["content"] == original_bytes

    assert store.list(workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list(workspace_id=None) == []
    assert store.get(document["id"], workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.get(document["id"], workspace_id=None) is None
    assert store.search(query, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.search(query, workspace_id=None) == []
    assert store.prepare_context(
        query, workspace_id=OWNER_WORKSPACE_ID
    )["passages"] == []
    assert store.prepare_context(query, workspace_id=None)["passages"] == []
    assert store.get_source_chunk(
        document["id"], chunk["id"], workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_source_chunk(
        document["id"], chunk["id"], workspace_id=None
    ) is None

    second_scope = store.search(
        query, workspace_id="workspace:documents-second"
    )
    assert len(second_scope) == 1
    assert second_scope[0]["document_id"] == document["id"]
    packet = store.prepare_context(
        query, workspace_id="workspace:documents-second"
    )
    assert packet["passages"][0]["document_id"] == document["id"]
    source = store.get_source_chunk(
        document["id"], chunk["id"], workspace_id="workspace:documents-second"
    )
    assert source is not None
    assert store.verify_source(
        source, workspace_id="workspace:documents-second"
    ) is True
    assert store.verify_source(source, workspace_id=OWNER_WORKSPACE_ID) is False

    # Deletion must use the same workspace predicate as reads. A known foreign
    # document ID must not let an owner-scope or unknown-scope call mutate it.
    assert store.delete(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.delete(
        document["id"], workspace_id=None, actor_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.delete(
        document["id"], workspace_id="workspace:unknown",
        actor_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.get(
        document["id"], workspace_id="workspace:documents-second",
    ) is not None
    assert store.delete(
        document["id"], workspace_id="workspace:documents-second",
        actor_id=OWNER_PRINCIPAL_ID,
    ) is True
    assert store.get(
        document["id"], workspace_id="workspace:documents-second",
    ) is None

def test_document_reads_and_original_source_are_personal_private_to_the_author(tmp_path):
    import base64
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-documents.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    TestClient(app, client=("127.0.0.1", 50602))
    other_principal = "principal:document-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Document Author', 'active', '2026-12-09T00:00:00+00:00')""",
            (other_principal,),
        )

    store = DocumentStore(database)
    original_bytes = b"author-private original source"
    document = store.create(
        "private-source.txt",
        "Author-only orchid document search phrase.",
        actor_id=other_principal,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                document["id"],
                hashlib.sha256(original_bytes).hexdigest(),
                "application/octet-stream",
                "test-parser",
                "1",
                None,
                base64.b64encode(original_bytes).decode("ascii"),
                "[]",
                "workspace:local-owner",
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'document_sources', ?, 'workspace:local-owner',
                   'human', ?, 'personal_private', '2026-12-09T00:00:00+00:00'
               )""",
            (document["id"], other_principal),
        )

    assert store.get(document["id"], principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.get(document["id"], principal_id=other_principal) is not None
    assert store.list(principal_id=OWNER_PRINCIPAL_ID) == []
    assert [item["id"] for item in store.list(principal_id=other_principal)] == [document["id"]]
    assert store.search(
        "orchid document search", principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert len(store.search(
        "orchid document search", principal_id=other_principal
    )) == 1
    assert store.get_source_file(
        document["id"], principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get_source_file(
        document["id"], principal_id=other_principal
    )["content"] == original_bytes
    source = store.get_source_chunk(
        document["id"], document["chunks"][0]["id"], principal_id=other_principal
    )
    assert source is not None
    assert store.get_source_chunk(
        document["id"], document["chunks"][0]["id"], principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.verify_source(source, principal_id=other_principal) is True
    assert store.verify_source(source, principal_id=OWNER_PRINCIPAL_ID) is False
    assert store.prepare_context(
        "orchid document search", principal_id=OWNER_PRINCIPAL_ID
    )["passages"] == []
    assert len(store.prepare_context(
        "orchid document search", principal_id=other_principal
    )["passages"]) == 1
    assert store.delete(
        document["id"], actor_id=OWNER_PRINCIPAL_ID
    ) is False
    assert store.delete(
        document["id"], actor_id=other_principal
    ) is True

def test_private_chunk_authorship_is_enforced_on_get_search_and_citations(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-document-chunk.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = DocumentStore(database)
    document = store.create(
        "mixed-visibility.txt",
        "A shared document containing a private source passage.",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]
    other_principal = "principal:document-chunk-reader"
    import base64
    import hashlib

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Document Reader', 'active', '2026-12-09T00:00:00+00:00')""",
            (other_principal,),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'documents' AND resource_id = ?""",
            (document["id"],),
        )
        # The parent is shared, but its exact source chunk remains personal-private.
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'personal_private'
               WHERE resource_type = 'document_chunks' AND resource_id = ?""",
            (chunk_id,),
        )
        source_bytes = b"private binary source"
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"], hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"), OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES ('document_sources', ?, ?, 'human', ?, 'personal_private',
                         '2026-12-09T00:00:00+00:00')""",
            (document["id"], OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        )

    owner_view = store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [item["id"] for item in owner_view["chunks"]] == [chunk_id]
    assert owner_view["source"]["source_media_type"] == "application/pdf"

    reader_view = store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )
    assert reader_view is not None
    assert reader_view["chunks"] == []
    assert "source" not in reader_view
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert store.search(
        "private source passage", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert store.prepare_context(
        "private source passage", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )["passages"] == []

    owner_source = store.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert owner_source is not None
    assert store.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert store.verify_source(
        owner_source, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is True
    assert store.verify_source(
        owner_source, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is False

def test_document_chunk_workspace_index_is_created(tmp_path):
    database = tmp_path / "workspace-index.sqlite3"
    DocumentStore(database)
    with sqlite3.connect(database) as connection:
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }

    assert "idx_document_chunks_workspace_document" in indexes

def test_binary_document_source_api_is_scoped_to_selected_workspace(tmp_path, monkeypatch):
    import sqlite3

    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "binary-source-workspace.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:binary-source-foreign"
    created_at = "2026-12-16T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'binary-source-foreign', 'Binary Source Foreign', 'personal',
                         'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:owner:binary-source-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    binary = b"%PDF-1.7 workspace-isolated-original"
    extracted = "[Page 1]\\nForeign workspace source."
    monkeypatch.setattr(
        documents,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=extracted,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(extracted),
            }],
        ),
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", session_token)
    upload = client.post(
        "/v1/documents/file",
        params={"filename": "foreign-source.pdf"},
        content=binary,
        headers={
            "Content-Type": "application/pdf",
            "X-CSRF-Token": csrf_token,
            "X-Humanity-Workspace": foreign_workspace,
        },
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    local_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    assert client.get(
        f"/v1/documents/{document_id}", headers=local_headers
    ).status_code == 404
    assert client.get(
        f"/v1/documents/{document_id}/source", headers=local_headers
    ).status_code == 404

    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace,
        "X-CSRF-Token": _csrf_token,
    }
    visible = client.get(
        f"/v1/documents/{document_id}", headers=foreign_headers
    )
    assert visible.status_code == 200
    source = client.get(
        f"/v1/documents/{document_id}/source", headers=foreign_headers
    )
    assert source.status_code == 200
    assert source.content == binary
    assert source.headers["cache-control"] == "no-store"

def test_private_knowledge_reads_and_mutations_fail_closed_without_authorship_registry(tmp_path):
    import sqlite3

    from humanity_os.models import KnowledgeRecord
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "missing-authorship-registry.sqlite3"
    create_app(str(database))
    store = KnowledgeStore(database)
    record = KnowledgeRecord(
        kind="document",
        title="Private record",
        content="Must remain inaccessible when authorship metadata is missing.",
        visibility="private",
    )
    store.create(record)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.get(record.id, principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.list(principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_revisions(record.id, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.update(
        record.model_copy(update={"content": "tampered"}),
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.delete(record.id, principal_id=OWNER_PRINCIPAL_ID) is False
    assert store.export_all(principal_id=OWNER_PRINCIPAL_ID) == []

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (record.id,)
        ).fetchone()
    assert row is not None
    assert "Must remain inaccessible" in row[0]

def test_document_store_fails_closed_when_current_schema_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "missing-authorship.sqlite3"
    TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    store = DocumentStore(database)
    document = store.create("private.md", "Private source material.")
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(PermissionError, match="authorship registry"):
        store.get(document["id"])
    with pytest.raises(PermissionError, match="authorship registry"):
        store.get_source_file(document["id"])
    with pytest.raises(PermissionError, match="authorship registry"):
        store.list()
    with pytest.raises(PermissionError, match="authorship registry"):
        store.search("private")
    with pytest.raises(PermissionError, match="authorship registry"):
        store.get_source_chunk(document["id"], document["chunks"][0]["id"])
    with pytest.raises(PermissionError, match="authorship registry"):
        store.verify_source({
            "document_id": document["id"],
            "chunk_id": document["chunks"][0]["id"],
            "document_hash": document["content_hash"],
            "chunk_hash": document["chunks"][0]["content_hash"],
        })
    with pytest.raises(PermissionError, match="authorship registry"):
        store.delete(document["id"])

def test_document_store_cannot_create_unattributed_resources_on_current_schema(
    tmp_path,
):
    database = tmp_path / "missing-authorship-create.sqlite3"
    TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    store = DocumentStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(PermissionError, match="authorship registry"):
        store.create("unattributed.md", "This must not be persisted.")
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0

def test_binary_document_rejects_missing_authorship_before_parser_invocation(
    tmp_path, monkeypatch,
):
    from humanity_os import documents

    database = tmp_path / "missing-authorship-binary-preflight.sqlite3"
    TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    store = DocumentStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    parser_called = False

    def unexpected_parser_call(*args, **kwargs):
        nonlocal parser_called
        parser_called = True
        raise AssertionError("binary parser must not run without authorship registry")

    monkeypatch.setattr(documents, "parse_document_isolated", unexpected_parser_call)

    with pytest.raises(PermissionError, match="authorship registry"):
        store.create_binary("source.pdf", b"bounded source bytes", "application/pdf")

    assert parser_called is False
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 0

def test_document_listing_uses_workspace_and_principal_bound_keyset_cursor(tmp_path):
    store = DocumentStore(tmp_path / "workspace.sqlite3")
    for index in range(5):
        store.create(f"page-{index}.txt", f"unique pagination fixture {index}")

    first = store.list_page(limit=2)
    second = store.list_page(limit=2, cursor=first["next_cursor"])
    third = store.list_page(limit=2, cursor=second["next_cursor"])

    first_ids = [item["id"] for item in first["items"]]
    second_ids = [item["id"] for item in second["items"]]
    third_ids = [item["id"] for item in third["items"]]
    assert len(first_ids) == len(second_ids) == 2
    assert len(third_ids) == 1
    assert not set(first_ids) & set(second_ids)
    assert not set(first_ids + second_ids) & set(third_ids)
    assert first["next_cursor"]
    assert second["next_cursor"]
    assert third["next_cursor"] is None

    with pytest.raises(ValueError, match="Invalid document pagination cursor"):
        store.list_page(
            limit=2, cursor=first["next_cursor"], workspace_id="workspace:other"
        )
    with pytest.raises(ValueError, match="Invalid document pagination cursor"):
        store.list_page(
            limit=2, cursor=first["next_cursor"], principal_id="principal:other"
        )
    with pytest.raises(ValueError, match="Invalid document pagination cursor"):
        store.list_page(limit=2, cursor="")

def test_document_list_api_returns_cursor_pages(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    for index in range(3):
        response = client.post(
            "/v1/documents",
            json={"filename": f"api-page-{index}.txt", "content": f"unique api page fixture {index}"},
        )
        assert response.status_code == 201

    first = client.get("/v1/documents", params={"limit": 2}).json()
    second = client.get(
        "/v1/documents", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert len(first["items"]) == 2
    assert len(second["items"]) == 1
    assert second["next_cursor"] is None
    invalid = client.get("/v1/documents", params={"limit": 2, "cursor": "not-a-valid-cursor"})
    assert invalid.status_code == 422
    empty_cursor = client.get("/v1/documents", params={"limit": 2, "cursor": ""})
    assert empty_cursor.status_code == 422

def test_binary_source_file_is_hidden_when_source_authorship_row_is_missing(
    tmp_path, monkeypatch,
):
    import base64

    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "missing-binary-source-authorship-row.sqlite3"
    binary = b"%PDF-1.7 retained original bytes"
    extracted = "Original binary source with a missing authorship row."

    monkeypatch.setattr(
        documents,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=extracted,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(extracted),
            }],
        ),
    )

    create_app(str(database), allow_unauthenticated_local=True)
    store = DocumentStore(database)
    document = store.create_binary("original.pdf", binary, "application/pdf")

    retained = store.get_source_file(document["id"])
    assert retained is not None
    assert retained["content"] == binary
    assert retained["sha256"] == hashlib.sha256(binary).hexdigest()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'document_sources'
                 AND resource_id = ? AND workspace_id = ?""",
            (document["id"], OWNER_WORKSPACE_ID),
        )

    # A valid registry table is not enough: the source itself must be attributed.
    assert store.get_source_file(
        document["id"], principal_id=OWNER_PRINCIPAL_ID
    ) is None
    visible_document = store.get(
        document["id"], principal_id=OWNER_PRINCIPAL_ID
    )
    assert visible_document is not None
    assert "source" not in visible_document

    # Denial must not erase or mutate the retained original bytes.
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT source_bytes_base64 FROM document_sources
               WHERE document_id = ?""",
            (document["id"],),
        ).fetchone()
        assert row is not None
        assert base64.b64decode(row[0]) == binary

def test_document_store_cannot_create_binary_without_authorship_registry(
    tmp_path, monkeypatch,
):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    database = tmp_path / "missing-authorship-binary.sqlite3"
    TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    store = DocumentStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    source_bytes = b"source bytes"
    monkeypatch.setattr(
        documents,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename="source.pdf",
            media_type="application/pdf",
            text="Parsed source",
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="test-parser",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[],
        ),
    )
    with pytest.raises(PermissionError, match="authorship registry"):
        store.create_binary("source.pdf", source_bytes, "application/pdf")
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_sources").fetchone()[0] == 0


def test_http_original_source_url_is_scoped_to_selected_workspace(tmp_path):
    import base64

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "source-url-workspace-oracle.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:source-url-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'source-url-foreign', 'Source URL Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:source-url-foreign', ?, ?, 'owner',
                         'active', '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    def add_source(workspace_id: str, marker: bytes):
        document = store.create(
            f"{workspace_id.rsplit(':', 1)[-1]}.txt",
            f"Parsed text for {marker.decode('ascii')}",
            workspace_id=workspace_id,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        with sqlite3.connect(database) as connection:
            connection.execute(
                """INSERT INTO document_sources(
                       document_id, source_sha256, media_type, parser, parser_version,
                       page_count, source_bytes_base64, source_locators_json, workspace_id
                   ) VALUES (?, ?, 'application/pdf', 'test-fixture', '1', 1, ?, '[]', ?)""",
                (
                    document["id"],
                    hashlib.sha256(marker).hexdigest(),
                    base64.b64encode(marker).decode("ascii"),
                    workspace_id,
                ),
            )
            connection.execute(
                """INSERT INTO resource_authorship(
                       resource_type, resource_id, workspace_id, actor_kind, actor_id,
                       visibility, created_at
                   ) VALUES (
                       'document_sources', ?, ?, 'human', ?, 'workspace',
                       '2026-12-31T00:00:00+00:00'
                   )""",
                (document["id"], workspace_id, OWNER_PRINCIPAL_ID),
            )
        return document["id"]

    owner_bytes = b"%PDF-owner-workspace-source"
    foreign_bytes = b"%PDF-foreign-workspace-source"
    owner_document_id = add_source(OWNER_WORKSPACE_ID, owner_bytes)
    foreign_document_id = add_source(foreign_workspace, foreign_bytes)

    client = TestClient(app, client=("127.0.0.1", 50941))
    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_source = client.get(
        f"/v1/documents/{owner_document_id}/source",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_source.status_code == 200, owner_source.text
    assert owner_source.content == owner_bytes
    assert owner_source.headers["cache-control"] == "no-store"

    # The same principal is an active owner in both workspaces. A known foreign
    # document ID must not turn the source-download URL into a cross-tenant oracle.
    foreign_replay = client.get(
        f"/v1/documents/{foreign_document_id}/source",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert foreign_replay.status_code == 404
    assert foreign_bytes.decode("ascii") not in foreign_replay.text
    assert foreign_document_id not in foreign_replay.text

    foreign_source = client.get(
        f"/v1/documents/{foreign_document_id}/source",
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_source.status_code == 200, foreign_source.text
    assert foreign_source.content == foreign_bytes

    unknown_workspace = client.get(
        f"/v1/documents/{owner_document_id}/source",
        headers={"X-Humanity-Workspace": "workspace:source-url-unknown"},
    )
    assert unknown_workspace.status_code == 403
    assert owner_bytes.decode("ascii") not in unknown_workspace.text


def test_http_document_cursor_cannot_be_replayed_across_workspaces(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "document-cursor-workspace-oracle.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:cursor-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'cursor-foreign', 'Cursor Foreign', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-31T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:cursor-foreign', ?, ?, 'owner', 'active', ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-31T00:00:00+00:00"),
        )

    owner_document_ids = [
        store.create(
            f"owner-page-{index}.txt",
            f"owner-only pagination marker {index}",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )["id"]
        for index in range(2)
    ]
    foreign_document_ids = [
        store.create(
            f"foreign-page-{index}.txt",
            f"foreign-only pagination marker {index}",
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )["id"]
        for index in range(2)
    ]

    client = TestClient(app, client=("127.0.0.1", 50942))
    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": _csrf_token,
    }
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}
    owner_first = client.get("/v1/documents", params={"limit": 1}, headers=owner_headers)
    assert owner_first.status_code == 200, owner_first.text
    assert len(owner_first.json()["items"]) == 1
    owner_cursor = owner_first.json()["next_cursor"]
    assert owner_cursor

    owner_second = client.get(
        "/v1/documents",
        params={"limit": 1, "cursor": owner_cursor},
        headers=owner_headers,
    )
    assert owner_second.status_code == 200, owner_second.text
    assert len(owner_second.json()["items"]) == 1
    assert not {
        item["id"] for item in owner_first.json()["items"] + owner_second.json()["items"]
    } & set(foreign_document_ids)

    replay = client.get(
        "/v1/documents",
        params={"limit": 1, "cursor": owner_cursor},
        headers=foreign_headers,
    )
    assert replay.status_code == 422
    assert "Invalid document pagination cursor" in replay.text
    assert not any(document_id in replay.text for document_id in owner_document_ids + foreign_document_ids)


def test_http_document_search_does_not_cross_workspace_boundary(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "document-search-workspace-oracle.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:search-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'search-foreign', 'Search Foreign', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-31T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:search-foreign', ?, ?, 'owner', 'active', ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-31T00:00:00+00:00"),
        )

    owner_marker = "owner-only-cedar-evidence"
    foreign_marker = "foreign-only-cobalt-evidence"
    owner_document = store.create(
        "owner-evidence.txt", owner_marker, workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = store.create(
        "foreign-evidence.txt", foreign_marker, workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50943))
    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": _csrf_token,
    }
    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace,
        "X-CSRF-Token": _csrf_token,
    }

    owner_search = client.post(
        "/v1/documents/search",
        json={"query": "cedar evidence"},
        headers=owner_headers,
    )
    assert owner_search.status_code == 200, owner_search.text
    owner_items = owner_search.json()["items"]
    assert [item["document_id"] for item in owner_items] == [owner_document["id"]]
    assert owner_marker in json.dumps(owner_items)
    assert foreign_document["id"] not in json.dumps(owner_items)
    assert foreign_marker not in json.dumps(owner_items)

    # A unique term that exists only in the other workspace must not become
    # a search oracle through the same principal's second workspace membership.
    foreign_term_from_owner = client.post(
        "/v1/documents/search",
        json={"query": "cobalt evidence"},
        headers=owner_headers,
    )
    assert foreign_term_from_owner.status_code == 200, foreign_term_from_owner.text
    assert foreign_term_from_owner.json()["items"] == []
    assert foreign_document["id"] not in foreign_term_from_owner.text
    assert foreign_marker not in foreign_term_from_owner.text

    foreign_search = client.post(
        "/v1/documents/search",
        json={"query": "cobalt evidence"},
        headers=foreign_headers,
    )
    assert foreign_search.status_code == 200, foreign_search.text
    foreign_items = foreign_search.json()["items"]
    assert [item["document_id"] for item in foreign_items] == [foreign_document["id"]]
    assert foreign_marker in json.dumps(foreign_items)
    assert owner_document["id"] not in json.dumps(foreign_items)
    assert owner_marker not in json.dumps(foreign_items)
