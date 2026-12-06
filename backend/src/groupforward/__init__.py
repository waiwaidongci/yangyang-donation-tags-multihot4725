"""Group forwarding and station sign-off subsystem.

Story in one paragraph: the donation point groups a batch of garments and picks
one sample per group whose paper tag represents the whole group.  A receiving
station audits every garment against all historical signed groupings: each
garment needs at least two companions that were always in its group (withdrawn
groupings still count as seen).  The original manuscript is forwarded verbatim
when its groups satisfy the rule; otherwise the affected groups are recompiled
for that station using the current corrected tags, minimizing the total number
of tag disagreements between each garment and its group sample.  Concurrent
sign-offs are linearized and re-verified in order, retries with the same
idempotency key never duplicate a receipt, withdrawals keep the grouping in
history, and the original manuscript stays readable.

Public entry points::

    from src.groupforward import (
        plan_station_forwarding, compute_stateless_plan,
        GroupForwardService, SignOffLedger,
        stable_partners, stable_classes, medoid_choice,
        recompile_partition, optimal_partition_dp,
    )
"""
from .groups import (
    DraftError,
    enumerate_partitions,
    greedy_partition,
    medoid_choice,
    normalize_draft,
    optimal_partition_bruteforce,
    optimal_partition_dp,
    plan_station_forwarding,
    recompile_partition,
    resample_original_groups,
    verdict_original_group,
)
from .history import (
    MIN_COMPANIONS,
    Receipt,
    companion_report,
    normalize_receipt,
    order_receipts,
    stable_classes,
    stable_partners,
)
from .ledger import (
    OriginalNotFound,
    ReceiptNotFound,
    RequestKeyConflict,
    SignOffLedger,
    SignoffRejected,
)
from .service import CaseError, GroupForwardService, compute_stateless_plan
from .tags import TagContractError, parse_tags, tag_distance, tag_text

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
    "companion_report",
    "compute_stateless_plan",
    "enumerate_partitions",
    "greedy_partition",
    "medoid_choice",
    "normalize_draft",
    "normalize_receipt",
    "optimal_partition_bruteforce",
    "optimal_partition_dp",
    "order_receipts",
    "parse_tags",
    "plan_station_forwarding",
    "recompile_partition",
    "resample_original_groups",
    "stable_classes",
    "stable_partners",
    "tag_distance",
    "tag_text",
    "verdict_original_group",
]

__version__ = "1.0.0"
