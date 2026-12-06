#!/usr/bin/env python3
"""Reproduce the deterministic group-forwarding handoff and write read-back artifacts.

Run from anywhere::

    python3 backend/scripts/run_group_forward.py

Writes ``backend/demo/group_forward/`` (JSON + CSV + Chinese Markdown report)
and a copy of the report at the repository root as
``GROUP_FORWARD_READBACK.md``.  The script only uses the standard library plus
the ``src.groupforward`` package; no PostgreSQL/Redis is required.
"""
from __future__ import annotations

import csv
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parents[0]
sys.path.insert(0, str(BACKEND))

from src.groupforward.fixture import (  # noqa: E402
    DEMO_CASE_ID,
    DRAFT_ID,
    MARKET_STATION,
    WEST_STATION,
    build_demo_case,
)
from src.groupforward.groups import (  # noqa: E402
    optimal_partition_bruteforce,
    plan_station_forwarding,
)
from src.groupforward.service import GroupForwardService  # noqa: E402
from src.groupforward.tags import tags_by_id_map  # noqa: E402

DEMO_DIR = BACKEND / "demo" / "group_forward"
REPORT_NAME = "GROUP_FORWARD_READBACK.md"


def dump_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def write_groups_csv(path: Path, readback: dict[str, Any], tags: dict[str, frozenset[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "station_id", "source", "group_id", "sample_id", "representative_tags",
                "member_id", "member_current_tags", "distance_to_sample", "differing_tags",
                "group_cost",
            ],
        )
        writer.writeheader()
        for station in readback["stations"]:
            sid = station["station_id"]
            for group in station["plan"]["forwarded_groups"]:
                sample = group["sample_id"]
                cost = group.get("distance_cost_current_tags")
                member_distances = {
                    row["item_id"]: row for row in group.get("member_distances", [])
                }
                for member in group["member_ids"]:
                    if member in member_distances:
                        distance = member_distances[member]["distance"]
                        differing = ".".join(member_distances[member]["differing_tags"])
                    else:
                        distance = len(tags[member] ^ tags[sample])
                        differing = ".".join(sorted(tags[member] ^ tags[sample]))
                    writer.writerow({
                        "station_id": sid,
                        "source": group["source"],
                        "group_id": group["group_id"],
                        "sample_id": sample,
                        "representative_tags": group["representative_tags"],
                        "member_id": member,
                        "member_current_tags": ".".join(sorted(tags[member])) or "none",
                        "distance_to_sample": distance,
                        "differing_tags": differing,
                        "group_cost": cost,
                    })


def _counterfactual_without_withdrawn(case: dict[str, Any]) -> dict[str, Any]:
    station = next(s for s in case["stations"] if s["station_id"] == WEST_STATION)
    receipts = [dict(r, station_id=WEST_STATION) for r in station["history"]]
    without = plan_station_forwarding(
        station_id=WEST_STATION,
        garments=case["garments"],
        draft=station["original_draft"],
        receipts=receipts,
        include_withdrawn=False,
    )
    with_with = plan_station_forwarding(
        station_id=WEST_STATION,
        garments=case["garments"],
        draft=station["original_draft"],
        receipts=receipts,
        include_withdrawn=True,
    )
    return {
        "with_withdrawn_included": [
            {"group_id": v["group_id"], "ok": v["ok"], "deficient_item_ids": v["deficient_item_ids"]}
            for v in with_with["original_verdicts"]
        ],
        "withdrawn_excluded": [
            {"group_id": v["group_id"], "ok": v["ok"], "deficient_item_ids": v["deficient_item_ids"]}
            for v in without["original_verdicts"]
        ],
    }


def run_live_verification(svc: GroupForwardService, case: dict[str, Any]) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    west_plan = svc.plan(DEMO_CASE_ID, WEST_STATION)
    tags = tags_by_id_map(case["garments"])
    pool = west_plan["recompilation"]["pool_ids"]
    brute = optimal_partition_bruteforce(pool, tags, min_group_size=2 + 1)
    dp_blocks = sorted(tuple(sorted(g["member_ids"])) for g in west_plan["recompilation"]["groups"])
    bf_blocks = sorted(tuple(sorted(b)) for b in brute["blocks"])
    checks["west_exact_dp_matches_bruteforce"] = {
        "dp_cost": west_plan["recompilation"]["total_cost"],
        "bruteforce_cost": brute["cost"],
        "blocks_match": dp_blocks == bf_blocks,
    }

    # Concurrent retry storm with ONE idempotency key: exactly one receipt.
    barrier = threading.Barrier(8)

    def storm_call(index: int) -> dict[str, Any]:
        barrier.wait()
        try:
            result = svc.sign_forwarded(
                DEMO_CASE_ID, WEST_STATION,
                key="demo-west-sign-storm", actor=f"concurrent-clerk-{index}",
            )
            return {"index": index, "replayed": result["replayed"],
                    "receipt_id": result["receipt"]["receipt_id"], "order": result["order"]}
        except Exception as exc:  # pragma: no cover - reported if the demo fails
            return {"index": index, "error": f"{type(exc).__name__}: {exc}"}

    with ThreadPoolExecutor(max_workers=8) as executor:
        storm = list(executor.map(storm_call, range(8)))
    winner_id = next((r["receipt_id"] for r in storm if r.get("replayed") is False), None)
    retries_replayed = sum(1 for r in storm if r.get("replayed") is True)
    history_after_storm = svc.history(DEMO_CASE_ID, WEST_STATION)
    checks["concurrent_same_key_sign_storm"] = {
        "threads": 8,
        "winner_receipt_id": winner_id,
        "replayed_calls": retries_replayed,
        "distinct_receipt_ids_returned": sorted({r.get("receipt_id") for r in storm if r.get("receipt_id")}),
        "west_receipt_count_after": len(history_after_storm),
        "exactly_one_new_receipt": len(history_after_storm) == 4,
    }

    # Plain retry of the same key after the storm.
    replay = svc.sign_forwarded(
        DEMO_CASE_ID, WEST_STATION, key="demo-west-sign-storm", actor="retry-clerk"
    )
    checks["same_key_retry_after_storm"] = {
        "replayed": replay["replayed"],
        "receipt_id": replay["receipt"]["receipt_id"],
        "west_receipt_count": len(svc.history(DEMO_CASE_ID, WEST_STATION)),
    }

    # Withdraw the newly signed receipt; it stays in history.
    withdrawn = svc.withdraw(
        DEMO_CASE_ID, WEST_STATION, winner_id,
        key="demo-west-withdraw-1", actor="west-supervisor",
        reason="演示撤回：分组仍计入历次看过的签收",
    )
    history_after_withdraw = svc.history(DEMO_CASE_ID, WEST_STATION)
    withdrawn_rows = [r for r in history_after_withdraw if r["withdrawn"]]
    checks["withdraw_keeps_history"] = {
        "target": winner_id,
        "receipt_withdrawn": withdrawn["receipt"]["withdrawn"],
        "west_receipt_count": len(history_after_withdraw),
        "withdrawn_receipt_ids": sorted(r["receipt_id"] for r in withdrawn_rows),
        "seed_withdrawn_still_present": "W-R2-WITHDRAWN" in {r["receipt_id"] for r in history_after_withdraw},
    }

    # Original manuscript read-back is immutable.
    original = svc.original(DEMO_CASE_ID, DRAFT_ID)
    original["groups"][0]["group_id"] = "MUTATED-IN-MEMORY"
    reread = svc.original(DEMO_CASE_ID, DRAFT_ID)
    checks["original_readback_immutable"] = {
        "draft_id": DRAFT_ID,
        "first_group_id_unchanged": reread["groups"][0]["group_id"],
        "mutation_isolated": reread["groups"][0]["group_id"] == ORIGINAL_FIRST_GROUP,
    }
    checks["counterfactual_withdrawn"] = _counterfactual_without_withdrawn(case)
    return checks


ORIGINAL_FIRST_GROUP = "DG1-warm-core"


def render_markdown(case: dict[str, Any], readback: dict[str, Any], checks: dict[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add("# 分组样衣 · 稳定伙伴 · 并发签收 回读报告")
    add("")
    add(f"- 案例：`{DEMO_CASE_ID}`（菱湾社区互助站 · 同一批 24 件衣物向两处合作站分组转发）")
    add("- 规则：每组一件样衣，纸签代表全组；对照历次签收分组，每件须有至少 2 件始终同组的伙伴；")
    add("  原稿合格则照发，不合格按现有（补正后）纸签另编，最小化每件与本组样衣相异签数之和；")
    add("  并发签收按先后加锁重验，同键重试不重复签收；撤回分组仍算看过；原稿始终可回读。")
    add(f"- 复现：`cd backend && python3 scripts/run_group_forward.py`；测试：`python3 -m pytest tests/test_gf_*.py`")
    add("")
    add("## 一、两站转发结论总览")
    add("")
    add("| 站点 | 编法 | 照发原稿组 | 不合格原组 | 新编组 | 新编最小相异签数和 | 相对原样衣节省 | 求解 |")
    add("|---|---|---:|---:|---:|---:|---:|---|")
    for station in readback["stations"]:
        plan = station["plan"]
        totals = plan["totals"]
        rc = plan.get("recompilation") or {}
        solver = rc.get("solver") or "—"
        add(
            f"| `{station['station_id']}` | {station['options']['recompile_mode']} | "
            f"{totals['original_groups_kept']} | {totals['original_groups_failing']} | "
            f"{totals['recompiled_groups']} | {totals['recompiled_minimum_mismatch']} | "
            f"{totals['optimization_savings'] if totals['optimization_savings'] is not None else 0} | {solver} |"
        )
    add("")
    add("## 二、西站逐组伙伴核验（撤回回执 W-R2 仍计入）")
    add("")
    west = next(s for s in readback["stations"] if s["station_id"] == WEST_STATION)
    add("| 原组 | 原样衣 | 结论 | 凑不齐两件同组稳定伙伴的衣物 |")
    add("|---|---|---|---|")
    for verdict in west["plan"]["original_verdicts"]:
        add(
            f"| `{verdict['group_id']}` | `{verdict['sample_id']}` | "
            f"{'✅ 照发原稿' if verdict['ok'] else '❌ 另编'} | "
            f"{', '.join(f'`{i}`' for i in verdict['deficient_item_ids']) or '—'} |"
        )
    add("")
    add("> 关键见证：`W-R2-WITHDRAWN` 虽已撤回，仍把 GF-014/015 与 GF-016/017 在该次签收中拆成两对；")
    add("> 三次签收取交集后，四件 fleece 衣物各自只剩 1 件始终同组伙伴，`DG5-fleece-core` 因此不合格。")
    cf = checks["counterfactual_withdrawn"]
    cf_map = {row["group_id"]: row["ok"] for row in cf["withdrawn_excluded"]}
    add(f"> 反事实：若无视撤回回执，`DG5-fleece-core` 结论变为 "
        f"{'合格' if cf_map['DG5-fleece-core'] else '仍不合格'}（本系统按规则计入撤回，故判不合格）。")
    add("")
    add("## 三、西站另编结果（精确子集 DP，与暴力分区 oracle 对拍一致）")
    add("")
    rc = west["plan"]["recompilation"]
    add(f"- 求解器：`{rc['solver']}`，proven_optimal={rc['proven_optimal']}，"
        f"DP 与暴力 oracle 成本/分区一致：{checks['west_exact_dp_matches_bruteforce']['blocks_match']}")
    add(f"- 待编池：{', '.join(f'`{i}`' for i in rc['pool_ids'])}；每组至少 {rc['min_group_size']} 件。")
    add("")
    add("| 新组 | 成员 | 选定样衣（全部最优样衣） | 组内相异签数和 |")
    add("|---|---|---|---:|")
    for group in rc["groups"]:
        add(
            f"| `{group['compiled_group_id']}` | {', '.join(f'`{m}`' for m in group['member_ids'])} | "
            f"`{group['sample_id']}`（最优：{', '.join(f'`{s}`' for s in group['optimal_sample_ids'])}） | "
            f"{group['cost']} |"
        )
    add("")
    add("逐衣相异签数（相对本组样衣，当前纸签）：")
    add("")
    for group in rc["groups"]:
        details = "; ".join(
            f"{row['item_id']}:{row['distance']}" + (f"[{'.'.join(row['differing_tags'])}]" if row["differing_tags"] else "")
            for row in group["member_distances"]
        )
        add(f"- `{group['compiled_group_id']}` 样衣 `{group['sample_id']}`：{details}")
    add("")
    add("## 四、市集站另编结果（保留原组边界，按补正后纸签重选样衣）")
    add("")
    market = next(s for s in readback["stations"] if s["station_id"] == MARKET_STATION)
    mrc = market["plan"]["recompilation"]
    add(f"市集三次签收中撤回的 `M-R2-WITHDRAWN` 把尾组拆成两对，`DG6-tail` 不合格；"
        f"采用 `resample` 编法保留六组边界，仅重选样衣。")
    add("")
    add("| 原组 | 原样衣 | 新样衣（全部最优） | 最小相异签数和 | 原选样衣成本 |")
    add("|---|---|---|---:|---:|")
    for group in mrc["groups"]:
        baseline = next(
            (v for v in market["plan"]["original_verdicts"] if v["group_id"] == group["group_id"]),
            None,
        )
        add(
            f"| `{group['group_id']}` | `{group['original_sample_id']}` | `{group['sample_id']}` "
            f"（{', '.join(f'`{s}`' for s in group['optimal_sample_ids'])}） | {group['cost']} | "
            f"{market['plan']['totals']['failing_groups_baseline_cost']}（整组池口径） |"
        )
    add("")
    add("## 五、并发签收、幂等重试、撤回与回读实测")
    add("")
    storm = checks["concurrent_same_key_sign_storm"]
    add(f"- 8 线程同时以同一 `Idempotency-Key=demo-west-sign-storm` 签收：胜出回执 `{storm['winner_receipt_id']}`，"
        f"{storm['replayed_calls']} 次调用命中重放，返回的回执 id 集合为 {storm['distinct_receipt_ids_returned']}；"
        f"西站历史回执数 {storm['west_receipt_count_after']}（原 3 条 + 新 1 条），"
        f"exactly_one_new_receipt={storm['exactly_one_new_receipt']}。")
    retry = checks["same_key_retry_after_storm"]
    add(f"- 风暴后主线程同键重试：replayed={retry['replayed']}，回执 `{retry['receipt_id']}`，"
        f"历史回执数仍为 {retry['west_receipt_count']}。")
    wd = checks["withdraw_keeps_history"]
    add(f"- 撤回新回执 `{wd['target']}`：receipt.withdrawn={wd['receipt_withdrawn']}；"
        f"西站历史仍有 {wd['west_receipt_count']} 条，撤回回执 {wd['withdrawn_receipt_ids']} 全部保留，"
        f"种子撤回回执 `W-R2-WITHDRAWN` 仍在={wd['seed_withdrawn_still_present']}。")
    ob = checks["original_readback_immutable"]
    add(f"- 原稿回读 `{ob['draft_id']}`：调用方篡改返回副本后再次回读，首组仍为 `{ob['first_group_id_unchanged']}`，"
        f"mutation_isolated={ob['mutation_isolated']}。")
    dp_check = checks["west_exact_dp_matches_bruteforce"]
    add(f"- 优化正确性：西站待编池 DP 成本 {dp_check['dp_cost']} = 暴力分区 oracle {dp_check['bruteforce_cost']}，"
        f"分区一致={dp_check['blocks_match']}。")
    add("")
    add("## 六、接口与复现")
    add("")
    add("HTTP 前缀 `/api/group-forward`（写操作需 analyst 令牌，读操作任意登录用户）：")
    add("")
    add("| 方法与路径 | 作用 |")
    add("|---|---|")
    add("| `POST /plans` | 不落库试算一站的原稿优先转发计划（纯规则） |")
    add("| `POST /cases` | 建案例：存原稿、种入历次签收、逐站出计划 |")
    add("| `GET /cases/{id}/readback` | 逐站回读原稿、含撤回的历史、计划与台账流水 |")
    add("| `GET /cases/{id}/originals/{draft_id}` | 回读不可变原稿 |")
    add("| `GET /cases/{id}/stations/{sid}/history` | 历次签收（默认含撤回） |")
    add("| `POST /cases/{id}/stations/{sid}/sign` | 签收当前转发清单（支持 `Idempotency-Key`） |")
    add("| `POST /cases/{id}/stations/{sid}/withdraw` | 撤回回执/分组（历史保留） |")
    add("| `GET /journal` | 台账操作流水 |")
    add("")
    add("```bash")
    add("cd backend")
    add("python3 scripts/run_group_forward.py")
    add("python3 -m pytest tests/test_gf_tags.py tests/test_gf_history.py tests/test_gf_groups.py \\")
    add("  tests/test_gf_ledger.py tests/test_gf_http.py tests/test_gf_cli.py -q")
    add("```")
    add("")
    return "\n".join(lines) + "\n"


def main() -> int:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    case = build_demo_case()
    dump_json(DEMO_DIR / "group_forward_case.json", case)

    service = GroupForwardService()
    service.create_case(case)
    checks = run_live_verification(service, case)
    readback = service.readback(DEMO_CASE_ID)
    dump_json(DEMO_DIR / "group_forward_readback.json", {"readback": readback, "verification": checks})
    dump_json(DEMO_DIR / "group_forward_journal.json", {"journal": service.journal()})
    tags = tags_by_id_map(case["garments"])
    write_groups_csv(DEMO_DIR / "group_forward_groups.csv", readback, tags)

    markdown = render_markdown(case, readback, checks)
    (DEMO_DIR / "READBACK.md").write_text(markdown, encoding="utf-8")
    root_report = REPO_ROOT / REPORT_NAME
    root_report.write_text(markdown, encoding="utf-8")

    print(f"[group-forward] case={DEMO_CASE_ID}")
    for station in readback["stations"]:
        totals = station["plan"]["totals"]
        print(
            f"  - {station['station_id']}: kept={totals['original_groups_kept']} "
            f"failing={totals['original_groups_failing']} recompiled={totals['recompiled_groups']} "
            f"min_cost={totals['recompiled_minimum_mismatch']} savings={totals['optimization_savings']}"
        )
    dp = checks["west_exact_dp_matches_bruteforce"]
    storm = checks["concurrent_same_key_sign_storm"]
    print(f"  - DP==bruteforce: {dp['blocks_match']} (cost {dp['dp_cost']})")
    print(f"  - storm: {storm['threads']} threads -> 1 receipt {storm['winner_receipt_id']}, "
          f"{storm['replayed_calls']} replays")
    print(f"  - artifacts: {DEMO_DIR}")
    print(f"  - report: {root_report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
