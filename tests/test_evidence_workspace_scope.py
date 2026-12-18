import pytest

from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize("method_name", ["list_for_knowledge", "latest_for_knowledge"])
def test_evidence_reads_reject_explicit_null_scope_before_database_access(
    tmp_path, monkeypatch, method_name
):
    store = EvidenceAssessmentStore(tmp_path / "knowledge.sqlite3")

    def unexpected_connect():
        raise AssertionError("database connection must not be opened for an unscoped read")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    method = getattr(store, method_name)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        method("knowledge-1", workspace_id=None, principal_id=None)


def test_derived_assessment_reads_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "missing-authorship.sqlite3"
    claims = ClaimAssessmentStore(database)
    evidence = EvidenceAssessmentStore(database)

    assert claims.list_for_claim("claim:missing", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert claims.latest_for_claims(["claim:missing"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert evidence.list_for_knowledge(
        "knowledge:missing", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.latest_for_knowledge(
        "knowledge:missing", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []


@pytest.mark.parametrize("method_name", ["list_for_knowledge", "latest_for_knowledge"])
def test_evidence_reads_reject_omitted_workspace_and_principal_scope_before_database_access(
    tmp_path, monkeypatch, method_name
):
    store = EvidenceAssessmentStore(tmp_path / "omitted-scope.sqlite3")

    def unexpected_connect():
        raise AssertionError("database connection must not be opened for an omitted scope")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    method = getattr(store, method_name)

    with pytest.raises(TypeError):
        method("knowledge-1")
    with pytest.raises(TypeError):
        method("knowledge-1", workspace_id=OWNER_WORKSPACE_ID)


def test_evidence_creation_requires_explicit_workspace_and_actor_identity(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.models import EvidenceAssessment

    store = EvidenceAssessmentStore(tmp_path / "omitted-create-scope.sqlite3")
    assessment = EvidenceAssessment(
        id="assessment-omitted-scope", knowledge_id="knowledge-1", source_id="source-1",
        actor="owner", assessed_at=datetime.now(UTC), stance="supports", status="assessed",
        method="manual", notes="Explicit scope must be supplied by every caller.",
    )

    def unexpected_connect():
        raise AssertionError("database connection must not be opened for omitted identity")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    with pytest.raises(TypeError):
        store.create(assessment)
    with pytest.raises(TypeError):
        store.create(assessment, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError):
        store.create(assessment, workspace_id=OWNER_WORKSPACE_ID)



@pytest.mark.parametrize(
    ("workspace_id", "actor_id"),
    [
        (None, OWNER_PRINCIPAL_ID),
        ("", OWNER_PRINCIPAL_ID),
        (OWNER_WORKSPACE_ID, None),
        (OWNER_WORKSPACE_ID, ""),
    ],
)
def test_evidence_creation_rejects_empty_workspace_or_actor_before_database_access(
    tmp_path, monkeypatch, workspace_id, actor_id
):
    from datetime import UTC, datetime

    from humanity_os.models import EvidenceAssessment

    store = EvidenceAssessmentStore(tmp_path / "empty-create-scope.sqlite3")
    assessment = EvidenceAssessment(
        id="assessment-empty-scope", knowledge_id="knowledge-1", source_id="source-1",
        actor="system", assessed_at=datetime.now(UTC), stance="supports", status="assessed",
        method="manual", notes="Empty scope must be rejected before database access.",
    )

    def unexpected_connect():
        raise AssertionError("database connection must not be opened for an empty identity")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    with pytest.raises(
        ValueError,
        match="explicit workspace scope and actor identity",
    ):
        store.create(assessment, workspace_id=workspace_id, actor_id=actor_id)
