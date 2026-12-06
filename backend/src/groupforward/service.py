"""Application service: cases tie garments, immutable drafts, history and ledger."""
from __future__ import annotations

import copy
import threading
from typing import Any

from .groups import DraftError, plan_station_forwarding
from .ledger import SignOffLedger, SignoffRejected


class CaseError(ValueError):
    status = 404
    code = "case_not_found"


class GroupForwardService:
    """In-memory case store backed by :class:`SignOffLedger`.

    The core planning rules live in :mod:`src.groupforward.groups` and are pure;
    this service only keeps the workflow state (cases, drafts, receipts,
    journal) and enforces that a station sign-off re-verifies against the plan
    currently committed for that case.
    """

    def __init__(self, ledger: SignOffLedger | None = None) -> None:
        self.ledger = ledger or SignOffLedger()
        self._cases: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    # ---------- case lifecycle ----------

    def create_case(self, case: dict[str, Any]) -> dict[str, Any]:
        case_id = str(case.get("case_id") or case.get("id") or "").strip()
        if not case_id:
            raise DraftError("A case needs a case_id.")
        garments = case.get("garments")
        if not isinstance(garments, list) or not garments:
            raise DraftError("A case needs at least one garment card.")
        stations = case.get("stations")
        if not isinstance(stations, list) or not stations:
            raise DraftError("A case needs at least one receiving station.")
        with self._lock:
            if case_id in self._cases:
                raise DraftError(f"Case {case_id!r} already exists.")
            record = {
                "case_id": case_id,
                "name": case.get("name") or case_id,
                "garments": copy.deepcopy(garments),
                "stations": {},
                "created_at": case.get("created_at"),
            }
            for station in stations:
                station_id = str(station.get("station_id") or station.get("id") or "").strip()
                if not station_id:
                    raise DraftError("Each station needs a station_id.")
                draft = station.get("original_draft") or station.get("draft")
                if draft is None:
                    raise DraftError(f"Station {station_id!r} needs an original_draft.")
                # The manuscript is immutable and may be shared by several
                # stations; station context is carried by the case state only.
                draft = copy.deepcopy(draft)
                self.ledger.store_original(draft)
                history = station.get("history") or station.get("receipts") or []
                self.ledger.seed_history(station_id, history)
                options = {
                    "min_partners": int(station.get("min_partners", 2)),
                    "recompile_mode": str(station.get("recompile_mode", "partition")),
                    "include_withdrawn": bool(station.get("include_withdrawn", True)),
                }
                plan = plan_station_forwarding(
                    station_id=station_id,
                    garments=record["garments"],
                    draft=draft,
                    receipts=self.ledger.history(station_id),
                    **options,
                )
                record["stations"][station_id] = {
                    "options": options,
                    "draft_id": plan["draft_id"],
                    "committed_plan": plan,
                }
            self._cases[case_id] = record
        return self.get_case(case_id)

    def get_case(self, case_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._cases.get(case_id)
            if record is None:
                raise CaseError(f"Case {case_id!r} was not found.")
            return self._case_view(record)

    def _case_view(self, record: dict[str, Any]) -> dict[str, Any]:
        return {
            "case_id": record["case_id"],
            "name": record["name"],
            "garment_count": len(record["garments"]),
            "stations": [
                {
                    "station_id": station_id,
                    "draft_id": state["draft_id"],
                    "options": state["options"],
                    "plan_summary": {
                        "kept_original_group_ids": state["committed_plan"]["kept_original_group_ids"],
                        "failing_original_group_ids": state["committed_plan"]["failing_original_group_ids"],
                        "totals": state["committed_plan"]["totals"],
                    },
                }
                for station_id, state in record["stations"].items()
            ],
        }

    # ---------- planning / read-back ----------

    def plan(self, case_id: str, station_id: str, *, refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            record = self._cases.get(case_id)
            if record is None:
                raise CaseError(f"Case {case_id!r} was not found.")
            state = record["stations"].get(station_id)
            if state is None:
                raise CaseError(f"Case {case_id!r} has no station {station_id!r}.")
            if refresh:
                draft = self.ledger.read_original(state["draft_id"])
                state["committed_plan"] = plan_station_forwarding(
                    station_id=station_id,
                    garments=record["garments"],
                    draft=draft,
                    receipts=self.ledger.history(station_id),
                    **state["options"],
                )
            return copy.deepcopy(state["committed_plan"])

    def original(self, case_id: str, draft_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._cases.get(case_id)
            if record is None:
                raise CaseError(f"Case {case_id!r} was not found.")
            if not any(state["draft_id"] == draft_id for state in record["stations"].values()):
                raise CaseError(f"Draft {draft_id!r} does not belong to case {case_id!r}.")
        return self.ledger.read_original(draft_id)

    def history(self, case_id: str, station_id: str, *, include_withdrawn: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            if case_id not in self._cases:
                raise CaseError(f"Case {case_id!r} was not found.")
            if station_id not in self._cases[case_id]["stations"]:
                raise CaseError(f"Case {case_id!r} has no station {station_id!r}.")
        return self.ledger.history(station_id, include_withdrawn=include_withdrawn)

    def journal(self) -> list[dict[str, Any]]:
        return self.ledger.journal()

    def readback(self, case_id: str) -> dict[str, Any]:
        view = self.get_case(case_id)
        stations = []
        with self._lock:
            record = self._cases[case_id]
            for station_id, state in record["stations"].items():
                stations.append({
                    "station_id": station_id,
                    "options": state["options"],
                    "original_draft": self.ledger.read_original(state["draft_id"]),
                    "history": self.ledger.history(station_id),
                    "plan": copy.deepcopy(state["committed_plan"]),
                })
        return {
            "case": view,
            "stations": stations,
            "journal": self.ledger.journal(),
            "ledger_snapshot": self.ledger.snapshot(),
        }

    # ---------- sign / withdraw ----------

    def sign_forwarded(
        self,
        case_id: str,
        station_id: str,
        *,
        key: str | None,
        groups: list[dict[str, Any]] | None = None,
        receipt_id: str | None = None,
        actor: str | None = None,
        expect_plan_match: bool = True,
    ) -> dict[str, Any]:
        plan = self.plan(case_id, station_id)
        if groups is None:
            groups = [
                {"group_id": g["group_id"], "member_ids": list(g["member_ids"])}
                for g in plan["forwarded_groups"]
            ]
        if expect_plan_match:
            self._assert_matches_plan(groups, plan)

        def revalidate(receipt, history):  # noqa: ANN001 - ledger validator signature
            receipt.membership()
            known = {g["id"] for g in self._cases[case_id]["garments"]}
            for _gid, members in receipt.groups:
                unknown = [m for m in members if m not in known]
                if unknown:
                    raise SignoffRejected(f"Sign-off references unknown garments: {sorted(unknown)}.")

        return self.ledger.sign(
            station_id,
            groups,
            key=key,
            receipt_id=receipt_id,
            actor=actor,
            validator=revalidate,
            payload_extra={"case_id": case_id, "receipt_id": receipt_id},
        )

    @staticmethod
    def _assert_matches_plan(groups: list[dict[str, Any]], plan: dict[str, Any]) -> None:
        def canon(gs):
            return sorted(
                (str(g.get("group_id") or g.get("id")), tuple(sorted(str(m) for m in (g.get("member_ids") or g.get("members") or []))))
                for g in gs
            )
        expected = canon([
            {"group_id": g["group_id"], "member_ids": g["member_ids"]}
            for g in plan["forwarded_groups"]
        ])
        actual = canon(groups)
        if expected != actual:
            raise SignoffRejected(
                "Sign-off groups do not match the current forwarded manifest; "
                "re-fetch the plan and re-submit in order."
            )

    def withdraw(self, case_id: str, station_id: str, target: str, *, key: str | None = None,
                 actor: str | None = None, reason: str | None = None) -> dict[str, Any]:
        with self._lock:
            if case_id not in self._cases:
                raise CaseError(f"Case {case_id!r} was not found.")
            if station_id not in self._cases[case_id]["stations"]:
                raise CaseError(f"Case {case_id!r} has no station {station_id!r}.")
        return self.ledger.withdraw(station_id, target, key=key, actor=actor, reason=reason)


def compute_stateless_plan(request: dict[str, Any]) -> dict[str, Any]:
    """Pure planning entry point for the stateless ``/plans`` endpoint."""
    station_id = str(request["station_id"])
    raw_receipts = request.get("history") or request.get("receipts") or []
    receipts = []
    for receipt in raw_receipts:
        if isinstance(receipt, dict):
            receipt = dict(receipt)
            receipt.setdefault("station_id", station_id)
        receipts.append(receipt)
    return plan_station_forwarding(
        station_id=station_id,
        garments=request["garments"],
        draft=request["original_draft"],
        receipts=receipts,
        min_partners=int(request.get("min_partners", 2)),
        recompile_mode=str(request.get("recompile_mode", "partition")),
        include_withdrawn=bool(request.get("include_withdrawn", True)),
    )
