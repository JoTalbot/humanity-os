from __future__ import annotations

import asyncio
import sqlite3

import pytest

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
