"""Concurrent sign-off ledger with ordering, idempotent retries and read-back.

The ledger is the system-of-record for the receiving stations' 签收.  Every
mutation takes one re-entrant lock, so concurrent sign-offs are linearized in
the order in which they reach the critical section ("并发签收按先后重验"):
each submission is re-validated against the ledger state visible at that point.

* ``Idempotency-Key`` retries with the same payload return the first receipt and
  append nothing ("重试不重复签收"); the same key with a different payload is a
  conflict.
* Withdrawing a receipt or a group only flips a marker.  The grouping stays in
  history and keeps counting as a seen observation ("撤回的分组也算看过").
* Original manuscripts are stored once, deep-copied and never mutated, so the
  original draft can always be read back ("原稿仍可回读").
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Callable

from .history import Receipt, normalize_receipt, order_receipts


class LedgerError(Exception):
    status = 400
    code = "ledger_error"


class RequestKeyConflict(LedgerError):
    status = 409
    code = "request_key_conflict"


class SignoffRejected(LedgerError):
    status = 409
    code = "signoff_rejected"


class OriginalNotFound(LedgerError):
    status = 404
    code = "original_not_found"


class ReceiptNotFound(LedgerError):
    status = 404
    code = "receipt_not_found"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_fingerprint(payload: Any) -> str:
    """Stable hash of a request payload for idempotency comparison."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def default_validate(receipt: Receipt, _history: list[Receipt]) -> None:
    """Structural re-verification: groups exist, garments are disjoint inside."""
    receipt.membership()


Validator = Callable[[Receipt, list[Receipt]], None]


class SignOffLedger:
    """In-memory, thread-safe receipt journal (the SQL store mirrors it)."""

    def __init__(self, validator: Validator | None = None) -> None:
        self._lock = threading.RLock()
        self._receipts: dict[str, list[Receipt]] = {}
        self._journal: list[dict[str, Any]] = []
        self._idempotency: dict[str, dict[str, Any]] = {}
        self._originals: dict[str, dict[str, Any]] = {}
        self._global_order = 0
        self._validator = validator or default_validate

    # ---------- immutable original manuscripts ----------

    def store_original(self, draft: dict[str, Any]) -> dict[str, Any]:
        draft_id = str(draft.get("draft_id") or draft.get("id") or "")
        if not draft_id:
            raise LedgerError("An original manuscript needs a draft_id.")
        frozen = copy.deepcopy(draft)
        with self._lock:
            existing = self._originals.get(draft_id)
            if existing is not None and canonical_fingerprint(existing) != canonical_fingerprint(frozen):
                raise RequestKeyConflict(f"draft_id {draft_id!r} already stores a different manuscript.")
            self._originals[draft_id] = frozen
            self._append_journal("original.stored", draft_id, {"groups": len(frozen.get("groups", []))})
        return copy.deepcopy(frozen)

    def read_original(self, draft_id: str) -> dict[str, Any]:
        with self._lock:
            if draft_id not in self._originals:
                raise OriginalNotFound(f"Original manuscript {draft_id!r} is not available.")
            return copy.deepcopy(self._originals[draft_id])

    def list_original_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._originals)

    # ---------- history seeding / reads ----------

    def seed_history(self, station_id: str, receipts: list[dict[str, Any]] | list[Receipt]) -> list[dict[str, Any]]:
        normalized = [
            r if isinstance(r, Receipt) else normalize_receipt(r, station_id=station_id)
            for r in receipts
        ]
        with self._lock:
            bucket = self._receipts.setdefault(station_id, [])
            known = {r.receipt_id for r in bucket}
            for receipt in order_receipts(normalized):
                if receipt.receipt_id in known:
                    continue
                bucket.append(receipt)
                self._append_journal(
                    "history.seeded", station_id,
                    {"receipt_id": receipt.receipt_id, "seq": receipt.seq, "withdrawn": receipt.withdrawn},
                )
            bucket.sort(key=lambda r: (r.seq, r.receipt_id))
        return self.history(station_id)

    def history(self, station_id: str, *, include_withdrawn: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            receipts = list(self._receipts.get(station_id, []))
        if not include_withdrawn:
            receipts = [r for r in receipts if not r.withdrawn]
        return [r.to_dict() for r in order_receipts(receipts)]

    def journal(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._journal)

    # ---------- signing ----------

    def sign(
        self,
        station_id: str,
        groups: list[dict[str, Any]],
        *,
        key: str | None = None,
        receipt_id: str | None = None,
        actor: str | None = None,
        validator: Validator | None = None,
        payload_extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a sign-off; retries with the same key replay the first receipt."""
        if not isinstance(groups, list) or not groups:
            raise SignoffRejected("A sign-off must contain at least one group.")
        payload = {"station_id": station_id, "groups": groups}
        if payload_extra:
            payload.update(payload_extra)
        fingerprint = canonical_fingerprint(payload)
        vcheck = validator or self._validator
        with self._lock:
            if key is not None:
                cached = self._idempotency.get(key)
                if cached is not None:
                    if cached["fingerprint"] != fingerprint:
                        raise RequestKeyConflict(
                            f"Idempotency-Key {key!r} was already used with a different payload."
                        )
                    replay = copy.deepcopy(cached["response"])
                    replay["replayed"] = True
                    replay["idempotency_key"] = key
                    return replay

            self._global_order += 1
            order = self._global_order
            bucket = self._receipts.setdefault(station_id, [])
            station_seq = max((r.seq for r in bucket), default=0) + 1
            rid = receipt_id or f"R-{order:05d}"
            if any(r.receipt_id == rid for r in bucket):
                raise SignoffRejected(f"receipt_id {rid!r} already exists; use a retry key instead.")
            raw = {
                "receipt_id": rid,
                "station_id": station_id,
                "seq": station_seq,
                "groups": copy.deepcopy(groups),
                "actor": actor,
            }
            receipt = normalize_receipt(raw, station_id=station_id, seq=station_seq)
            # Re-verify against the history visible after linearization order.
            vcheck(receipt, list(bucket))
            bucket.append(receipt)
            bucket.sort(key=lambda r: (r.seq, r.receipt_id))
            event = self._append_journal(
                "signoff.recorded", station_id,
                {
                    "order": order,
                    "receipt_id": rid,
                    "seq": station_seq,
                    "group_count": len(receipt.groups),
                    "garment_count": sum(len(members) for _, members in receipt.groups),
                    "actor": actor,
                    "idempotency_key": key,
                },
            )
            response = {
                "receipt": receipt.to_dict(),
                "replayed": False,
                "order": order,
                "journal_seq": event["seq"],
                "idempotency_key": key,
            }
            if key is not None:
                self._idempotency[key] = {"fingerprint": fingerprint, "response": copy.deepcopy(response)}
            return copy.deepcopy(response)

    # ---------- withdrawal (never erases history) ----------

    def withdraw(
        self,
        station_id: str,
        target: str,
        *,
        key: str | None = None,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Mark a receipt (or one of its groups) withdrawn.

        The grouping remains readable and still participates in the stable
        companion audit; only the withdrawal marker and journal entry are added.
        """
        op_payload = {"op": "withdraw", "station_id": station_id, "target": target, "reason": reason}
        fingerprint = canonical_fingerprint(op_payload)
        with self._lock:
            if key is not None and key in self._idempotency:
                cached = self._idempotency[key]
                if cached["fingerprint"] != fingerprint:
                    raise RequestKeyConflict(
                        f"Idempotency-Key {key!r} was already used with a different payload."
                    )
                replay = copy.deepcopy(cached["response"])
                replay["replayed"] = True
                return replay

            bucket = self._receipts.get(station_id, [])
            receipt = next((r for r in bucket if r.receipt_id == target), None)
            group_hit = None
            if receipt is None:
                for candidate in bucket:
                    if any(gid == target for gid, _ in candidate.groups):
                        receipt = candidate
                        group_hit = target
                        break
            if receipt is None:
                raise ReceiptNotFound(f"No receipt or group {target!r} for station {station_id!r}.")

            already = receipt.withdrawn or (group_hit is not None and group_hit in receipt.withdrawn_group_ids)
            if group_hit is None:
                updated = replace(receipt, withdrawn=True)
            else:
                withdrawn_groups = tuple(dict.fromkeys((*receipt.withdrawn_group_ids, group_hit)))
                updated = replace(receipt, withdrawn_group_ids=withdrawn_groups)
            index = bucket.index(receipt)
            bucket[index] = updated
            event = self._append_journal(
                "group.withdrawn", station_id,
                {
                    "receipt_id": updated.receipt_id,
                    "withdrawn_group_id": group_hit,
                    "reason": reason,
                    "actor": actor,
                    "already_withdrawn": already,
                    "idempotency_key": key,
                },
            )
            response = {
                "receipt": updated.to_dict(),
                "withdrawn_group_id": group_hit,
                "already_withdrawn": already,
                "replayed": False,
                "journal_seq": event["seq"],
                "idempotency_key": key,
            }
            if key is not None:
                self._idempotency[key] = {"fingerprint": fingerprint, "response": copy.deepcopy(response)}
            return copy.deepcopy(response)

    # ---------- internals / snapshot ----------

    def _append_journal(self, action: str, resource: str, details: dict[str, Any]) -> dict[str, Any]:
        event = {
            "seq": len(self._journal) + 1,
            "at": utc_now_iso(),
            "action": action,
            "resource": resource,
            "details": copy.deepcopy(details),
        }
        self._journal.append(event)
        return event

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "journal": copy.deepcopy(self._journal),
                "receipts": {
                    station: [r.to_dict() for r in order_receipts(receipts)]
                    for station, receipts in self._receipts.items()
                },
                "originals": copy.deepcopy(self._originals),
                "idempotency_keys": sorted(self._idempotency),
            }
