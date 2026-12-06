"""Tests for the sign-off ledger: ordering, idempotency, withdrawal, read-back."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.groupforward.ledger import (
    OriginalNotFound,
    ReceiptNotFound,
    RequestKeyConflict,
    SignOffLedger,
    SignoffRejected,
)


def groups(n=2, prefix="g"):
    return [{"group_id": f"{prefix}-{i}", "member_ids": [f"a{i}", f"b{i}"]} for i in range(n)]


def test_original_manuscript_is_immutable_and_readable():
    ledger = SignOffLedger()
    draft = {"draft_id": "D1", "groups": [{"group_id": "G", "member_ids": ["x", "y"]}]}
    stored = ledger.store_original(draft)
    stored["groups"][0]["member_ids"].append("z")  # mutate the returned copy
    again = ledger.read_original("D1")
    assert again["groups"][0]["member_ids"] == ["x", "y"]
    with pytest.raises(OriginalNotFound):
        ledger.read_original("missing")
    # Same id with different content is a conflict.
    with pytest.raises(RequestKeyConflict):
        ledger.store_original({"draft_id": "D1", "groups": [{"group_id": "G2", "member_ids": ["q"]}]})


def test_seed_history_is_ordered_and_deduplicated():
    ledger = SignOffLedger()
    ledger.seed_history("S1", [
        {"receipt_id": "R2", "seq": 2, "groups": [{"group_id": "g", "member_ids": ["a"]}]},
        {"receipt_id": "R1", "seq": 1, "groups": [{"group_id": "g", "member_ids": ["a"]}]},
    ])
    ledger.seed_history("S1", [
        {"receipt_id": "R1", "seq": 1, "groups": [{"group_id": "g", "member_ids": ["a"]}]},
    ])
    history = ledger.history("S1")
    assert [r["receipt_id"] for r in history] == ["R1", "R2"]
    assert len(ledger.journal()) == 2  # duplicate seed not journaled twice


def test_sign_assigns_sequence_and_journal():
    ledger = SignOffLedger()
    response = ledger.sign("S1", groups(1), key="k1", actor="clerk")
    assert response["replayed"] is False
    assert response["order"] == 1
    assert response["receipt"]["seq"] == 1
    assert response["receipt"]["receipt_id"] == "R-00001"
    assert ledger.history("S1")[0]["groups"][0]["member_ids"] == ["a0", "b0"]
    assert ledger.journal()[-1]["action"] == "signoff.recorded"


def test_idempotent_retry_replays_without_duplicate():
    ledger = SignOffLedger()
    payload = groups(2)
    first = ledger.sign("S1", payload, key="same-key")
    second = ledger.sign("S1", [dict(g) for g in payload], key="same-key")
    assert second["replayed"] is True
    assert second["receipt"]["receipt_id"] == first["receipt"]["receipt_id"]
    assert len(ledger.history("S1")) == 1
    sign_events = [e for e in ledger.journal() if e["action"] == "signoff.recorded"]
    assert len(sign_events) == 1
    # Same key, different payload -> conflict.
    with pytest.raises(RequestKeyConflict):
        ledger.sign("S1", groups(1, prefix="other"), key="same-key")


def test_concurrent_distinct_signoffs_are_linearized_in_order():
    ledger = SignOffLedger()
    barrier = threading.Barrier(12)

    def sign(i):
        barrier.wait()
        return ledger.sign("S1", groups(1, prefix=f"g{i}"), key=f"key-{i}", actor=f"t{i}")

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(sign, range(12)))
    orders = sorted(r["order"] for r in results)
    assert orders == list(range(1, 13))
    history = ledger.history("S1")
    assert len(history) == 12
    seqs = sorted(r["seq"] for r in history)
    assert seqs == list(range(1, 13))
    assert len({r["receipt"]["receipt_id"] for r in results}) == 12


def test_concurrent_same_key_storm_creates_one_receipt():
    ledger = SignOffLedger()
    barrier = threading.Barrier(10)
    payload = groups(3)

    def sign(_i):
        barrier.wait()
        return ledger.sign("S1", payload, key="storm-key")

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(sign, range(10)))
    assert len(ledger.history("S1")) == 1
    assert sum(1 for r in results if r["replayed"] is False) == 1
    assert sum(1 for r in results if r["replayed"] is True) == 9
    assert {r["receipt"]["receipt_id"] for r in results} == {"R-00001"}


def test_validator_rejection_appends_nothing():
    def reject(receipt, _history):
        raise SignoffRejected("nope")

    ledger = SignOffLedger(validator=reject)
    with pytest.raises(SignoffRejected):
        ledger.sign("S1", groups(1))
    assert ledger.history("S1") == []
    assert ledger.journal() == []


def test_withdraw_marks_but_keeps_grouping_in_history():
    ledger = SignOffLedger()
    ledger.seed_history("S1", [
        {"receipt_id": "H1", "seq": 1, "groups": [
            {"group_id": "G1", "member_ids": ["a", "b", "c"]},
            {"group_id": "G2", "member_ids": ["d", "e"]},
        ]},
    ])
    result = ledger.withdraw("S1", "H1", key="w1", reason="recall")
    assert result["receipt"]["withdrawn"] is True
    history = ledger.history("S1")
    assert len(history) == 1  # row retained
    assert history[0]["withdrawn"] is True
    # Withdrawn history is still returned by default and by explicit flag.
    assert len(ledger.history("S1", include_withdrawn=True)) == 1
    assert ledger.history("S1", include_withdrawn=False) == []
    event = ledger.journal()[-1]
    assert event["action"] == "group.withdrawn"
    assert event["details"]["receipt_id"] == "H1"
    # Retry with the same key and the identical payload replays.
    replay = ledger.withdraw("S1", "H1", key="w1", reason="recall")
    assert replay["replayed"] is True
    assert sum(e["action"] == "group.withdrawn" for e in ledger.journal()) == 1
    # Unknown target -> 404-style error.
    with pytest.raises(ReceiptNotFound):
        ledger.withdraw("S1", "NOPE")


def test_withdraw_single_group_marker():
    ledger = SignOffLedger()
    ledger.seed_history("S1", [
        {"receipt_id": "H1", "seq": 1, "groups": [
            {"group_id": "G1", "member_ids": ["a", "b"]},
            {"group_id": "G2", "member_ids": ["c", "d"]},
        ]},
    ])
    result = ledger.withdraw("S1", "G2")
    assert result["withdrawn_group_id"] == "G2"
    receipt = ledger.history("S1")[0]
    assert receipt["withdrawn"] is False
    assert receipt["withdrawn_group_ids"] == ["G2"]
    # The grouping itself is still fully readable.
    assert {g["group_id"]: g["member_ids"] for g in receipt["groups"]}["G2"] == ["c", "d"]
