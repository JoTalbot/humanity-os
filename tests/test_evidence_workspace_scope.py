import pytest

from humanity_os.evidence import EvidenceAssessmentStore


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
        method("knowledge-1", workspace_id=None)
