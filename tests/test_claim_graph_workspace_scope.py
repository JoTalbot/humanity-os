import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import ClaimAssessment, ClaimNode, ClaimRelation, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _workspace(database, workspace_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, ?, ?, 'personal', 'private', ?, '2026-12-22T00:00:00+00:00')""",
            (workspace_id, workspace_id.rsplit(":", 1)[1], workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-22T00:00:00+00:00')""",
            (f"membership:{workspace_id}", workspace_id, OWNER_PRINCIPAL_ID),
        )


def _knowledge(app, workspace_id, title):
    record = KnowledgeRecord(kind="claim", title=title, content="Workspace-bound source.")
    app.state.knowledge_store.create(
        record, workspace_id=workspace_id, actor_id=OWNER_PRINCIPAL_ID
    )
    return record


def _claim(knowledge_id, statement):
    return ClaimNode(
        knowledge_id=knowledge_id,
        statement=statement,
        actor="owner",
    )


def test_claim_creation_rejects_knowledge_from_another_workspace_without_partial_write(tmp_path):
    database = tmp_path / "claim-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    foreign = _knowledge(app, "workspace:other", "Foreign source")

    claim = _claim(foreign.id, "A claim attached to a foreign source.")
    with pytest.raises(ValueError, match="outside the requested workspace"):
        app.state.claim_graph_store.create_claim(
            claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims WHERE id = ?", (claim.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claims' AND resource_id = ?",
            (claim.id,),
        ).fetchone()[0] == 0


def test_claim_relation_rejects_cross_workspace_endpoint_without_partial_write(tmp_path):
    database = tmp_path / "claim-relation-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    local_source = _knowledge(app, OWNER_WORKSPACE_ID, "Local source")
    foreign_source = _knowledge(app, "workspace:other", "Foreign source")
    local_claim = app.state.claim_graph_store.create_claim(
        _claim(local_source.id, "Local claim."), workspace_id=OWNER_WORKSPACE_ID
    )
    foreign_claim = app.state.claim_graph_store.create_claim(
        _claim(foreign_source.id, "Foreign claim."), workspace_id="workspace:other"
    )
    relation = ClaimRelation(
        source_claim_id=local_claim.id,
        target_claim_id=foreign_claim.id,
        relation="supports",
        rationale="Must not bridge workspaces.",
        actor="owner",
    )

    with pytest.raises(ValueError, match="endpoints must belong"):
        app.state.claim_graph_store.create_relation(
            relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?", (relation.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_relations' AND resource_id = ?",
            (relation.id,),
        ).fetchone()[0] == 0



def test_claim_assessment_rejects_claim_from_another_workspace_without_partial_write(tmp_path):
    database = tmp_path / "claim-assessment-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    foreign_source = _knowledge(app, "workspace:other", "Foreign assessment source")
    foreign_claim = app.state.claim_graph_store.create_claim(
        _claim(foreign_source.id, "Foreign claim."),
        workspace_id="workspace:other",
    )
    assessment = ClaimAssessment(
        claim_id=foreign_claim.id,
        classification="fact",
        rationale="Must remain in the claim's workspace.",
        actor="owner",
    )

    with pytest.raises(ValueError, match="outside the requested workspace"):
        app.state.claim_assessment_store.create(
            assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?", (assessment.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_assessments' AND resource_id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0



def test_claim_assessment_reads_respect_private_source_author(tmp_path):
    database = tmp_path / "claim-assessment-private-read.sqlite3"
    app = create_app(str(database))
    source = _knowledge(app, OWNER_WORKSPACE_ID, "Private claim source")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'private' WHERE id = ?", (source.id,)
        )
    claim = app.state.claim_graph_store.create_claim(
        _claim(source.id, "A private-source claim."),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="fact",
        rationale="Assessment attached to a private source.",
        actor="owner",
    )
    app.state.claim_assessment_store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    store = app.state.claim_assessment_store
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [assessment]
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:other",
    ) == []
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [assessment]
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:other",
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []

    # A legacy/partially migrated database may not have the authorship table.
    # Missing metadata must not disable private-source visibility enforcement.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []

def test_claim_assessment_reads_fail_closed_on_unknown_source_visibility(tmp_path):
    database = tmp_path / "claim-assessment-unknown-visibility.sqlite3"
    app = create_app(str(database))
    source = _knowledge(app, OWNER_WORKSPACE_ID, "Unknown-visibility claim source")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'unrecognized' WHERE id = ?",
            (source.id,),
        )
    claim = app.state.claim_graph_store.create_claim(
        _claim(source.id, "A claim with unknown source visibility."),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="fact",
        rationale="Unknown source visibility must not expose this assessment.",
        actor="owner",
    )
    app.state.claim_assessment_store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    store = app.state.claim_assessment_store
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    # Omitting the principal must not turn an unknown visibility into public data.
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []

