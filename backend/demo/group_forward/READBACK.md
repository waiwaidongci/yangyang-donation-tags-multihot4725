# 分组样衣 · 稳定伙伴 · 并发签收 回读报告

- 案例：`lingwan-group-forward-companions`（菱湾社区互助站 · 同一批 24 件衣物向两处合作站分组转发）
- 规则：每组一件样衣，纸签代表全组；对照历次签收分组，每件须有至少 2 件始终同组的伙伴；
  原稿合格则照发，不合格按现有（补正后）纸签另编，最小化每件与本组样衣相异签数之和；
  并发签收按先后加锁重验，同键重试不重复签收；撤回分组仍算看过；原稿始终可回读。
- 复现：`cd backend && python3 scripts/run_group_forward.py`；测试：`python3 -m pytest tests/test_gf_*.py`

## 一、两站转发结论总览

| 站点 | 编法 | 照发原稿组 | 不合格原组 | 新编组 | 新编最小相异签数和 | 相对原样衣节省 | 求解 |
|---|---|---:|---:|---:|---:|---:|---|
| `west_partner` | partition | 4 | 2 | 2 | 11 | 3 | exact_subset_dp |
| `market_partner` | resample | 5 | 1 | 1 | 7 | 2 | exact_medoid_enumeration |

## 二、西站逐组伙伴核验（撤回回执 W-R2 仍计入）

| 原组 | 原样衣 | 结论 | 凑不齐两件同组稳定伙伴的衣物 |
|---|---|---|---|
| `DG1-warm-core` | `GF-003` | ✅ 照发原稿 | — |
| `DG2-rain-core` | `GF-006` | ✅ 照发原稿 | — |
| `DG3-wash-core` | `GF-010` | ✅ 照发原稿 | — |
| `DG4-two-cores` | `GF-011` | ✅ 照发原稿 | — |
| `DG5-fleece-core` | `GF-016` | ❌ 另编 | `GF-014`, `GF-015`, `GF-016`, `GF-017` |
| `DG6-tail` | `GF-022` | ❌ 另编 | `GF-021`, `GF-022`, `GF-023`, `GF-024` |

> 关键见证：`W-R2-WITHDRAWN` 虽已撤回，仍把 GF-014/015 与 GF-016/017 在该次签收中拆成两对；
> 三次签收取交集后，四件 fleece 衣物各自只剩 1 件始终同组伙伴，`DG5-fleece-core` 因此不合格。
> 反事实：若无视撤回回执，`DG5-fleece-core` 结论变为 合格（本系统按规则计入撤回，故判不合格）。

## 三、西站另编结果（精确子集 DP，与暴力分区 oracle 对拍一致）

- 求解器：`exact_subset_dp`，proven_optimal=True，DP 与暴力 oracle 成本/分区一致：True
- 待编池：`GF-014`, `GF-015`, `GF-016`, `GF-017`, `GF-021`, `GF-022`, `GF-023`, `GF-024`；每组至少 3 件。

| 新组 | 成员 | 选定样衣（全部最优样衣） | 组内相异签数和 |
|---|---|---|---:|
| `RC-01` | `GF-014`, `GF-015`, `GF-016` | `GF-016`（最优：`GF-016`） | 2 |
| `RC-02` | `GF-017`, `GF-021`, `GF-022`, `GF-023`, `GF-024` | `GF-023`（最优：`GF-023`） | 9 |

逐衣相异签数（相对本组样衣，当前纸签）：

- `RC-01` 样衣 `GF-016`：GF-014:1[hood]; GF-015:1[warm]; GF-016:0
- `RC-02` 样衣 `GF-023`：GF-017:2[easy_zip.fleece]; GF-021:2[light.long]; GF-022:4[easy_zip.light.long.washable]; GF-023:0; GF-024:1[washable]

## 四、市集站另编结果（保留原组边界，按补正后纸签重选样衣）

市集三次签收中撤回的 `M-R2-WITHDRAWN` 把尾组拆成两对，`DG6-tail` 不合格；采用 `resample` 编法保留六组边界，仅重选样衣。

| 原组 | 原样衣 | 新样衣（全部最优） | 最小相异签数和 | 原选样衣成本 |
|---|---|---|---:|---:|
| `DG6-tail` | `GF-022` | `GF-021` （`GF-021`, `GF-023`, `GF-024`） | 7 | 9（整组池口径） |

## 五、并发签收、幂等重试、撤回与回读实测

- 8 线程同时以同一 `Idempotency-Key=demo-west-sign-storm` 签收：胜出回执 `R-00001`，7 次调用命中重放，返回的回执 id 集合为 ['R-00001']；西站历史回执数 4（原 3 条 + 新 1 条），exactly_one_new_receipt=True。
- 风暴后主线程同键重试：replayed=True，回执 `R-00001`，历史回执数仍为 4。
- 撤回新回执 `R-00001`：receipt.withdrawn=True；西站历史仍有 4 条，撤回回执 ['R-00001', 'W-R2-WITHDRAWN'] 全部保留，种子撤回回执 `W-R2-WITHDRAWN` 仍在=True。
- 原稿回读 `lingwan-original-manuscript-gf-001`：调用方篡改返回副本后再次回读，首组仍为 `DG1-warm-core`，mutation_isolated=True。
- 优化正确性：西站待编池 DP 成本 11 = 暴力分区 oracle 11，分区一致=True。

## 六、接口与复现

HTTP 前缀 `/api/group-forward`（写操作需 analyst 令牌，读操作任意登录用户）：

| 方法与路径 | 作用 |
|---|---|
| `POST /plans` | 不落库试算一站的原稿优先转发计划（纯规则） |
| `POST /cases` | 建案例：存原稿、种入历次签收、逐站出计划 |
| `GET /cases/{id}/readback` | 逐站回读原稿、含撤回的历史、计划与台账流水 |
| `GET /cases/{id}/originals/{draft_id}` | 回读不可变原稿 |
| `GET /cases/{id}/stations/{sid}/history` | 历次签收（默认含撤回） |
| `POST /cases/{id}/stations/{sid}/sign` | 签收当前转发清单（支持 `Idempotency-Key`） |
| `POST /cases/{id}/stations/{sid}/withdraw` | 撤回回执/分组（历史保留） |
| `GET /journal` | 台账操作流水 |

```bash
cd backend
python3 scripts/run_group_forward.py
python3 -m pytest tests/test_gf_tags.py tests/test_gf_history.py tests/test_gf_groups.py \
  tests/test_gf_ledger.py tests/test_gf_http.py tests/test_gf_cli.py -q
```

