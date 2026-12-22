from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest
from humanity_os.app import create_app
from humanity_os.citation_verification import CitationValidationRequest, CitationValidator
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.fixture(autouse=True)
def initialize_canonical_authorship_schema(tmp_path):
    # The application applies coordinated authorship migrations after all stores exist.
    create_app(str(tmp_path / "workspace.sqlite3"))



def _register_human_principal(database, principal_id, display_name):
    created_at = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', ?)""",
            (principal_id, display_name, created_at),
        )
        connection.commit()
    # Verify the identity is visible to a fresh connection before resource creation.
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT id FROM principals WHERE id = ?", (principal_id,)
        ).fetchone()
    assert row is not None and row[0] == principal_id


def _manifest_digest(sources):
    canonical = json.dumps(
        [source.model_dump(mode="json") for source in sources],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _context(database):
    documents = DocumentStore(database)
    document = documents.create(
        "ukrainian.txt", "КИЇВ зберігає перевірене джерело для HUMANITY OS.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    context = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="київ джерело"), workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    return documents, document, context


def test_valid_citation_is_verified_against_exact_local_source(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    documents, document, context = _context(database)
    source = context.sources[0]
    request = CitationValidationRequest(
        answer=f"The statement is sourced [{source.citation_id}].",
        manifest_sha256=context.manifest_sha256,
        sources=context.sources,
    )

    result = CitationValidator(documents).validate(request, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert result.status == "verified"
    assert result.verification_scope == "provenance_only"
    assert result.semantic_support_verified is False
    assert result.checks[0].status == "verified"
    with pytest.raises(TypeError):
        documents.get(document["id"])
    with pytest.raises(TypeError):
        documents.get(document["id"], workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        documents.get(document["id"], principal_id=OWNER_PRINCIPAL_ID)
    stored = documents.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    chunk = stored["chunks"][source.ordinal]
    assert chunk["content"][source.start_offset - chunk["start_offset"]:] == source.excerpt


def test_unknown_citation_and_missing_citations_are_unverified(tmp_path):
    documents, _, context = _context(tmp_path / "workspace.sqlite3")
    unknown = "src-" + ("0" * 24)
    result = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer=f"Unsupported claim [{unknown}].",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert result.status == "unverified"
    assert result.checks[0].reason == "not_in_manifest"

    empty = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer="An answer with no citations.",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert empty.status == "unverified"
    assert "no_citations" in empty.reasons


def test_manifest_tampering_and_duplicate_ids_are_rejected(tmp_path):
    documents, _, context = _context(tmp_path / "workspace.sqlite3")
    source = context.sources[0]
    changed = source.model_copy(update={"excerpt": "altered source"})
    tampered = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer=f"Claim [{source.citation_id}].",
            manifest_sha256=context.manifest_sha256,
            sources=[changed],
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert tampered.status == "unverified"
    assert "manifest_digest_mismatch" in tampered.reasons

    duplicated_sources = [source, source]
    duplicate = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer=f"Claim [{source.citation_id}].",
            manifest_sha256=_manifest_digest(duplicated_sources),
            sources=duplicated_sources,
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert duplicate.status == "unverified"
    assert "duplicate_manifest_id" in duplicate.reasons


def test_stale_source_is_rejected_even_when_manifest_digest_is_valid(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    documents, _, context = _context(database)
    source = context.sources[0]
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE document_chunks SET content = ? WHERE id = ?",
            ("modified locally", source.chunk_id),
        )

    result = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer=f"Claim [{source.citation_id}].",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert result.status == "unverified"
    assert result.checks[0].reason == "source_mismatch"


def test_citation_validation_api_is_authenticated_and_provenance_only(tmp_path):
    strict = TestClient(
        create_app(str(tmp_path / "strict.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    assert strict.post("/v1/answers/validate", json={"answer": "x"}).status_code == 401

    database = tmp_path / "local.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    client.post(
        "/v1/documents",
        json={"filename": "source.txt", "content": "Local source is traceable."},
    )
    context = client.post(
        "/v1/answers/context", json={"query": "source traceable"}
    ).json()
    source = context["sources"][0]
    response = client.post(
        "/v1/answers/validate",
        json={
            "answer": f"Claim [{source['citation_id']}].",
            "manifest_sha256": context["manifest_sha256"],
            "sources": context["sources"],
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "verified"
    assert response.json()["semantic_support_verified"] is False

def test_malformed_source_markers_are_explicitly_unverified(tmp_path):
    documents, _, context = _context(tmp_path / "workspace.sqlite3")

    result = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer="Claim with malformed reference [src-not-a-24-character-hex-id].",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        ),
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )

    assert result.status == "unverified"
    assert result.citation_count == 0
    assert "malformed_citation" in result.reasons
    assert result.checks[0].status == "unverified"
    assert result.checks[0].reason == "invalid_format"


def test_citation_verification_enforces_private_document_authorship(tmp_path):
    database = tmp_path / "private-citation.sqlite3"
    create_app(str(database))
    documents = DocumentStore(database)
    author_id = "principal:private-citation-author"
    admin_id = "principal:private-citation-admin"
    _register_human_principal(database, author_id, "Private citation author")
    _register_human_principal(database, admin_id, "Private citation administrator")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            ("membership:private-citation-admin", OWNER_WORKSPACE_ID, admin_id),
        )
    documents.create(
        "private.txt",
        f"Локальный приватный источник содержит проверяемый фрагмент {tmp_path.name}.",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )
    context = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="приватный источник"),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    source = context.sources[0]
    request = CitationValidationRequest(
        answer=f"Claim [{source.citation_id}].",
        manifest_sha256=context.manifest_sha256,
        sources=context.sources,
    )

    assert documents.verify_source(
        source.model_dump(mode="python"), workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )
    assert not documents.verify_source(
        source.model_dump(mode="python"), workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    # Workspace administration does not override personal-private authorship.
    assert not documents.verify_source(
        source.model_dump(mode="python"), workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id
    )
    assert CitationValidator(documents).validate(
        request, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ).checks[0].status == "verified"
    denied = CitationValidator(documents).validate(
        request, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert denied.status == "unverified"
    assert denied.checks[0].reason == "source_mismatch"
    admin_denied = CitationValidator(documents).validate(
        request, workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id
    )
    assert admin_denied.status == "unverified"
    assert admin_denied.checks[0].reason == "source_mismatch"


def test_source_chunk_refetch_enforces_private_document_and_chunk_authorship(tmp_path):
    database = tmp_path / "private-source-refetch.sqlite3"
    create_app(str(database))
    documents = DocumentStore(database)
    author_id = "principal:source-refetch-author"
    admin_id = "principal:source-refetch-admin"
    _register_human_principal(database, author_id, "Source refetch author")
    _register_human_principal(database, admin_id, "Source refetch administrator")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            ("membership:source-refetch-admin", OWNER_WORKSPACE_ID, admin_id),
        )

    document = documents.create(
        "private-source.txt",
        f"Содержимое приватного источника для повторной проверки {tmp_path.name}.",
        actor_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID
    )
    chunk_id = document["chunks"][0]["id"]

    assert documents.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) is not None
    assert documents.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    # An active workspace Admin is not the recorded author and gains no implicit access.
    assert documents.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_id
    ) is None
    assert documents.get_source_chunk(
        document["id"], chunk_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None
