"""Deterministic demo case for the group-forwarding subsystem.

The same 24 garment cards and the same original manuscript go to two partner
stations, each with its own history of signed groupings.  The histories are
hand-built so every rule has a visible witness:

* stable cores of three/four garments (each member has >=2 always-together mates);
* a stable pair and a singleton/newcomer that cannot assemble two partners;
* a **withdrawn** receipt whose split of a four-garment core still counts, which
  makes the west plan reject a draft group that would pass if withdrawals were
  ignored;
* corrected paper tags (the draft sample carries the old shorter tag string while
  the garment's current tag set was补正 with ``fleece``);
* tag profiles engineered so the exact partition optimizer has a known optimum
  and several medoid ties (deterministic tie-break keeps the smallest id).

No randomness is used: every number in the generated report is reproducible.
"""
from __future__ import annotations

from typing import Any

DEMO_CASE_ID = "lingwan-group-forward-companions"
WEST_STATION = "west_partner"
MARKET_STATION = "market_partner"
DRAFT_ID = "lingwan-original-manuscript-gf-001"

# Current (post-correction) paper tags for the 24 garments of the batch.
CURRENT_TAGS: dict[str, str] = {
    "GF-001": "warm.hood",
    "GF-002": "warm.hood.easy_zip",
    "GF-003": "warm.hood.fleece",          # draft sample tag still reads warm.hood
    "GF-004": "warm.hood.washable",
    "GF-005": "rain_shell.light",
    "GF-006": "rain_shell",
    "GF-007": "rain_shell.light.high_vis",
    "GF-008": "easy_zip.warm",
    "GF-009": "easy_zip.warm.long",
    "GF-010": "washable",
    "GF-011": "washable.light",
    "GF-012": "washable.easy_zip",
    "GF-013": "long.warm",
    "GF-014": "fleece.warm",
    "GF-015": "fleece.hood",
    "GF-016": "fleece.warm.hood",
    "GF-017": "fleece.light",
    "GF-018": "high_vis.rain_shell",
    "GF-019": "high_vis.light",
    "GF-020": "high_vis.washable",
    "GF-021": "long.easy_zip",
    "GF-022": "long.washable",
    "GF-023": "light.easy_zip",
    "GF-024": "light.washable.easy_zip",
}

# The donation point's original manuscript: six groups partitioning the batch.
# Deliberately non-optimal sample choices sit on the two groups that fail the
# companion rule, so recompilation can improve the tag-distance sum.
ORIGINAL_GROUPS: list[dict[str, Any]] = [
    {"group_id": "DG1-warm-core", "sample_id": "GF-003",
     "sample_tags": "warm.hood",
     "member_ids": ["GF-001", "GF-002", "GF-003", "GF-004"]},
    {"group_id": "DG2-rain-core", "sample_id": "GF-006",
     "sample_tags": "rain_shell",
     "member_ids": ["GF-005", "GF-006", "GF-007"]},
    {"group_id": "DG3-wash-core", "sample_id": "GF-010",
     "sample_tags": "washable",
     "member_ids": ["GF-008", "GF-009", "GF-010"]},
    {"group_id": "DG4-two-cores", "sample_id": "GF-011",
     "sample_tags": "washable.light",
     "member_ids": ["GF-011", "GF-012", "GF-013", "GF-018", "GF-019", "GF-020"]},
    {"group_id": "DG5-fleece-core", "sample_id": "GF-016",
     "sample_tags": "fleece.warm.hood",
     "member_ids": ["GF-014", "GF-015", "GF-016", "GF-017"]},
    {"group_id": "DG6-tail", "sample_id": "GF-022",
     "sample_tags": "long.washable",
     "member_ids": ["GF-021", "GF-022", "GF-023", "GF-024"]},
]


def _receipt(receipt_id: str, seq: int, groups: list[tuple[str, list[str]]], *, withdrawn: bool = False,
             actor: str = "station-clerk") -> dict[str, Any]:
    return {
        "receipt_id": receipt_id,
        "seq": seq,
        "withdrawn": withdrawn,
        "actor": actor,
        "groups": [{"group_id": gid, "member_ids": members} for gid, members in groups],
    }


def west_history() -> list[dict[str, Any]]:
    """Three west receipts; the middle one is withdrawn but splits the fleece core."""
    r1 = _receipt("W-R1", 1, [
        ("W-A", ["GF-001", "GF-002", "GF-003", "GF-004"]),
        ("W-B", ["GF-005", "GF-006", "GF-007"]),
        ("W-C", ["GF-008", "GF-009", "GF-010"]),
        ("W-D", ["GF-011", "GF-012", "GF-013"]),
        ("W-E", ["GF-014", "GF-015", "GF-016", "GF-017"]),
        ("W-F", ["GF-018", "GF-019", "GF-020"]),
        ("W-P", ["GF-021", "GF-022"]),
        ("W-S", ["GF-023"]),
    ])
    # Withdrawn receipt: the fleece four-core was signed as two pairs.  Because
    # withdrawn groupings still count as seen, GF-014/15/16/17 lose two stable
    # companions and DG5 fails the in-group rule.
    r2 = _receipt("W-R2-WITHDRAWN", 2, [
        ("W-A2", ["GF-001", "GF-002", "GF-003", "GF-004"]),
        ("W-B2", ["GF-005", "GF-006", "GF-007"]),
        ("W-C2", ["GF-008", "GF-009", "GF-010"]),
        ("W-D2", ["GF-011", "GF-012", "GF-013"]),
        ("W-Ea", ["GF-014", "GF-015"]),
        ("W-Eb", ["GF-016", "GF-017"]),
        ("W-F2", ["GF-018", "GF-019", "GF-020"]),
        ("W-P2", ["GF-021", "GF-022"]),
        ("W-S2", ["GF-023"]),
    ], withdrawn=True, actor="west-supervisor")
    r3 = _receipt("W-R3", 3, [
        ("W-A3", ["GF-001", "GF-002", "GF-003", "GF-004"]),
        ("W-B3", ["GF-005", "GF-006", "GF-007"]),
        ("W-C3", ["GF-008", "GF-009", "GF-010"]),
        ("W-D3", ["GF-011", "GF-012", "GF-013"]),
        ("W-E3", ["GF-014", "GF-015", "GF-016", "GF-017"]),
        ("W-F3", ["GF-018", "GF-019", "GF-020"]),
        ("W-P3", ["GF-021", "GF-022"]),
        ("W-S3", ["GF-023", "GF-024"]),
    ])
    return [r1, r2, r3]


def market_history() -> list[dict[str, Any]]:
    """Three market receipts; the withdrawn middle one splits the tail four."""
    base_groups: list[tuple[str, list[str]]] = [
        ("M-1", ["GF-001", "GF-002", "GF-003", "GF-004"]),
        ("M-2", ["GF-005", "GF-006", "GF-007"]),
        ("M-3", ["GF-008", "GF-009", "GF-010"]),
        ("M-4", ["GF-011", "GF-012", "GF-013"]),
        ("M-5", ["GF-014", "GF-015", "GF-016", "GF-017"]),
        ("M-6", ["GF-018", "GF-019", "GF-020"]),
        ("M-7", ["GF-021", "GF-022", "GF-023", "GF-024"]),
    ]
    r1 = _receipt("M-R1", 1, [(f"{g}a", m) for g, m in base_groups])
    split_tail = [
        ("M-1b", ["GF-001", "GF-002", "GF-003", "GF-004"]),
        ("M-2b", ["GF-005", "GF-006", "GF-007"]),
        ("M-3b", ["GF-008", "GF-009", "GF-010"]),
        ("M-4b", ["GF-011", "GF-012", "GF-013"]),
        ("M-5b", ["GF-014", "GF-015", "GF-016", "GF-017"]),
        ("M-6b", ["GF-018", "GF-019", "GF-020"]),
        ("M-7a", ["GF-021", "GF-022"]),
        ("M-7b", ["GF-023", "GF-024"]),
    ]
    r2 = _receipt("M-R2-WITHDRAWN", 2, split_tail, withdrawn=True, actor="market-supervisor")
    r3 = _receipt("M-R3", 3, [(f"{g}c", m) for g, m in base_groups])
    return [r1, r2, r3]


def garment_cards() -> list[dict[str, Any]]:
    locations = {"GF-001": "west_sort", "GF-002": "market_sort"}
    return [
        {
            "id": gid,
            "tags": tags,
            "kind": "item",
            "size_band": ("adult_m" if int(gid.split("-")[1]) % 2 else "adult_l"),
            "location": locations.get(gid, "west_sort" if int(gid.split("-")[1]) % 3 else "market_sort"),
            "queue_days": (int(gid.split("-")[1]) * 3) % 25 + 1,
            "priority": int(gid.split("-")[1]) % 4,
        }
        for gid, tags in CURRENT_TAGS.items()
    ]


def original_draft() -> dict[str, Any]:
    return {
        "draft_id": DRAFT_ID,
        "batch_id": "lingwan-batch-gf-24",
        "name": "菱湾同一批 24 件衣物原稿分组",
        "groups": [dict(group) for group in ORIGINAL_GROUPS],
    }


def build_demo_case() -> dict[str, Any]:
    draft = original_draft()
    return {
        "case_id": DEMO_CASE_ID,
        "name": "菱湾捐赠点 · 分组样衣与伙伴签收演示",
        "garments": garment_cards(),
        "stations": [
            {
                "station_id": WEST_STATION,
                "original_draft": draft,
                "history": west_history(),
                "min_partners": 2,
                "recompile_mode": "partition",
                "include_withdrawn": True,
            },
            {
                "station_id": MARKET_STATION,
                "original_draft": draft,
                "history": market_history(),
                "min_partners": 2,
                "recompile_mode": "resample",
                "include_withdrawn": True,
            },
        ],
    }
