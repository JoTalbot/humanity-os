from __future__ import annotations

import asyncio
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.answering import NoSourceContext
from humanity_os.app import create_app
from humanity_os.model_gateway import ProviderGeneration
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


class RecordingCitedProvider:
    provider_id = "scope-test"
    model_id = "scope-test-v1"

    def __init__(self):
        self.prompts: list[str] = []

    async def generate(self, request):
        self.prompts.append(request.prompt)
        return ProviderGeneration(output="The selected workspace source confirms this [S1].")


def test_document_answer_service_preserves_workspace_and_private_author_scope(tmp_path):
    database = tmp_path / "answer-workspace-scope.sqlite3"
    provider = RecordingCitedProvider()
    app = create_app(str(database), model_provider=provider)
    documents = app.state.document_store
    service = app.state.document_answer_service
    foreign_workspace = "workspace:answer-scope-second"
    other_principal = "principal:answer-scope-reader"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'answer-scope-second', 'Answer Scope Second',
                         'shared', 'workspace', ?, '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:answer-scope-second', ?, ?, 'owner',
                         'active', '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Answer Scope Reader', 'active',
                       '2026-12-14T00:00:00+00:00')""",
            (other_principal,),
        )

    private_document = documents.create(
        "owner-private-answer.txt",
        "Topaz private answer material belongs only to its human author.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "second-workspace-answer.txt",
        "Zircon workspace answer material belongs to the selected second workspace.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    def answer(query: str, *, workspace_id: str, principal_id: str):
        return asyncio.run(
            service.answer(
                query,
                allow_provider_processing=True,
                workspace_id=workspace_id,
                principal_id=principal_id,
            )
        )

    with pytest.raises(NoSourceContext):
        answer(
            "topaz private answer",
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=other_principal,
        )
    with pytest.raises(NoSourceContext):
        answer(
            "zircon workspace answer",
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    assert provider.prompts == []

    result = answer(
        "zircon workspace answer",
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert len(provider.prompts) == 1
    assert "Zircon workspace answer material" in provider.prompts[0]
    assert "Topaz private answer material" not in provider.prompts[0]
    assert result["citations"][0]["document_id"] == foreign_document["id"]
    assert result["citations"][0]["document_id"] != private_document["id"]
    assert result["processing"]["provider_processing_authorized"] is True

def test_citation_validation_rejects_a_valid_manifest_from_another_workspace(tmp_path):
    from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest
    from humanity_os.citation_verification import (
        CitationValidationRequest,
        CitationValidator,
    )

    database = tmp_path / "citation-foreign-workspace.sqlite3"
    app = create_app(str(database))
    documents = app.state.document_store
    foreign_workspace = "workspace:citation-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'citation-foreign', 'Citation Foreign', 'shared',
                         'workspace', ?, '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:citation-foreign', ?, ?, 'owner', 'active',
                         '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    document = documents.create(
        "foreign-citation.txt",
        "Saffron citation provenance is scoped to its source workspace.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    packet = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="saffron citation provenance"),
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(packet.sources) == 1
    assert packet.sources[0].document_id == document["id"]

    source = packet.sources[0]
    request = CitationValidationRequest(
        answer=f"Workspace evidence [{source.citation_id}]",
        manifest_sha256=packet.manifest_sha256,
        sources=[source],
    )
    validator = CitationValidator(documents)

    foreign_check = validator.validate(
        request,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    owner_check = validator.validate(
        request,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    omitted_check = validator.validate(
        request,
        workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    unknown_check = validator.validate(
        request,
        workspace_id="workspace:citation-unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert foreign_check.status == "verified"
    assert foreign_check.checks[0].reason is None
    for rejected in (owner_check, omitted_check, unknown_check):
        assert rejected.status == "unverified"
        assert rejected.checks[0].reason == "source_mismatch"

    # A same-workspace admin must not validate a personal-private citation
    # authored by someone else merely because the manifest digest is valid.
    admin_principal = "principal:citation-admin"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Citation Admin', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (admin_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:citation-admin', ?, ?, 'admin', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, admin_principal),
        )

    private_document = documents.create(
        "private-citation.txt",
        "Private citation evidence is visible only to its human author.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    private_packet = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="private citation evidence"),
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [item.document_id for item in private_packet.sources] == [private_document["id"]]
    private_source = private_packet.sources[0]
    private_request = CitationValidationRequest(
        answer=f"Private source [{private_source.citation_id}]",
        manifest_sha256=private_packet.manifest_sha256,
        sources=private_packet.sources,
    )
    author_result = validator.validate(
        private_request, workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    admin_result = validator.validate(
        private_request, workspace_id=foreign_workspace,
        principal_id=admin_principal,
    )
    assert author_result.status == "verified"
    assert admin_result.status == "unverified"
    assert admin_result.checks[0].reason == "source_mismatch"



def test_http_citation_validation_does_not_resolve_foreign_workspace_manifest(
    tmp_path,
):
    from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest
    from humanity_os.citation_verification import CitationValidationRequest

    database = tmp_path / "citation-http-tenant-oracle.sqlite3"
    app = create_app(str(database))
    documents = app.state.document_store
    foreign_workspace = "workspace:citation-http-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'citation-http-foreign', 'Citation HTTP Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:citation-http-foreign', ?, ?, 'owner',
                         'active', '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    document = documents.create(
        "foreign-http-citation.txt",
        "Vermilion citation marker belongs to the foreign workspace only.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    packet = AnswerContextBuilder(documents).build(
        AnswerContextRequest(query="vermilion citation marker"),
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(packet.sources) == 1
    assert packet.sources[0].document_id == document["id"]

    source = packet.sources[0]
    request = CitationValidationRequest(
        answer=f"Foreign evidence [{source.citation_id}]",
        manifest_sha256=packet.manifest_sha256,
        sources=[source],
    )
    client = TestClient(app, client=("127.0.0.1", 50931))
    session_token, csrf_token = app.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    client.cookies.set("humanity_session", session_token)

    valid_workspace = client.post(
        "/v1/answers/validate",
        json=request.model_dump(mode="json"),
        headers={
            "X-Humanity-Workspace": foreign_workspace,
            "X-CSRF-Token": csrf_token,
        },
    )
    assert valid_workspace.status_code == 200, valid_workspace.text
    assert valid_workspace.json()["status"] == "verified"

    # Replaying the same valid citation ID and manifest from the owner's
    # other workspace must not disclose the foreign document or verify it.
    foreign_replay = client.post(
        "/v1/answers/validate",
        json=request.model_dump(mode="json"),
        headers={
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            "X-CSRF-Token": csrf_token,
        },
    )
    assert foreign_replay.status_code == 200, foreign_replay.text
    payload = foreign_replay.json()
    assert payload["status"] == "unverified"
    assert payload["checks"][0]["reason"] == "source_mismatch"
    assert payload["checks"][0]["citation_id"] == source.citation_id
    assert set(payload["checks"][0]) == {"citation_id", "status", "reason"}
    assert document["id"] not in str(payload)
    assert "foreign-http-citation.txt" not in str(payload)
    assert "Vermilion citation marker" not in str(payload)
    assert source.document_hash not in str(payload)
    assert source.chunk_id not in str(payload)
    # An unknown workspace selector must fail before citation lookup and
    # must not turn the validation endpoint into a workspace-existence oracle.
    unknown_workspace = client.post(
        "/v1/answers/validate",
        json=request.model_dump(mode="json"),
        headers={
            "X-Humanity-Workspace": "workspace:citation-http-unknown",
            "X-CSRF-Token": csrf_token,
        },
    )
    assert unknown_workspace.status_code == 403, unknown_workspace.text
    assert document["id"] not in unknown_workspace.text
    assert "foreign-http-citation.txt" not in unknown_workspace.text
    assert "Vermilion citation marker" not in unknown_workspace.text
    assert source.document_hash not in unknown_workspace.text
    assert source.chunk_id not in unknown_workspace.text

