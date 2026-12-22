from __future__ import annotations

import hashlib
import json
import sqlite3

from fastapi.testclient import TestClient as _TestClient

from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


class TestClient(_TestClient):
    def __init__(self, app, *, authenticated=True, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        if authenticated:
            token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
            self.cookies.set("humanity_session", token)
            self.headers.update({
                "X-CSRF-Token": csrf,
                "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            })

from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest
from humanity_os.app import create_app
from humanity_os.citation_verification import CitationValidationRequest, CitationValidator
from humanity_os.documents import DocumentStore


class _OwnerScopedDocumentStore(DocumentStore):
    """Test adapter: make legacy direct-store assertions explicit about owner scope."""

    def _scope(self, kwargs):
        if kwargs.get("workspace_id") is None:
            kwargs["workspace_id"] = "workspace:local-owner"
        if kwargs.get("principal_id") is None:
            kwargs["principal_id"] = "principal:local-owner"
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


def _manifest_digest(sources):
    canonical = json.dumps(
        [source.model_dump(mode="json") for source in sources],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _context(database):
    documents = _document_store(database)
    document = documents.create(
        "ukrainian.txt", "КИЇВ зберігає перевірене джерело для HUMANITY OS."
    )
    context = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="київ джерело")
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

    result = CitationValidator(documents).validate(request)
    assert result.status == "verified"
    assert result.verification_scope == "provenance_only"
    assert result.semantic_support_verified is False
    assert result.checks[0].status == "verified"
    stored = documents.get(document["id"])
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
        )
    )
    assert result.status == "unverified"
    assert result.checks[0].reason == "not_in_manifest"

    empty = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer="An answer with no citations.",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        )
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
        )
    )
    assert tampered.status == "unverified"
    assert "manifest_digest_mismatch" in tampered.reasons

    duplicated_sources = [source, source]
    duplicate = CitationValidator(documents).validate(
        CitationValidationRequest(
            answer=f"Claim [{source.citation_id}].",
            manifest_sha256=_manifest_digest(duplicated_sources),
            sources=duplicated_sources,
        )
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
        )
    )
    assert result.status == "unverified"
    assert result.checks[0].reason == "source_mismatch"


def test_citation_validation_api_is_authenticated_and_provenance_only(tmp_path):
    strict = TestClient(
        create_app(str(tmp_path / "strict.sqlite3")),
        authenticated=False,
        client=("127.0.0.1", 50000),
    )
    assert strict.post("/v1/answers/validate", json={"answer": "x"}).status_code == 401

    database = tmp_path / "local.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.post(
        "/v1/documents",
        json={"filename": "source.txt", "content": "Local source is traceable."},
    )
    anonymous = TestClient(app, client=("127.0.0.1", 50001), authenticated=False)
    assert anonymous.post(
        "/v1/answers/context", json={"query": "source traceable"}
    ).status_code == 404
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({
        "X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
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
        )
    )

    assert result.status == "unverified"
    assert result.citation_count == 0
    assert "malformed_citation" in result.reasons
    assert result.checks[0].status == "unverified"
    assert result.checks[0].reason == "invalid_format"



def test_answer_context_and_citation_validation_enforce_private_authorship(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-context.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50608), authenticated=False)
    private_author = "principal:private-context-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private Context Author', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (private_author,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            ("membership:private-context-author", OWNER_WORKSPACE_ID, private_author),
        )

    document = app.state.document_store.create(
        "private-context.txt",
        "Indigo private context material belongs only to its human author.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
    )
    assert client.post(
        "/v1/answers/context", json={"query": "indigo private context material"}
    ).status_code == 404
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({
        "X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    owner_context = client.post(
        "/v1/answers/context", json={"query": "indigo private context material"}
    )
    assert owner_context.status_code == 200
    assert owner_context.json()["sources"] == []
    assert document["id"] not in str(owner_context.json())

    author_context = AnswerContextBuilder(app.state.document_store).build(
        AnswerContextRequest(query="indigo private context material"),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    )
    source = author_context.sources[0]
    request = CitationValidationRequest(
        answer=f"Private statement [{source.citation_id}].",
        manifest_sha256=author_context.manifest_sha256,
        sources=author_context.sources,
    )
    owner_validation = CitationValidator(app.state.document_store).validate(
        request, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert owner_validation.status == "unverified"
    assert owner_validation.checks[0].reason == "source_mismatch"

    owner_api_validation = client.post(
        "/v1/answers/validate", json=request.model_dump(mode="json")
    )
    assert owner_api_validation.status_code == 200
    assert owner_api_validation.json()["status"] == "unverified"
    assert owner_api_validation.json()["checks"][0]["reason"] == "source_mismatch"

    author_validation = CitationValidator(app.state.document_store).validate(
        request, workspace_id=OWNER_WORKSPACE_ID, principal_id=private_author
    )
    assert author_validation.status == "verified"
