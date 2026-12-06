"""Historical sign-off groupings and the "always together" companion rule.

A receiving station has a sequence of signed receipts (历次签收).  Each receipt
records a partition of the garments it recognized into groups.  A pair of
garments are *stable companions* when they were placed in the same group in
**every** historical receipt that covers both of them -- and, for the strict
rule used here, every receipt of the station covers the evaluated roster.

Withdrawn receipts are still observations: "撤回的分组也算看过".  The ledger
keeps withdrawn receipts in the history and this module counts them unless the
caller explicitly excludes them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .tags import TagContractError

MIN_COMPANIONS = 2


class HistoryError(ValueError):
    """Raised when a receipt history is malformed."""


@dataclass(frozen=True)
class Receipt:
    """One signed grouping (or a withdrawn one) for a station."""

    receipt_id: str
    station_id: str
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    seq: int
    withdrawn: bool = False
    actor: str | None = None
    note: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    withdrawn_group_ids: tuple[str, ...] = ()

    def membership(self) -> dict[str, str]:
        """Map garment id -> group key inside this receipt."""
        membership: dict[str, str] = {}
        for group_key, member_ids in self.groups:
            for garment_id in member_ids:
                if garment_id in membership:
                    raise HistoryError(
                        f"Garment {garment_id!r} appears in two groups of receipt {self.receipt_id!r}."
                    )
                membership[garment_id] = group_key
        return membership

    def to_dict(self) -> dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "station_id": self.station_id,
            "seq": self.seq,
            "withdrawn": self.withdrawn,
            "withdrawn_group_ids": list(self.withdrawn_group_ids),
            "actor": self.actor,
            "note": self.note,
            "groups": [
                {"group_id": group_key, "member_ids": list(member_ids)}
                for group_key, member_ids in self.groups
            ],
            **({"extra": self.extra} if self.extra else {}),
        }


def normalize_receipt(raw: dict[str, Any], station_id: str | None = None, seq: int | None = None) -> Receipt:
    """Validate a JSON-ish receipt dict and turn its groups into tuples.

    ``station_id`` may be omitted for pure history analysis where all receipts
    belong to one station; the ledger always passes it explicitly.
    """
    if not isinstance(raw, dict):
        raise HistoryError("A receipt must be an object.")
    rid = str(raw.get("receipt_id") or raw.get("id") or "").strip()
    if not rid:
        raise HistoryError("A receipt needs a non-empty receipt_id.")
    sid = str(station_id or raw.get("station_id") or "").strip()
    raw_groups = raw.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise HistoryError(f"Receipt {rid} must contain at least one group.")
    groups: list[tuple[str, tuple[str, ...]]] = []
    seen_group_ids: set[str] = set()
    seen_garments: set[str] = set()
    for index, group in enumerate(raw_groups):
        if not isinstance(group, dict):
            raise HistoryError(f"Receipt {rid} group #{index} must be an object.")
        gid = str(group.get("group_id") or group.get("id") or f"r{rid}-g{index}").strip()
        if gid in seen_group_ids:
            raise HistoryError(f"Receipt {rid} repeats group id {gid!r}.")
        seen_group_ids.add(gid)
        members = group.get("member_ids") or group.get("members")
        if not isinstance(members, list) or not members:
            raise HistoryError(f"Receipt {rid} group {gid!r} needs member_ids.")
        member_ids = tuple(str(member) for member in members)
        if len(set(member_ids)) != len(member_ids):
            raise HistoryError(f"Receipt {rid} group {gid!r} repeats a garment.")
        overlap = seen_garments.intersection(member_ids)
        if overlap:
            raise HistoryError(
                f"Receipt {rid} places garments {sorted(overlap)} in more than one group."
            )
        seen_garments.update(member_ids)
        groups.append((gid, member_ids))
    receipt_seq = seq if seq is not None else raw.get("seq")
    if receipt_seq is None:
        receipt_seq = 0
    receipt_seq = int(receipt_seq)
    return Receipt(
        receipt_id=rid,
        station_id=sid,
        groups=tuple(groups),
        seq=receipt_seq,
        withdrawn=bool(raw.get("withdrawn", False)),
        withdrawn_group_ids=tuple(str(g) for g in raw.get("withdrawn_group_ids", [])),
        actor=raw.get("actor"),
        note=raw.get("note"),
        extra={k: v for k, v in raw.items() if k in ("signed_at", "idempotency_key")},
    )


def order_receipts(receipts: Iterable[Receipt | dict[str, Any]]) -> list[Receipt]:
    """Normalize and order receipts by (seq, receipt_id) -- the chronological order."""
    normalized = [r if isinstance(r, Receipt) else normalize_receipt(r) for r in receipts]
    return sorted(normalized, key=lambda r: (r.seq, r.receipt_id))


def _always_together(receipts: Iterable[Receipt | dict[str, Any]], *, include_withdrawn: bool = True) -> dict[str, frozenset[str]]:
    """Intersect each garment's group sets across every participating receipt.

    For garment ``x`` the result is the set of garments that share ``x``'s group
    in *every* receipt (including ``x`` itself).  A garment absent from any
    receipt cannot prove an "always" relation and gets an empty set.  Group ids
    are local to a receipt, so membership sets -- not group labels -- are
    intersected.
    """
    ordered = order_receipts(receipts)
    if not include_withdrawn:
        ordered = [r for r in ordered if not r.withdrawn]
    roster: set[str] = set()
    receipt_groups: list[list[frozenset[str]]] = []
    for receipt in ordered:
        groups = [frozenset(members) for _, members in receipt.groups]
        receipt_groups.append(groups)
        for group in groups:
            roster.update(group)
    always: dict[str, frozenset[str] | None] = {garment_id: None for garment_id in roster}
    for groups in receipt_groups:
        owner: dict[str, frozenset[str]] = {}
        for group in groups:
            for garment_id in group:
                owner[garment_id] = group
        for garment_id in roster:
            group = owner.get(garment_id)
            if group is None:
                always[garment_id] = frozenset()
            elif always[garment_id] is None:
                always[garment_id] = group
            else:
                always[garment_id] = always[garment_id] & group
    return {garment_id: (value or frozenset()) for garment_id, value in always.items()}


def stable_classes(
    receipts: Iterable[Receipt | dict[str, Any]],
    *,
    include_withdrawn: bool = True,
) -> list[list[str]]:
    """Return the equivalence classes of garments always grouped together.

    Classes of size one (garments with no proven companion) are omitted.  Classes
    are returned in deterministic order by their smallest garment id.
    """
    always = _always_together(receipts, include_withdrawn=include_withdrawn)
    buckets: dict[frozenset[str], list[str]] = {}
    for garment_id, companions_including_self in always.items():
        if len(companions_including_self) >= 2:
            buckets.setdefault(companions_including_self, []).append(garment_id)
    classes = [sorted(members) for members in buckets.values()]
    classes.sort(key=lambda members: members[0])
    return classes


def stable_partners(
    receipts: Iterable[Receipt | dict[str, Any]],
    *,
    include_withdrawn: bool = True,
    min_partners: int = MIN_COMPANIONS,
) -> dict[str, frozenset[str]]:
    """Map every recognized garment to its set of always-together companions."""
    always = _always_together(receipts, include_withdrawn=include_withdrawn)
    return {garment_id: (members - {garment_id}) for garment_id, members in always.items()}


def companion_report(
    receipts: Iterable[Receipt | dict[str, Any]],
    *,
    include_withdrawn: bool = True,
    min_partners: int = MIN_COMPANIONS,
) -> dict[str, Any]:
    """Human/API-readable companion audit for one station's history."""
    partners = stable_partners(receipts, include_withdrawn=include_withdrawn)
    rows = []
    qualified = []
    deficient = []
    for garment_id in sorted(partners):
        companion_ids = sorted(partners[garment_id])
        row = {
            "item_id": garment_id,
            "stable_partner_ids": companion_ids,
            "stable_partner_count": len(companion_ids),
            "has_enough_partners": len(companion_ids) >= min_partners,
        }
        rows.append(row)
        (qualified if row["has_enough_partners"] else deficient).append(garment_id)
    classes = stable_classes(receipts, include_withdrawn=include_withdrawn)
    return {
        "receipt_count": len(order_receipts(receipts)),
        "withdrawn_receipt_count": sum(
            1 for r in order_receipts(receipts) if r.withdrawn
        ),
        "min_partners": min_partners,
        "stable_classes": classes,
        "items": rows,
        "qualified_item_ids": qualified,
        "deficient_item_ids": deficient,
    }
