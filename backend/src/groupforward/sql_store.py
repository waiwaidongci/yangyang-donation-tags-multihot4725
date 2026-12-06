"""Optional PostgreSQL persistence for the group-forward ledger.

The tested execution path is the thread-safe in-memory :class:`SignOffLedger`
(no database required).  This module provides thin repository helpers so a
deployment can mirror cases, originals, receipts, journal events and
idempotency records into the ``gf_*`` tables created by
``migrations/002_group_forward.sql``.  Functions accept an open psycopg
connection from :mod:`src.database`.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .ledger import canonical_fingerprint


def checksum(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def upsert_case(conn, case_id: str, name: str) -> None:
    conn.execute(
        "INSERT INTO gf_cases(case_id, name) VALUES (%s, %s) "
        "ON CONFLICT (case_id) DO UPDATE SET name=EXCLUDED.name",
        (case_id, name),
    )


def insert_original(conn, case_id: str, station_id: str, draft: dict[str, Any]) -> None:
    draft_id = str(draft.get("draft_id") or draft.get("id"))
    conn.execute(
        "INSERT INTO gf_originals(draft_id, case_id, station_id, checksum, payload) "
        "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (draft_id) DO NOTHING",
        (draft_id, case_id, station_id, checksum(draft), json.dumps(draft, ensure_ascii=False)),
    )


def insert_receipt(conn, case_id: str | None, receipt: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO gf_receipts(case_id, station_id, receipt_id, seq, withdrawn, "
        "withdrawn_group_ids, actor, payload) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (station_id, receipt_id) DO UPDATE SET withdrawn=EXCLUDED.withdrawn, "
        "withdrawn_group_ids=EXCLUDED.withdrawn_group_ids, payload=EXCLUDED.payload",
        (
            case_id, receipt["station_id"], receipt["receipt_id"], receipt["seq"],
            bool(receipt.get("withdrawn", False)),
            json.dumps(receipt.get("withdrawn_group_ids", [])),
            receipt.get("actor"), json.dumps(receipt, ensure_ascii=False),
        ),
    )


def insert_journal(conn, event: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO gf_journal(seq, action, resource, details) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (seq) DO NOTHING",
        (event["seq"], event["action"], event["resource"], json.dumps(event["details"], ensure_ascii=False)),
    )


def save_idempotency(conn, key: str, payload: Any, response: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO gf_idempotency(idempotency_key, fingerprint, response) "
        "VALUES (%s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING",
        (key, canonical_fingerprint(payload), json.dumps(response, ensure_ascii=False)),
    )


def load_history(conn, station_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT payload FROM gf_receipts WHERE station_id=%s ORDER BY seq, receipt_id",
        (station_id,),
    ).fetchall()
    return [row["payload"] if isinstance(row, dict) else row[0] for row in rows]
