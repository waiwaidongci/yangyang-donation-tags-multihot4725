"""HTTP surface for group forwarding, sign-off ledger and original read-back."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header

from src.errors import Problem
from src.enums import Role
from src.security import current_user, require

from .ledger import LedgerError
from .schemas import CaseInput, PlanRequest, SignInput, WithdrawInput
from .service import CaseError, GroupForwardService, compute_stateless_plan
from .tags import TagContractError
from .groups import DraftError
from .history import HistoryError

router = APIRouter(prefix="/group-forward", tags=["Group forwarding & sign-off"])

# The default service is process-local and thread-safe; tests and deployments
# may call ``get_service`` overrides or construct their own.
_service = GroupForwardService()


def get_service() -> GroupForwardService:
    return _service


def _raise_domain(exc: Exception) -> None:
    if isinstance(exc, (LedgerError, CaseError)):
        raise Problem(exc.status, exc.code, str(exc)) from exc
    if isinstance(exc, (DraftError, TagContractError, HistoryError, ValueError)):
        raise Problem(400, "invalid_group_forward_input", str(exc)) from exc
    raise exc


@router.post("/plans")
def stateless_plan(
    request: PlanRequest,
    _user=Depends(current_user),
) -> dict[str, Any]:
    """Compute the original-first forwarding plan without storing anything."""
    try:
        return compute_stateless_plan(request.model_dump())
    except Exception as exc:  # translate the pure domain contract into HTTP errors
        _raise_domain(exc)
        raise  # pragma: no cover - _raise_domain always raises


@router.post("/cases", status_code=201)
def create_case(
    payload: CaseInput,
    user=Depends(require(Role.ANALYST)),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    """Create a forwarding case: store originals, seed history, compute plans."""
    try:
        case = service.create_case(payload.model_dump())
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover
    case["created_by"] = user["id"]
    return case


@router.get("/cases/{case_id}")
def get_case(
    case_id: str,
    _user=Depends(current_user),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    try:
        return service.get_case(case_id)
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover


@router.get("/cases/{case_id}/readback")
def readback(
    case_id: str,
    _user=Depends(current_user),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    """Full per-station evidence: originals, history (withdrawn included), plans, journal."""
    try:
        return service.readback(case_id)
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover


@router.get("/cases/{case_id}/originals/{draft_id}")
def read_original(
    case_id: str,
    draft_id: str,
    _user=Depends(current_user),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    """Read the immutable original manuscript ("原稿仍可回读")."""
    try:
        return {"case_id": case_id, "draft_id": draft_id, "original_draft": service.original(case_id, draft_id)}
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover


@router.get("/cases/{case_id}/stations/{station_id}/history")
def station_history(
    case_id: str,
    station_id: str,
    include_withdrawn: bool = True,
    _user=Depends(current_user),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    try:
        receipts = service.history(case_id, station_id, include_withdrawn=include_withdrawn)
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover
    return {"case_id": case_id, "station_id": station_id, "receipts": receipts}


@router.post("/cases/{case_id}/stations/{station_id}/sign")
def sign_station(
    case_id: str,
    station_id: str,
    payload: SignInput,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.ANALYST)),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    """Sign the current forwarded manifest; concurrent calls linearize and re-verify."""
    try:
        result = service.sign_forwarded(
            case_id,
            station_id,
            key=idempotency_key,
            groups=[g.model_dump() for g in payload.groups] if payload.groups is not None else None,
            receipt_id=payload.receipt_id,
            actor=payload.actor or str(user["id"]),
        )
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover
    return result


@router.post("/cases/{case_id}/stations/{station_id}/withdraw")
def withdraw_group(
    case_id: str,
    station_id: str,
    payload: WithdrawInput,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.ANALYST)),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    """Withdraw a receipt/group; it stays in history and still counts as seen."""
    try:
        result = service.withdraw(
            case_id,
            station_id,
            payload.target,
            key=idempotency_key,
            actor=payload.actor or str(user["id"]),
            reason=payload.reason,
        )
    except Exception as exc:
        _raise_domain(exc)
        raise  # pragma: no cover
    return result


@router.get("/journal")
def journal(
    _user=Depends(current_user),
    service: GroupForwardService = Depends(get_service),
) -> dict[str, Any]:
    return {"journal": service.journal()}
