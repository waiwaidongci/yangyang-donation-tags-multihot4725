"""Tests for historical receipt intersection and the stable-companion rule."""
import pytest

from src.groupforward.history import (
    HistoryError,
    companion_report,
    normalize_receipt,
    stable_classes,
    stable_partners,
)


def receipt(rid, seq, groups, withdrawn=False):
    return {
        "receipt_id": rid, "seq": seq, "withdrawn": withdrawn,
        "groups": [{"group_id": gid, "member_ids": members} for gid, members in groups],
    }


def test_stable_classes_ignore_cross_receipt_group_ids():
    # Group ids differ per receipt; membership intersection must still find the
    # always-together cores.
    history = [
        receipt("R1", 1, [("g1", ["a", "b", "c"]), ("g2", ["d", "e"])]),
        receipt("R2", 2, [("other-1", ["a", "b", "c"]), ("other-2", ["d", "e"])]),
        receipt("R3", 3, [("third-1", ["a", "b", "c"]), ("third-2", ["d", "e"])]),
    ]
    classes = stable_classes(history)
    assert classes == [["a", "b", "c"], ["d", "e"]]
    partners = stable_partners(history)
    assert partners["a"] == frozenset({"b", "c"})
    assert partners["d"] == frozenset({"e"})
    report = companion_report(history, min_partners=2)
    assert report["qualified_item_ids"] == ["a", "b", "c"]
    assert report["deficient_item_ids"] == ["d", "e"]
    assert report["withdrawn_receipt_count"] == 0


def test_withdrawn_receipt_still_counts_by_default():
    history = [
        receipt("R1", 1, [("A", ["a", "b", "c", "d"])]),
        receipt("R2-W", 2, [("Aa", ["a", "b"]), ("Ab", ["c", "d"])], withdrawn=True),
        receipt("R3", 3, [("A3", ["a", "b", "c", "d"])]),
    ]
    # Including the withdrawn split: only the pairs survive the intersection.
    assert stable_classes(history) == [["a", "b"], ["c", "d"]]
    partners = stable_partners(history)
    assert partners["a"] == frozenset({"b"})
    # Excluding the withdrawn receipt restores the four-core.
    assert stable_classes(history, include_withdrawn=False) == [["a", "b", "c", "d"]]
    report = companion_report(history)
    assert report["withdrawn_receipt_count"] == 1
    assert set(report["deficient_item_ids"]) == {"a", "b", "c", "d"}


def test_garment_absent_from_a_receipt_has_no_stable_partners():
    history = [
        receipt("R1", 1, [("A", ["a", "b"]), ("S", ["z"])]),
        receipt("R2", 2, [("A2", ["a", "b"])]),  # z missing
        receipt("R3", 3, [("A3", ["a", "b"]), ("S3", ["z"])]),
    ]
    partners = stable_partners(history)
    assert partners["a"] == frozenset({"b"})
    assert partners["z"] == frozenset()
    assert stable_classes(history) == [["a", "b"]]


def test_malformed_receipts_raise():
    with pytest.raises(HistoryError):
        normalize_receipt({"receipt_id": "x", "groups": []})
    with pytest.raises(HistoryError):
        normalize_receipt({"receipt_id": "x", "groups": [{"group_id": "g", "member_ids": []}]})
    with pytest.raises(HistoryError):
        normalize_receipt({
            "receipt_id": "x",
            "groups": [{"group_id": "g", "member_ids": ["a", "a"]}],
        })
    with pytest.raises(HistoryError):
        normalize_receipt({
            "receipt_id": "x",
            "groups": [
                {"group_id": "g1", "member_ids": ["a", "b"]},
                {"group_id": "g2", "member_ids": ["b", "c"]},
            ],
        }, station_id="st")
    # Analysis-only receipts may omit station_id; the ledger injects it.
    normalized = normalize_receipt(receipt("x", 1, [("g", ["a"])]))
    assert normalized.receipt_id == "x" and normalized.station_id == ""


def test_ordering_is_by_seq_then_id():
    history = [
        receipt("R3", 3, [("g", ["a", "b"])]),
        receipt("R1", 1, [("g", ["a", "b"])]),
        receipt("R2", 2, [("g", ["a", "b"])]),
    ]
    ordered = [r.receipt_id for r in stable_partners.__globals__["order_receipts"](history)]
    assert ordered == ["R1", "R2", "R3"]
