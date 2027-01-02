from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "probe_outbox_capability_revocation.py"
SPEC = importlib.util.spec_from_file_location("outbox_capability_revocation", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_revoke_before_claim_rejects_new_attempt():
    model = MODULE.Model()
    model.revoke()
    assert model.claim("attempt-1") is False
    assert model.claim_count == 0


def test_revoke_after_claim_before_send_is_stopped_by_final_fence():
    model = MODULE.Model()
    assert model.claim("attempt-1") is True
    model.revoke()
    assert model.begin_send() is False
    assert model.operation is MODULE.Operation.CANCELLED
    assert model.claim("attempt-2") is False
    assert model.claim_count == 1


def test_revoke_after_send_fence_preserves_ambiguity_and_fences_replay():
    model = MODULE.Model()
    assert model.claim("attempt-1") is True
    assert model.begin_send() is True
    model.revoke()
    assert model.operation is MODULE.Operation.UNKNOWN
    assert model.begin_send() is False
    assert model.claim("attempt-2") is False
    assert model.claim_count == 1


def test_late_result_reconciles_only_original_attempt():
    model = MODULE.Model()
    assert model.claim("attempt-1") is True
    assert model.begin_send() is True
    model.revoke()
    assert model.record_late_success("wrong-attempt") is False
    assert model.operation is MODULE.Operation.UNKNOWN
    assert model.record_late_success("attempt-1") is True
    assert model.operation is MODULE.Operation.DELIVERED
    assert model.claim("attempt-2") is False
    assert model.revoked is True


def test_late_definitive_failure_reconciles_only_original_attempt():
    model = MODULE.Model()
    assert model.claim("attempt-1") is True
    assert model.begin_send() is True
    model.revoke()
    assert model.record_late_failure("wrong-attempt") is False
    assert model.operation is MODULE.Operation.UNKNOWN
    assert model.record_late_failure("attempt-1") is True
    assert model.operation is MODULE.Operation.FAILED
    assert model.claim("attempt-2") is False
    assert model.revoked is True
