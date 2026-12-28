"""Adversarial transition tests for the in-memory witness protocol model."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from research_prototypes.quota_rollback_witness import WitnessRecord
from research_prototypes.quota_witness_protocol import (
    WitnessLedger,
    WitnessOperation,
    advance_witness,
    register_fencing_epoch,
    restore_ledger,
    snapshot_ledger,
)

_GENESIS = WitnessRecord(0, 0, "0" * 64, "genesis")
_TARGET = WitnessRecord(5, 1, "a" * 64, "receipt-1")


def _operation(
    *,
    operation_id="op-1",
    expected=_GENESIS,
    target=_TARGET,
    receipt_id="receipt-1",
    fencing_epoch=7,
):
    return WitnessOperation(
        operation_id=operation_id,
        expected=expected,
        target=target,
        receipt_id=receipt_id,
        fencing_epoch=fencing_epoch,
    )


def test_valid_transition_advances_once_and_exact_retry_is_idempotent():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()

    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    assert ledger.current == _TARGET
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_already_committed"
    assert ledger.current == _TARGET


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"quorum_available": False}, "witness_quorum_unavailable"),
        (
            {"receipt_authenticated": False},
            "fail_closed_unauthenticated_receipt",
        ),
    ],
)
def test_unavailable_quorum_or_untrusted_receipt_never_advances(kwargs, expected):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    inputs = {"quorum_available": True, "receipt_authenticated": True}
    inputs.update(kwargs)

    assert advance_witness(ledger, _operation(), **inputs) == expected
    assert ledger.current == _GENESIS
    assert ledger.operations == {}


def test_quorum_recovery_retries_the_same_operation():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()

    assert advance_witness(
        ledger, operation, quorum_available=False, receipt_authenticated=True
    ) == "witness_quorum_unavailable"
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"


@pytest.mark.parametrize(
    ("operation", "epoch", "expected"),
    [
        (
            _operation(fencing_epoch=6),
            7,
            "fail_closed_stale_fencing_epoch",
        ),
        (
            _operation(fencing_epoch=8),
            7,
            "fail_closed_unregistered_fencing_epoch",
        ),
        (
            _operation(expected=WitnessRecord(4, 0, "0" * 64, "prior-op")),
            7,
            "fail_closed_stale_predecessor",
        ),
        (
            _operation(receipt_id="different-receipt"),
            7,
            "fail_closed_receipt_target_mismatch",
        ),
        (
            _operation(target=WitnessRecord(5, 3, "a" * 64, "receipt-1")),
            7,
            "fail_closed_nonmonotonic_target",
        ),
    ],
)
def test_conflicting_or_stale_transition_is_rejected_without_mutation(
    operation, epoch, expected
):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=epoch)

    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == expected
    assert ledger.current == _GENESIS
    assert ledger.operations == {}


def test_operation_id_cannot_be_reused_for_an_altered_target():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    first = _operation()
    altered = _operation(target=WitnessRecord(6, 1, "b" * 64, "receipt-2"))

    assert advance_witness(
        ledger, first, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    assert advance_witness(
        ledger, altered, quorum_available=True, receipt_authenticated=True
    ) == "fail_closed_operation_id_conflict"
    assert ledger.current == _TARGET


def test_invalid_epoch_and_non_boolean_adapter_assertions_raise():
    with pytest.raises(ValueError, match="invalid witness operation"):
        advance_witness(
            WitnessLedger(_GENESIS, fencing_epoch=7),
            _operation(fencing_epoch=True),
            quorum_available=True,
            receipt_authenticated=True,
        )
    with pytest.raises(ValueError, match="invalid witness operation"):
        advance_witness(
            WitnessLedger(_GENESIS, fencing_epoch=7),
            _operation(),
            quorum_available=1,
            receipt_authenticated=True,
        )


def test_idempotent_retry_still_requires_quorum_and_authenticated_receipt():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"

    assert advance_witness(
        ledger, operation, quorum_available=False, receipt_authenticated=True
    ) == "witness_quorum_unavailable"
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=False
    ) == "fail_closed_unauthenticated_receipt"
    assert ledger.current == _TARGET


def test_operation_id_cannot_be_reused_with_a_different_predecessor():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    first = _operation()
    altered = _operation(
        expected=WitnessRecord(1, 0, "0" * 64, "prior-op")
    )

    assert advance_witness(
        ledger, first, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    assert advance_witness(
        ledger, altered, quorum_available=True, receipt_authenticated=True
    ) == "fail_closed_operation_id_conflict"
    assert ledger.current == _TARGET


def test_registered_new_epoch_fences_the_previous_leader():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    assert register_fencing_epoch(
        ledger, 8, quorum_available=True, epoch_authorized=True
    ) == "fencing_epoch_registered"
    assert ledger.fencing_epoch == 8

    assert advance_witness(
        ledger,
        _operation(fencing_epoch=7),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "fail_closed_stale_fencing_epoch"
    assert advance_witness(
        ledger,
        _operation(fencing_epoch=8),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "witness_advanced"


@pytest.mark.parametrize(
    ("epoch", "quorum", "authorized", "expected"),
    [
        (8, False, True, "witness_quorum_unavailable"),
        (8, True, False, "fail_closed_unauthorized_fencing_epoch"),
        (7, True, True, "fail_closed_nonmonotonic_fencing_epoch"),
        (6, True, True, "fail_closed_nonmonotonic_fencing_epoch"),
    ],
)
def test_fencing_registration_fails_closed(epoch, quorum, authorized, expected):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    assert register_fencing_epoch(
        ledger,
        epoch,
        quorum_available=quorum,
        epoch_authorized=authorized,
    ) == expected
    assert ledger.fencing_epoch == 7


def test_fencing_registration_rejects_bool_epoch_and_non_boolean_assertions():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    with pytest.raises(ValueError, match="invalid fencing registration"):
        register_fencing_epoch(
            ledger, True, quorum_available=True, epoch_authorized=True
        )
    with pytest.raises(ValueError, match="invalid fencing registration"):
        register_fencing_epoch(
            ledger, 8, quorum_available=1, epoch_authorized=True
        )



def test_json_restart_preserves_operation_idempotency_and_fencing_epoch():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"

    persisted = json.loads(json.dumps(snapshot_ledger(ledger)))
    restarted = restore_ledger(persisted)

    assert restarted.current == _TARGET
    assert restarted.fencing_epoch == 7
    assert advance_witness(
        restarted, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_already_committed"


def test_restart_preserves_new_epoch_and_rejects_old_leader():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    assert register_fencing_epoch(
        ledger, 8, quorum_available=True, epoch_authorized=True
    ) == "fencing_epoch_registered"
    restarted = restore_ledger(
        json.loads(json.dumps(snapshot_ledger(ledger)))
    )

    assert advance_witness(
        restarted,
        _operation(fencing_epoch=7),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "fail_closed_stale_fencing_epoch"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(schema_version=True),
        lambda value: value.update(fencing_epoch=True),
        lambda value: value.update(unknown_field="ignored"),
        lambda value: value.update(operations=[]),
    ],
)
def test_restore_rejects_malformed_snapshot_envelopes(mutate):
    snapshot = snapshot_ledger(WitnessLedger(_GENESIS, fencing_epoch=7))
    mutate(snapshot)
    with pytest.raises(ValueError):
        restore_ledger(snapshot)


def test_restore_rejects_corrupt_operation_registry_entry():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()
    assert advance_witness(
        ledger, operation, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    snapshot = snapshot_ledger(ledger)
    snapshot["operations"]["op-1"]["target"]["revision"] = 99

    with pytest.raises(ValueError, match="invalid witness snapshot operation"):
        restore_ledger(snapshot)


def test_restore_rejects_operation_ahead_of_snapshot_current_head():
    snapshot = snapshot_ledger(WitnessLedger(_GENESIS, fencing_epoch=7))
    snapshot["operations"]["future-op"] = {
        "expected": {
            "sequence": 4,
            "revision": 1,
            "digest": "b" * 64,
            "receipt_id": "prior-receipt",
        },
        "target": {
            "sequence": 5,
            "revision": 2,
            "digest": "c" * 64,
            "receipt_id": "future-receipt",
        },
        "receipt_id": "future-receipt",
        "fencing_epoch": 7,
    }

    with pytest.raises(ValueError, match="invalid witness snapshot operation"):
        restore_ledger(snapshot)



def test_restore_rejects_operation_registry_with_a_missing_predecessor():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    first = _operation()
    second = _operation(
        operation_id="op-2",
        expected=_TARGET,
        target=WitnessRecord(6, 2, "b" * 64, "receipt-2"),
        receipt_id="receipt-2",
    )
    assert advance_witness(
        ledger, first, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    assert advance_witness(
        ledger, second, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"

    snapshot = snapshot_ledger(ledger)
    del snapshot["operations"]["op-1"]

    with pytest.raises(ValueError, match="invalid witness operation history"):
        restore_ledger(snapshot)



def test_snapshot_restore_cannot_detect_replacement_with_valid_older_snapshot():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    older_snapshot = json.loads(json.dumps(snapshot_ledger(ledger)))
    assert advance_witness(
        ledger,
        _operation(),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "witness_advanced"

    # A structurally valid old image is indistinguishable without an external
    # monotonic trust root; this is a documented negative control, not safety.
    restored = restore_ledger(older_snapshot)
    assert restored.current == _GENESIS
    assert restored.operations == {}


def _two_operation_ledger_with_increasing_epochs(second_epoch=8):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=second_epoch)
    assert advance_witness(
        ledger,
        _operation(fencing_epoch=7),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "witness_advanced"
    second = _operation(
        operation_id="op-2",
        expected=_TARGET,
        target=WitnessRecord(6, 2, "b" * 64, "receipt-2"),
        receipt_id="receipt-2",
        fencing_epoch=second_epoch,
    )
    assert advance_witness(
        ledger, second, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    return ledger


def test_restore_rejects_decreasing_fencing_epoch_in_linked_history():
    snapshot = snapshot_ledger(_two_operation_ledger_with_increasing_epochs())
    snapshot["operations"]["op-2"]["fencing_epoch"] = 6

    with pytest.raises(ValueError, match="invalid witness operation history"):
        restore_ledger(snapshot)


def test_snapshot_export_rejects_decreasing_fencing_epoch_in_linked_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    expected, target, receipt_id, _ = ledger.operations["op-2"]
    ledger.operations["op-2"] = (expected, target, receipt_id, 6)

    with pytest.raises(ValueError, match="invalid witness operation history"):
        snapshot_ledger(ledger)


@pytest.mark.parametrize("second_epoch", [7, 8])
def test_restore_accepts_equal_or_increasing_fencing_epoch_history(second_epoch):
    snapshot = snapshot_ledger(
        _two_operation_ledger_with_increasing_epochs(second_epoch)
    )
    restored = restore_ledger(json.loads(json.dumps(snapshot)))

    assert restored.current == WitnessRecord(6, 2, "b" * 64, "receipt-2")
    assert restored.operations["op-1"][3] == 7
    assert restored.operations["op-2"][3] == second_epoch


@pytest.mark.parametrize("invalid_epoch", [True, 7.0, "7"])
def test_restore_rejects_non_integer_operation_fencing_epoch(invalid_epoch):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    assert advance_witness(
        ledger, _operation(), quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    snapshot = snapshot_ledger(ledger)
    snapshot["operations"]["op-1"]["fencing_epoch"] = invalid_epoch

    with pytest.raises(ValueError, match="invalid witness snapshot operation"):
        restore_ledger(snapshot)


@pytest.mark.parametrize("invalid_epoch", [True, 7.0, "7"])
def test_snapshot_export_rejects_non_integer_operation_fencing_epoch(invalid_epoch):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    assert advance_witness(
        ledger, _operation(), quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    expected, target, receipt_id, _ = ledger.operations["op-1"]
    ledger.operations["op-1"] = (expected, target, receipt_id, invalid_epoch)

    with pytest.raises(ValueError, match="invalid witness operation registry"):
        snapshot_ledger(ledger)



def test_model_does_not_authenticate_a_forged_receipt_without_adapter_proof():
    """Pin the trust boundary: True is a caller assertion, not verification."""
    forged = _operation(
        operation_id="caller-forged-op",
        target=WitnessRecord(5, 1, "f" * 64, "caller-forged-receipt"),
        receipt_id="caller-forged-receipt",
    )
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)

    # The model accepts this because its adapter seam is deliberately a bool.
    # A production witness must verify signed receipt bytes/identity itself.
    assert advance_witness(
        ledger,
        forged,
        quorum_available=True,
        receipt_authenticated=True,
    ) == "witness_advanced"
    assert ledger.current == forged.target



def test_ledger_constructor_rejects_incomplete_operation_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    operations = dict(ledger.operations)
    del operations["op-1"]

    with pytest.raises(ValueError, match="invalid witness operation history"):
        WitnessLedger(
            current=ledger.current,
            fencing_epoch=ledger.fencing_epoch,
            operations=operations,
        )


def test_ledger_constructor_rejects_malformed_operation_registry():
    with pytest.raises(ValueError, match="invalid witness operation registry"):
        WitnessLedger(
            current=_GENESIS,
            fencing_epoch=7,
            operations={"": (_GENESIS, _TARGET, "receipt-1", 7)},
        )


def test_advance_rejects_mutated_incomplete_ledger_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    del ledger.operations["op-1"]
    before = ledger.current

    with pytest.raises(ValueError, match="invalid witness operation history"):
        advance_witness(
            ledger,
            _operation(
                operation_id="op-3",
                expected=before,
                target=WitnessRecord(7, 3, "c" * 64, "receipt-3"),
                receipt_id="receipt-3",
                fencing_epoch=8,
            ),
            quorum_available=True,
            receipt_authenticated=True,
        )

    assert ledger.current == before
    assert "op-3" not in ledger.operations


def test_advance_rejects_invalid_mutated_fencing_epoch():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    ledger.fencing_epoch = True

    with pytest.raises(ValueError, match="invalid fencing epoch"):
        advance_witness(
            ledger,
            _operation(),
            quorum_available=True,
            receipt_authenticated=True,
        )

    assert ledger.current == _GENESIS
    assert ledger.operations == {}


def test_receipt_id_cannot_be_reused_for_a_second_revision():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    first = _operation()
    second = _operation(
        operation_id="op-2",
        expected=_TARGET,
        target=WitnessRecord(6, 2, "b" * 64, "receipt-1"),
        receipt_id="receipt-1",
    )

    assert advance_witness(
        ledger, first, quorum_available=True, receipt_authenticated=True
    ) == "witness_advanced"
    assert advance_witness(
        ledger, second, quorum_available=True, receipt_authenticated=True
    ) == "fail_closed_receipt_reuse"
    assert ledger.current == _TARGET
    assert set(ledger.operations) == {"op-1"}


def test_restore_rejects_duplicate_receipt_ids_across_operation_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    snapshot = snapshot_ledger(ledger)
    snapshot["operations"]["op-2"]["receipt_id"] = "receipt-1"
    snapshot["operations"]["op-2"]["target"]["receipt_id"] = "receipt-1"
    snapshot["current"]["receipt_id"] = "receipt-1"

    with pytest.raises(ValueError, match="invalid witness operation history"):
        restore_ledger(snapshot)


def test_snapshot_export_rejects_duplicate_receipt_ids_across_operation_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    expected, target, _, epoch = ledger.operations["op-2"]
    duplicate_target = WitnessRecord(
        target.sequence, target.revision, target.digest, "receipt-1"
    )
    ledger.operations["op-2"] = (
        expected,
        duplicate_target,
        "receipt-1",
        epoch,
    )
    ledger.current = duplicate_target

    with pytest.raises(ValueError, match="invalid witness operation history"):
        snapshot_ledger(ledger)


def test_concurrent_identical_transitions_serialize_to_one_commit_and_retries():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()
    workers = 12
    barrier = Barrier(workers)

    def submit():
        barrier.wait()
        return advance_witness(
            ledger,
            operation,
            quorum_available=True,
            receipt_authenticated=True,
        )

    with ThreadPoolExecutor(max_workers=workers) as executor:
        outcomes = list(executor.map(lambda _: submit(), range(workers)))

    assert outcomes.count("witness_advanced") == 1
    assert outcomes.count("witness_already_committed") == workers - 1
    assert ledger.current == _TARGET
    assert ledger.operations == {
        "op-1": (_GENESIS, _TARGET, "receipt-1", 7)
    }


def test_snapshot_waits_for_transition_lock_and_captures_consistent_state():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    operation = _operation()

    started = Event()

    def take_snapshot():
        started.set()
        return snapshot_ledger(ledger)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with ledger._transition_lock:
            pending = executor.submit(take_snapshot)
            assert started.wait(timeout=2)
            assert not pending.done()
            assert advance_witness(
                ledger,
                operation,
                quorum_available=True,
                receipt_authenticated=True,
            ) == "witness_advanced"

        snapshot = pending.result(timeout=2)
    assert snapshot["current"]["revision"] == 1
    assert set(snapshot["operations"]) == {"op-1"}


def test_fencing_registration_waits_for_inflight_transition_lock():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    started = Event()

    def register_new_leader():
        started.set()
        return register_fencing_epoch(
            ledger, 8, quorum_available=True, epoch_authorized=True
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        with ledger._transition_lock:
            pending = executor.submit(register_new_leader)
            assert started.wait(timeout=2)
            assert not pending.done()
            assert ledger.fencing_epoch == 7

        assert pending.result(timeout=2) == "fencing_epoch_registered"

    assert ledger.fencing_epoch == 8
    # Once the serialized registration commits, the prior leader is fenced.
    assert advance_witness(
        ledger,
        _operation(fencing_epoch=7),
        quorum_available=True,
        receipt_authenticated=True,
    ) == "fail_closed_stale_fencing_epoch"
    assert ledger.current == _GENESIS
    assert ledger.operations == {}

def test_fencing_registration_rejects_mutated_incomplete_ledger_history():
    ledger = _two_operation_ledger_with_increasing_epochs()
    del ledger.operations["op-1"]
    before_epoch = ledger.fencing_epoch
    before_head = ledger.current

    with pytest.raises(ValueError, match="invalid witness operation history"):
        register_fencing_epoch(
            ledger, 9, quorum_available=True, epoch_authorized=True
        )

    assert ledger.fencing_epoch == before_epoch
    assert ledger.current == before_head
    assert "op-1" not in ledger.operations


def test_fencing_registration_rejects_mutated_invalid_epoch():
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    ledger.fencing_epoch = True

    with pytest.raises(ValueError, match="invalid fencing epoch"):
        register_fencing_epoch(
            ledger, 8, quorum_available=True, epoch_authorized=True
        )

    assert ledger.fencing_epoch is True
    assert ledger.current == _GENESIS



def test_advance_rejects_mutated_malformed_intermediate_history_record():
    ledger = _two_operation_ledger_with_increasing_epochs()
    first_expected, first_target, first_receipt, first_epoch = ledger.operations["op-1"]
    corrupted = WitnessRecord(
        first_target.sequence,
        first_target.revision,
        "not-a-digest",
        first_target.receipt_id,
    )
    ledger.operations["op-1"] = (
        first_expected,
        corrupted,
        first_receipt,
        first_epoch,
    )
    second_expected, second_target, second_receipt, second_epoch = ledger.operations["op-2"]
    ledger.operations["op-2"] = (
        corrupted,
        second_target,
        second_receipt,
        second_epoch,
    )
    before = ledger.current

    with pytest.raises(ValueError, match="invalid witness operation history"):
        advance_witness(
            ledger,
            _operation(
                operation_id="op-3",
                expected=before,
                target=WitnessRecord(7, 3, "c" * 64, "receipt-3"),
                receipt_id="receipt-3",
                fencing_epoch=8,
            ),
            quorum_available=True,
            receipt_authenticated=True,
        )

    assert ledger.current == before
    assert "op-3" not in ledger.operations


@pytest.mark.parametrize("fingerprint", [None, (), (_GENESIS, _TARGET, "receipt-1")])
def test_advance_rejects_mutated_malformed_operation_fingerprint(fingerprint):
    ledger = WitnessLedger(_GENESIS, fencing_epoch=7)
    ledger.operations["corrupt"] = fingerprint

    with pytest.raises(ValueError, match="invalid witness operation history"):
        advance_witness(
            ledger,
            _operation(),
            quorum_available=True,
            receipt_authenticated=True,
        )

    assert ledger.current == _GENESIS
    assert ledger.operations["corrupt"] == fingerprint
