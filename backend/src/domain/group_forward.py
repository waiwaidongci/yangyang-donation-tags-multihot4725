"""Domain-layer facade for the group-forwarding / sign-off subsystem.

The implementation lives in :mod:`src.groupforward` (engine, ledger, service,
HTTP router).  This module re-exports the pure rules under the
``src.domain`` package layout used by the rest of the project, so callers and
tests can import the forwarding rules the same way they import
:mod:`src.domain.algorithm` or :mod:`src.domain.handoff`::

    from src.domain.group_forward import plan_forwarding, stable_companions
"""
from __future__ import annotations

from src.groupforward.groups import (
    DraftError,
    enumerate_partitions,
    medoid_choice,
    normalize_draft,
    optimal_partition_bruteforce,
    optimal_partition_dp,
    plan_station_forwarding,
    recompile_partition,
    resample_original_groups,
    verdict_original_group,
)
from src.groupforward.history import (
    MIN_COMPANIONS,
    Receipt,
    companion_report,
    normalize_receipt,
    order_receipts,
    stable_classes,
    stable_partners,
)
from src.groupforward.ledger import (
    OriginalNotFound,
    ReceiptNotFound,
    RequestKeyConflict,
    SignOffLedger,
    SignoffRejected,
)
from src.groupforward.service import CaseError, GroupForwardService, compute_stateless_plan
from src.groupforward.tags import TagContractError, parse_tags, tag_distance, tag_text

# Semantic aliases for the story vocabulary.
plan_forwarding = plan_station_forwarding
evaluate_forwarding = plan_station_forwarding
build_forward_plan = plan_station_forwarding
stable_companions = stable_partners
always_together_classes = stable_classes
choose_sample = medoid_choice
minimize_tag_mismatch = recompile_partition

__all__ = [
    "MIN_COMPANIONS",
    "CaseError",
    "DraftError",
    "GroupForwardService",
    "OriginalNotFound",
    "Receipt",
    "ReceiptNotFound",
    "RequestKeyConflict",
    "SignOffLedger",
    "SignoffRejected",
    "TagContractError",
    "always_together_classes",
    "build_forward_plan",
    "choose_sample",
    "companion_report",
    "compute_stateless_plan",
    "enumerate_partitions",
    "evaluate_forwarding",
    "medoid_choice",
    "minimize_tag_mismatch",
    "normalize_draft",
    "normalize_receipt",
    "optimal_partition_bruteforce",
    "optimal_partition_dp",
    "order_receipts",
    "parse_tags",
    "plan_forwarding",
    "plan_station_forwarding",
    "recompile_partition",
    "resample_original_groups",
    "stable_classes",
    "stable_companions",
    "stable_partners",
    "tag_distance",
    "tag_text",
    "verdict_original_group",
]
