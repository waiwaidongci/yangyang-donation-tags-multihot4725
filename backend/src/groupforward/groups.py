"""Forwarding decisions and tag-distance optimization for one partner station.

The workflow encoded here is the rule set from the handover story:

1. The donation point's *original manuscript* (原稿) is a partition of the batch
   into groups, each represented by one sample garment whose paper tag stands
   for the whole group.
2. The receiving station audits every garment against all past signed groupings
   (withdrawn receipts included).  A garment may only ride an original group
   when at least two *stable companions* -- garments grouped with it in every
   historical receipt -- are inside that same forwarded group.
3. Original groups that pass are forwarded verbatim ("照发原稿").  Failing
   groups are recompiled for the station ("为收件站另编").
4. Recompilation reads the *current corrected* paper tags and minimizes the sum
   over garments of tag disagreements with their group's chosen sample.  The
   sample is the group medoid; for a regrouped compilation every new group has
   at least ``min_partners + 1`` members so each garment has two group mates.

The fixed-group sample choice is solved by exhaustive enumeration (a medoid is
exact).  The regrouping fallback is an exact subset dynamic program for small
pools and a deterministic nearest-neighbour heuristic for larger ones; tests
cross-check the DP against a brute-force partition oracle.
"""
from __future__ import annotations

from itertools import combinations
from typing import Any, Callable, Sequence

from .history import MIN_COMPANIONS, stable_classes, stable_partners
from .tags import build_vocabulary, differing_tags, parse_tags, tag_text

EXACT_PARTITION_LIMIT = 18


class DraftError(ValueError):
    """Raised when an original manuscript is malformed."""


def _distance_matrix(ids: Sequence[str], tags: dict[str, frozenset[str]]) -> list[list[int]]:
    return [
        [len(tags[a] ^ tags[b]) for b in ids]
        for a in ids
    ]


def medoid_choice(
    member_ids: Sequence[str],
    tags: dict[str, frozenset[str]],
    distance: Callable[[str, str], int] | None = None,
) -> dict[str, Any]:
    """Choose the sample of one fixed group minimizing total tag disagreement.

    Returns the optimal cost, the lexicographically smallest optimal sample
    (the deterministic choice) and *all* samples attaining the minimum.
    """
    members = tuple(member_ids)
    if not members:
        raise DraftError("A group must contain at least one garment.")

    def dist(a: str, b: str) -> int:
        if distance is not None:
            return distance(a, b)
        return len(tags[a] ^ tags[b])

    candidates: list[tuple[int, str]] = []
    per_member: dict[str, list[dict[str, Any]]] = {}
    for sample_id in members:
        total = 0
        rows = []
        for garment_id in members:
            delta = dist(garment_id, sample_id)
            total += delta
            if garment_id == sample_id:
                diffs = {"sample_only": [], "garment_only": [], "differing": []}
            else:
                diffs = differing_tags(tags[sample_id], tags[garment_id])
            rows.append({"item_id": garment_id, "distance": delta, "differing_tags": diffs["differing"]})
        candidates.append((total, sample_id))
        per_member[sample_id] = rows
    best_cost = min(cost for cost, _ in candidates)
    optimal_samples = sorted(sample for cost, sample in candidates if cost == best_cost)
    chosen = optimal_samples[0]
    return {
        "sample_id": chosen,
        "cost": best_cost,
        "optimal_sample_ids": optimal_samples,
        "member_distances": per_member[chosen],
    }


def normalize_draft(draft: dict[str, Any], garments: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Validate the original manuscript and return a normalized copy."""
    if not isinstance(draft, dict):
        raise DraftError("Original manuscript must be an object.")
    draft_id = str(draft.get("draft_id") or draft.get("id") or "").strip()
    if not draft_id:
        raise DraftError("Original manuscript needs a draft_id.")
    raw_groups = draft.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise DraftError(f"Draft {draft_id} must contain at least one group.")
    known_ids = {str(g["id"]) for g in garments}
    normalized_groups: list[dict[str, Any]] = []
    seen_members: set[str] = set()
    seen_group_ids: set[str] = set()
    for index, group in enumerate(raw_groups):
        if not isinstance(group, dict):
            raise DraftError(f"Draft {draft_id} group #{index} must be an object.")
        gid = str(group.get("group_id") or group.get("id") or f"draft-{draft_id}-g{index}").strip()
        if gid in seen_group_ids:
            raise DraftError(f"Draft {draft_id} repeats group id {gid!r}.")
        seen_group_ids.add(gid)
        member_ids = [str(m) for m in (group.get("member_ids") or group.get("members") or [])]
        if not member_ids:
            raise DraftError(f"Draft {draft_id} group {gid!r} has no members.")
        if len(set(member_ids)) != len(member_ids):
            raise DraftError(f"Draft {draft_id} group {gid!r} repeats a garment.")
        sample_id = str(group.get("sample_id") or member_ids[0]).strip()
        if sample_id not in member_ids:
            raise DraftError(f"Draft {draft_id} group {gid!r} sample {sample_id!r} is not a member.")
        unknown = [m for m in member_ids if m not in known_ids]
        if unknown:
            raise DraftError(f"Draft {draft_id} group {gid!r} references unknown garments: {sorted(unknown)}.")
        overlap = seen_members.intersection(member_ids)
        if overlap:
            raise DraftError(f"Draft {draft_id} places garments {sorted(overlap)} in multiple groups.")
        seen_members.update(member_ids)
        recorded_tags = group.get("sample_tags")
        normalized_groups.append({
            "group_id": gid,
            "sample_id": sample_id,
            "member_ids": tuple(member_ids),
            "recorded_sample_tags": (
                tag_text(parse_tags(recorded_tags)) if recorded_tags is not None else None
            ),
        })
    return {
        "draft_id": draft_id,
        "batch_id": str(draft.get("batch_id") or ""),
        "station_id": str(draft.get("station_id") or ""),
        "groups": tuple(normalized_groups),
        "member_ids": tuple(sorted(seen_members)),
    }


def verdict_original_group(
    group: dict[str, Any],
    partners: dict[str, frozenset[str]],
    *,
    min_partners: int = MIN_COMPANIONS,
) -> dict[str, Any]:
    """Check the in-group stable-companion rule for one original group."""
    members = set(group["member_ids"])
    in_group: dict[str, list[str]] = {}
    deficient: list[str] = []
    for garment_id in group["member_ids"]:
        companions = sorted(partners.get(garment_id, frozenset()) & members)
        in_group[garment_id] = companions
        if len(companions) < min_partners:
            deficient.append(garment_id)
    return {
        "group_id": group["group_id"],
        "sample_id": group["sample_id"],
        "member_ids": list(group["member_ids"]),
        "ok": not deficient,
        "in_group_stable_partners": in_group,
        "deficient_item_ids": deficient,
    }


def _block_cost(block: Sequence[int], ids: Sequence[str], dist: Sequence[Sequence[int]]) -> int:
    best = min(
        sum(dist[sample_index][member_index] for member_index in block)
        for sample_index in block
    )
    return best


def optimal_partition_dp(
    ids: Sequence[str],
    tags: dict[str, frozenset[str]],
    *,
    min_group_size: int = MIN_COMPANIONS + 1,
) -> dict[str, Any]:
    """Exact minimum-cost partition into blocks of size >= ``min_group_size``.

    Returns the blocks (as id tuples) and the proven optimal total medoid cost.
    Uses subset DP with the lowest set bit as the pivot to avoid permutations.
    """
    ids = tuple(ids)
    n = len(ids)
    if n == 0:
        return {"blocks": [], "cost": 0, "solver": "exact_subset_dp", "proven_optimal": True}
    if n < min_group_size:
        return {"blocks": None, "cost": None, "solver": "exact_subset_dp", "proven_optimal": True}
    dist = _distance_matrix(ids, tags)
    size = 1 << n
    block_cost = [0] * size
    for mask in range(1, size):
        bits = [i for i in range(n) if mask >> i & 1]
        if len(bits) >= min_group_size:
            block_cost[mask] = _block_cost(bits, ids, dist)
        else:
            block_cost[mask] = None  # type: ignore[assignment]

    inf = 10**18
    dp_cost = [inf] * size
    dp_key: list[tuple[tuple[tuple[str, ...], ...], ...] | None] = [None] * size
    dp_choice = [0] * size
    dp_cost[0] = 0
    dp_key[0] = ()
    for mask in range(1, size):
        pivot_bit = mask & -mask
        pivot = pivot_bit.bit_length() - 1
        rest = mask ^ pivot_bit
        sub = rest
        while True:
            block_mask = sub | pivot_bit
            if block_cost[block_mask] is not None and dp_cost[mask ^ block_mask] != inf:
                cost = block_cost[block_mask] + dp_cost[mask ^ block_mask]
                block_ids = tuple(ids[i] for i in range(n) if block_mask >> i & 1)
                rest_key = dp_key[mask ^ block_mask] or ()
                key = tuple(sorted((tuple(sorted(block_ids)),) + tuple(rest_key)))
                if cost < dp_cost[mask] or (cost == dp_cost[mask] and (dp_key[mask] is None or key < dp_key[mask])):
                    dp_cost[mask] = cost
                    dp_key[mask] = key
                    dp_choice[mask] = block_mask
            if sub == 0:
                break
            sub = (sub - 1) & rest
    full = size - 1
    if dp_cost[full] == inf:
        return {"blocks": None, "cost": None, "solver": "exact_subset_dp", "proven_optimal": True}
    blocks: list[tuple[str, ...]] = []
    mask = full
    while mask:
        block_mask = dp_choice[mask]
        blocks.append(tuple(ids[i] for i in range(n) if block_mask >> i & 1))
        mask ^= block_mask
    blocks.sort()
    return {"blocks": blocks, "cost": dp_cost[full], "solver": "exact_subset_dp", "proven_optimal": True}


def enumerate_partitions(ids: Sequence[str], min_group_size: int = MIN_COMPANIONS + 1):
    """Yield every partition of ``ids`` into blocks of size >= min_group_size."""
    ids = tuple(ids)

    def recurse(remaining: tuple[str, ...], current: list[tuple[str, ...]]):
        if not remaining:
            yield tuple(sorted(current))
            return
        seed = remaining[0]
        others = remaining[1:]
        for block_size in range(min_group_size, len(remaining) + 1):
            for chosen in combinations(others, block_size - 1):
                block = (seed,) + chosen
                chosen_set = set(block)
                yield from recurse(tuple(x for x in others if x not in chosen_set), current + [block])

    yield from recurse(ids, [])


def optimal_partition_bruteforce(
    ids: Sequence[str],
    tags: dict[str, frozenset[str]],
    *,
    min_group_size: int = MIN_COMPANIONS + 1,
) -> dict[str, Any]:
    """Oracle: evaluate every legal partition and keep the cheapest (tie -> canonical)."""
    ids = tuple(ids)
    if len(ids) < min_group_size:
        return {"blocks": None, "cost": None}
    best: tuple[int, tuple[tuple[tuple[str, ...], ...], ...]] | None = None
    for partition in enumerate_partitions(ids, min_group_size):
        cost = 0
        canonical = tuple(sorted(tuple(sorted(block)) for block in partition))
        for block in partition:
            choice = medoid_choice(block, tags)
            cost += choice["cost"]
        candidate = (cost, canonical)
        if best is None or candidate < best:
            best = candidate
    assert best is not None
    return {"blocks": list(best[1]), "cost": best[0]}


def greedy_partition(
    ids: Sequence[str],
    tags: dict[str, frozenset[str]],
    *,
    min_group_size: int = MIN_COMPANIONS + 1,
) -> dict[str, Any]:
    """Deterministic nearest-neighbour grouping used only above the DP limit."""
    ids = tuple(ids)
    n = len(ids)
    if n < min_group_size:
        return {"blocks": None, "cost": None, "solver": "greedy_nearest", "proven_optimal": False}
    dist = _distance_matrix(ids, tags)
    unassigned = set(range(n))
    blocks: list[list[int]] = []
    while len(unassigned) >= min_group_size:
        seed = min(unassigned)
        nearest = sorted(
            (i for i in unassigned if i != seed),
            key=lambda i: (dist[seed][i], ids[i]),
        )
        block = [seed] + nearest[: min_group_size - 1]
        unassigned.difference_update(block)
        blocks.append(sorted(block, key=lambda i: ids[i]))
    leftovers = sorted(unassigned, key=lambda i: ids[i])
    for index in leftovers:
        # Attach to the block whose medoid cost grows least; tie -> smallest id.
        best_block = min(
            range(len(blocks)),
            key=lambda b: (
                medoid_choice([ids[i] for i in blocks[b] + [index]], tags)["cost"]
                - medoid_choice([ids[i] for i in blocks[b]], tags)["cost"],
                ids[blocks[b][0]],
            ),
        )
        blocks[best_block].append(index)
        blocks[best_block].sort(key=lambda i: ids[i])
    result_blocks = [tuple(ids[i] for i in block) for block in sorted(blocks, key=lambda b: ids[b[0]])]
    cost = sum(medoid_choice(block, tags)["cost"] for block in result_blocks)
    return {"blocks": result_blocks, "cost": cost, "solver": "greedy_nearest", "proven_optimal": False}


def recompile_partition(
    pool_ids: Sequence[str],
    tags: dict[str, frozenset[str]],
    *,
    min_partners: int = MIN_COMPANIONS,
    exact_limit: int = EXACT_PARTITION_LIMIT,
) -> dict[str, Any]:
    """Partition the recompilation pool into partner-sized groups with min cost."""
    min_group_size = min_partners + 1
    pool = tuple(pool_ids)
    if len(pool) < min_group_size:
        return {
            "pool_ids": list(pool),
            "min_group_size": min_group_size,
            "groups": [],
            "total_cost": None,
            "unplaceable_ids": list(pool),
            "solver": None,
            "proven_optimal": False,
        }
    if len(pool) <= exact_limit:
        solved = optimal_partition_dp(pool, tags, min_group_size=min_group_size)
    else:
        solved = greedy_partition(pool, tags, min_group_size=min_group_size)
    groups = []
    total = 0
    for index, block in enumerate(solved["blocks"] or [], start=1):
        choice = medoid_choice(block, tags)
        total += choice["cost"]
        groups.append({
            "compiled_group_id": f"RC-{index:02d}",
            "member_ids": list(block),
            "sample_id": choice["sample_id"],
            "optimal_sample_ids": choice["optimal_sample_ids"],
            "representative_tags": tag_text(tags[choice["sample_id"]]),
            "cost": choice["cost"],
            "member_distances": choice["member_distances"],
        })
    return {
        "pool_ids": list(pool),
        "min_group_size": min_group_size,
        "groups": groups,
        "total_cost": total if solved["cost"] is not None else None,
        "unplaceable_ids": [],
        "solver": solved["solver"],
        "proven_optimal": solved["proven_optimal"],
    }


def resample_original_groups(
    groups: Sequence[dict[str, Any]],
    tags: dict[str, frozenset[str]],
) -> list[dict[str, Any]]:
    """Group-preserving fallback: keep every boundary, re-pick the medoid sample."""
    result = []
    for group in groups:
        choice = medoid_choice(group["member_ids"], tags)
        result.append({
            "group_id": group["group_id"],
            "member_ids": list(group["member_ids"]),
            "original_sample_id": group["sample_id"],
            "sample_id": choice["sample_id"],
            "optimal_sample_ids": choice["optimal_sample_ids"],
            "representative_tags": tag_text(tags[choice["sample_id"]]),
            "cost": choice["cost"],
            "member_distances": choice["member_distances"],
        })
    return result


def plan_station_forwarding(
    *,
    station_id: str,
    garments: Sequence[dict[str, Any]],
    draft: dict[str, Any],
    receipts: Sequence[dict[str, Any] | Any],
    min_partners: int = MIN_COMPANIONS,
    recompile_mode: str = "partition",
    include_withdrawn: bool = True,
    exact_limit: int = EXACT_PARTITION_LIMIT,
) -> dict[str, Any]:
    """Build the per-station forwarding plan: original-first, then recompilation."""
    if recompile_mode not in ("partition", "resample"):
        raise DraftError("recompile_mode must be 'partition' or 'resample'.")
    tags = {row["id"]: parse_tags(row.get("tags", "none")) for row in garments}
    if len(tags) != len(list(garments)):
        raise DraftError("Garment ids must be unique within the batch.")
    vocabulary = build_vocabulary(tags.values())
    partners = stable_partners(
        receipts, include_withdrawn=include_withdrawn, min_partners=min_partners
    )
    classes = stable_classes(receipts, include_withdrawn=include_withdrawn)
    normalized = normalize_draft(draft, garments)

    verdicts = [
        verdict_original_group(group, partners, min_partners=min_partners)
        for group in normalized["groups"]
    ]
    verdict_by_id = {v["group_id"]: v for v in verdicts}

    forwarded: list[dict[str, Any]] = []
    kept_groups: list[dict[str, Any]] = []
    failing_groups: list[dict[str, Any]] = []
    draft_current_cost = 0
    draft_recorded_cost = 0
    for group in normalized["groups"]:
        choice_against_current_sample = medoid_choice(group["member_ids"], tags)
        # Cost of the draft's own sample when read with the corrected tags.
        draft_sample_current = sum(len(tags[x] ^ tags[group["sample_id"]]) for x in group["member_ids"])
        draft_current_cost += draft_sample_current
        if group["recorded_sample_tags"] is not None:
            recorded = parse_tags(group["recorded_sample_tags"])
            recorded_cost = sum(len(tags[x] ^ recorded) for x in group["member_ids"])
        else:
            recorded_cost = draft_sample_current
        draft_recorded_cost += recorded_cost
        verdict = verdict_by_id[group["group_id"]]
        if verdict["ok"]:
            kept_groups.append(group)
            representative = group["recorded_sample_tags"] or tag_text(tags[group["sample_id"]])
            forwarded.append({
                "source": "original",
                "group_id": group["group_id"],
                "draft_id": normalized["draft_id"],
                "sample_id": group["sample_id"],
                "representative_tags": representative,
                "uses_corrected_sample_tags": group["recorded_sample_tags"] is None,
                "member_ids": list(group["member_ids"]),
                "distance_cost_current_tags": draft_sample_current,
                "companion_check": "passed",
            })
        else:
            failing_groups.append(group)

    pool_ids: list[str] = []
    for group in failing_groups:
        pool_ids.extend(group["member_ids"])

    recompilation: dict[str, Any] | None = None
    recompiled_forwarded: list[dict[str, Any]] = []
    if failing_groups:
        if recompile_mode == "resample":
            resampled = resample_original_groups(failing_groups, tags)
            recompilation = {
                "mode": "resample_preserve_boundaries",
                "pool_ids": pool_ids,
                "groups": resampled,
                "total_cost": sum(item["cost"] for item in resampled),
                "unplaceable_ids": [],
                "solver": "exact_medoid_enumeration",
                "proven_optimal": True,
            }
            for item in resampled:
                recompiled_forwarded.append({
                    "source": "recompiled_resample",
                    "group_id": item["group_id"],
                    "draft_id": normalized["draft_id"],
                    "original_sample_id": item["original_sample_id"],
                    "sample_id": item["sample_id"],
                    "optimal_sample_ids": item["optimal_sample_ids"],
                    "representative_tags": item["representative_tags"],
                    "member_ids": item["member_ids"],
                    "distance_cost_current_tags": item["cost"],
                    "companion_check": "recompiled_medoid",
                })
        else:
            recompilation = recompile_partition(
                pool_ids, tags, min_partners=min_partners, exact_limit=exact_limit
            )
            recompilation["mode"] = "partition_min_group_size"
            recompilation["source_draft_group_ids"] = [g["group_id"] for g in failing_groups]
            for group in recompilation["groups"]:
                recompiled_forwarded.append({
                    "source": "recompiled_partition",
                    "group_id": group["compiled_group_id"],
                    "draft_id": normalized["draft_id"],
                    "sample_id": group["sample_id"],
                    "optimal_sample_ids": group["optimal_sample_ids"],
                    "representative_tags": group["representative_tags"],
                    "member_ids": group["member_ids"],
                    "distance_cost_current_tags": group["cost"],
                    "member_distances": group["member_distances"],
                    "companion_check": f"new_group_size>={recompilation['min_group_size']}",
                })
        forwarded.extend(recompiled_forwarded)

    recompiled_cost = recompilation["total_cost"] if recompilation else 0
    kept_current_cost = sum(
        g["distance_cost_current_tags"] for g in forwarded if g["source"] == "original"
    )
    total_current_mismatch = kept_current_cost + (recompiled_cost or 0)
    baseline_failing_cost = sum(
        sum(len(tags[x] ^ tags[g["sample_id"]]) for x in g["member_ids"]) for g in failing_groups
    )
    unplaceable = recompilation["unplaceable_ids"] if recompilation else []
    complete = not unplaceable

    return {
        "station_id": station_id,
        "draft_id": normalized["draft_id"],
        "batch_id": normalized["batch_id"],
        "rules": {
            "min_partners": min_partners,
            "min_new_group_size": min_partners + 1,
            "include_withdrawn_receipts": include_withdrawn,
            "recompile_mode": recompile_mode,
            "cost_metric": "sum_of_symmetric_difference_tag_counts_to_group_sample",
            "tag_vocabulary_order": list(vocabulary),
        },
        "history_summary": {
            "stable_classes": classes,
            "companion_counts": {
                garment_id: len(companions) for garment_id, companions in sorted(partners.items())
            },
        },
        "original_verdicts": verdicts,
        "kept_original_group_ids": [g["group_id"] for g in kept_groups],
        "failing_original_group_ids": [g["group_id"] for g in failing_groups],
        "original_draft": {
            "draft_id": normalized["draft_id"],
            "groups": [
                {
                    "group_id": g["group_id"],
                    "sample_id": g["sample_id"],
                    "member_ids": list(g["member_ids"]),
                    "recorded_sample_tags": g["recorded_sample_tags"],
                }
                for g in normalized["groups"]
            ],
        },
        "recompilation": recompilation,
        "forwarded_groups": forwarded,
        "totals": {
            "original_groups_kept": len(kept_groups),
            "original_groups_failing": len(failing_groups),
            "recompiled_groups": len(recompiled_forwarded),
            "draft_sample_mismatch_current_tags": draft_current_cost,
            "draft_recorded_tag_mismatch": draft_recorded_cost,
            "recompiled_minimum_mismatch": recompiled_cost,
            "final_total_mismatch_current_tags": total_current_mismatch,
            "failing_groups_baseline_cost": baseline_failing_cost,
            "optimization_savings": (baseline_failing_cost - recompiled_cost) if recompiled_cost is not None else None,
            "unplaceable_item_ids": unplaceable,
            "complete": complete,
        },
    }
