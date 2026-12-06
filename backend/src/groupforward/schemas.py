"""Request/response schemas for the group-forwarding API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GarmentCard(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=64)
    tags: str = Field(min_length=1, max_length=512)


class GroupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    group_id: str | None = Field(default=None, max_length=64)
    sample_id: str | None = Field(default=None, max_length=64)
    member_ids: list[str] = Field(min_length=1)
    sample_tags: str | None = Field(default=None, max_length=512)


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    draft_id: str = Field(min_length=1, max_length=96)
    batch_id: str | None = Field(default=None, max_length=96)
    station_id: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=160)
    groups: list[GroupInput] = Field(min_length=1)


class ReceiptGroupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    group_id: str = Field(min_length=1, max_length=64)
    member_ids: list[str] = Field(min_length=1)


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    receipt_id: str | None = Field(default=None, max_length=96)
    seq: int | None = Field(default=None, ge=0)
    withdrawn: bool = False
    actor: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=600)
    groups: list[ReceiptGroupInput] = Field(min_length=1)


class StationCaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    station_id: str = Field(min_length=1, max_length=64)
    original_draft: DraftInput
    history: list[ReceiptInput] = Field(default_factory=list)
    min_partners: int = Field(default=2, ge=1, le=10)
    recompile_mode: Literal["partition", "resample"] = "partition"
    include_withdrawn: bool = True


class CaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    case_id: str = Field(min_length=1, max_length=96)
    name: str | None = Field(default=None, max_length=160)
    garments: list[GarmentCard] = Field(min_length=1)
    stations: list[StationCaseInput] = Field(min_length=1)


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    station_id: str = Field(min_length=1, max_length=64)
    garments: list[GarmentCard] = Field(min_length=1)
    original_draft: DraftInput
    history: list[ReceiptInput] = Field(default_factory=list)
    min_partners: int = Field(default=2, ge=1, le=10)
    recompile_mode: Literal["partition", "resample"] = "partition"
    include_withdrawn: bool = True


class SignInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    groups: list[ReceiptGroupInput] | None = None
    receipt_id: str | None = Field(default=None, max_length=96)
    actor: str | None = Field(default=None, max_length=64)


class WithdrawInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target: str = Field(min_length=1, max_length=96, description="receipt_id or group_id")
    reason: str | None = Field(default=None, max_length=600)
    actor: str | None = Field(default=None, max_length=64)
