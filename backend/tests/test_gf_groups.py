"""Tests for medoid selection, companion verdicts and exact recompilation."""
import random

import pytest

from src.groupforward.groups import (
    DraftError,
    medoid_choice,
    normalize_draft,
    optimal_partition_bruteforce,
    optimal_partition_dp,
    plan_station_forwarding,
    recompile_partition,
    verdict_original_group,
)
from src.groupforward.fixture import build_demo_case, WEST_STATION, MARKET_STATION
from src.groupforward.tags import parse_tags, tags_by_id_map


def tags_map(spec):
    return {gid: parse_tags(raw) for gid, raw in spec.items()}


def test_medoid_picks_minimum_and_reports_all_ties():
    tags = tags_map({
        "s1": "warm.hood",
        "s2": "warm.hood.easy_zip",
        "s3": "warm.hood.washable",
        "s4": "cold",
    })
    choice = medoid_choice(["s1", "s2", "s3", "s4"], tags)
    # s1 is the exact center: distances 0,1,1,3 -> cost 5.
    assert choice["sample_id"] == "s1"
    assert choice["cost"] == 5
    assert choice["optimal_sample_ids"] == ["s1"]
    costs = {row["item_id"]: row["distance"] for row in choice["member_distances"]}
    assert costs == {"s1": 0, "s2": 1, "s3": 1, "s4": 3}


def test_medoid_tie_break_is_smallest_id_and_all_optimal():
    # Symmetric 2x2 cluster: every candidate has the same total cost.
    tags = tags_map({"a": "x", "b": "y"})
    choice = medoid_choice(["a", "b"], tags)
    assert choice["cost"] == 2
    assert choice["optimal_sample_ids"] == ["a", "b"]
    assert choice["sample_id"] == "a"


def test_normalize_draft_contract():
    garments = [{"id": "g1", "tags": "warm"}, {"id": "g2", "tags": "none"}]
    draft = {
        "draft_id": "d1",
        "groups": [{"group_id": "G", "sample_id": "g1", "member_ids": ["g1", "g2"]}],
    }
    normalized = normalize_draft(draft, garments)
    assert normalized["groups"][0]["recorded_sample_tags"] is None
    with pytest.raises(DraftError):
        normalize_draft({"draft_id": "d", "groups": []}, garments)
    with pytest.raises(DraftError):
        normalize_draft({
            "draft_id": "d",
            "groups": [{"group_id": "G", "sample_id": "nope", "member_ids": ["g1"]}],
        }, garments)
    with pytest.raises(DraftError):
        normalize_draft({
            "draft_id": "d",
            "groups": [
                {"group_id": "G1", "member_ids": ["g1"]},
                {"group_id": "G2", "member_ids": ["g1", "g2"]},
            ],
        }, garments)
    with pytest.raises(DraftError):
        normalize_draft({
            "draft_id": "d",
            "groups": [{"group_id": "G", "member_ids": ["g1", "ghost"]}],
        }, garments)


def test_verdict_uses_in_group_stable_partners():
    partners = {"a": frozenset({"b", "c"}), "b": frozenset({"a", "c"}),
                "c": frozenset({"a", "b"}), "d": frozenset()}
    group = {"group_id": "G", "sample_id": "a", "member_ids": ("a", "b", "c", "d")}
    verdict = verdict_original_group(group, partners, min_partners=2)
    assert verdict["ok"] is False
    assert verdict["deficient_item_ids"] == ["d"]
    good = verdict_original_group(
        {"group_id": "G2", "sample_id": "a", "member_ids": ("a", "b", "c")}, partners
    )
    assert good["ok"] is True


@pytest.mark.parametrize("n,seed", [(3, 1), (4, 2), (5, 3), (6, 4), (7, 5), (8, 6), (9, 7)])
def test_dp_partition_matches_bruteforce_oracle(n, seed):
    rng = random.Random(seed)
    vocab = ["warm", "hood", "zip", "light", "wash"]
    ids = [f"g{i:02d}" for i in range(n)]
    tags = {}
    for gid in ids:
        tags[gid] = frozenset(rng.sample(vocab, rng.randrange(1, 4)))
    dp = optimal_partition_dp(ids, tags, min_group_size=3)
    brute = optimal_partition_bruteforce(ids, tags, min_group_size=3)
    assert dp["proven_optimal"] is True
    assert dp["cost"] == brute["cost"]
    dp_blocks = sorted(tuple(sorted(b)) for b in dp["blocks"])
    bf_blocks = sorted(tuple(sorted(b)) for b in brute["blocks"])
    assert dp_blocks == bf_blocks
    # Every emitted block respects the minimum size and covers the pool once.
    flat = sorted(m for block in dp["blocks"] for m in block)
    assert flat == sorted(ids)
    assert all(len(b) >= 3 for b in dp["blocks"])


def test_partition_too_small_is_unplaceable():
    result = recompile_partition(["a", "b"], {"a": frozenset({"x"}), "b": frozenset({"y"})})
    assert result["groups"] == []
    assert result["unplaceable_ids"] == ["a", "b"]
    assert result["total_cost"] is None


def test_greedy_fallback_produces_valid_partition():
    ids = [f"g{i}" for i in range(25)]
    tags = {gid: frozenset({"warm"} if i % 2 else {"light"}) for i, gid in enumerate(ids)}
    result = recompile_partition(ids, tags, exact_limit=8)
    assert result["solver"] == "greedy_nearest"
    assert result["proven_optimal"] is False
    assert all(len(g["member_ids"]) >= 3 for g in result["groups"])
    assert sorted(m for g in result["groups"] for m in g["member_ids"]) == sorted(ids)


def test_demo_west_plan_matches_oracle_and_story_witnesses():
    case = build_demo_case()
    station = next(s for s in case["stations"] if s["station_id"] == WEST_STATION)
    plan = plan_station_forwarding(
        station_id=WEST_STATION, garments=case["garments"],
        draft=station["original_draft"], receipts=station["history"],
    )
    verdicts = {v["group_id"]: v for v in plan["original_verdicts"]}
    assert verdicts["DG1-warm-core"]["ok"] is True
    assert verdicts["DG5-fleece-core"]["ok"] is False
    assert set(verdicts["DG5-fleece-core"]["deficient_item_ids"]) == {
        "GF-014", "GF-015", "GF-016", "GF-017"}
    assert verdicts["DG6-tail"]["ok"] is False
    rc = plan["recompilation"]
    tags = tags_by_id_map(case["garments"])
    brute = optimal_partition_bruteforce(rc["pool_ids"], tags, min_group_size=3)
    assert rc["total_cost"] == brute["cost"] == 11
    assert plan["totals"]["optimization_savings"] == 3
    # Kept original groups are echoed verbatim as decisions; the plan renders
    # tags in the canonical sorted form while the stored original keeps bytes.
    dg1 = next(g for g in plan["forwarded_groups"] if g["group_id"] == "DG1-warm-core")
    assert dg1["source"] == "original"
    assert dg1["representative_tags"] == "hood.warm"
    assert dg1["sample_id"] == "GF-003"
    # The recompiled manifest carries the minimized objective.
    assert sum(g["cost"] for g in rc["groups"]) == rc["total_cost"]


def test_demo_withdrawn_receipt_is_consequential():
    case = build_demo_case()
    station = next(s for s in case["stations"] if s["station_id"] == WEST_STATION)
    kwargs = dict(station_id=WEST_STATION, garments=case["garments"],
                  draft=station["original_draft"], receipts=station["history"])
    included = plan_station_forwarding(**kwargs, include_withdrawn=True)
    excluded = plan_station_forwarding(**kwargs, include_withdrawn=False)
    inc = {v["group_id"]: v["ok"] for v in included["original_verdicts"]}
    exc = {v["group_id"]: v["ok"] for v in excluded["original_verdicts"]}
    assert inc["DG5-fleece-core"] is False
    assert exc["DG5-fleece-core"] is True


def test_demo_market_resample_repicks_medoid():
    case = build_demo_case()
    station = next(s for s in case["stations"] if s["station_id"] == MARKET_STATION)
    plan = plan_station_forwarding(
        station_id=MARKET_STATION, garments=case["garments"],
        draft=station["original_draft"], receipts=station["history"],
        recompile_mode="resample",
    )
    assert plan["kept_original_group_ids"] == [
        "DG1-warm-core", "DG2-rain-core", "DG3-wash-core", "DG4-two-cores", "DG5-fleece-core"]
    recompiled = plan["recompilation"]["groups"]
    assert len(recompiled) == 1
    group = recompiled[0]
    assert group["group_id"] == "DG6-tail"
    assert group["original_sample_id"] == "GF-022"
    assert group["sample_id"] == "GF-021"
    assert group["optimal_sample_ids"] == ["GF-021", "GF-023", "GF-024"]
    assert group["cost"] == 7
    assert plan["totals"]["optimization_savings"] == 2


def test_invalid_recompile_mode_rejected():
    case = build_demo_case()
    station = case["stations"][0]
    with pytest.raises(DraftError):
        plan_station_forwarding(
            station_id=WEST_STATION, garments=case["garments"],
            draft=station["original_draft"], receipts=station["history"],
            recompile_mode="bogus",
        )
