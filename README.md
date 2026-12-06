# 社区衣物捐赠成包匹配

菱湾社区互助站两处捐赠点和五名成包志愿者的纯后端工作流。接受捐赠时逐件打暖层、易穿脱、带帽等纸签，领用单可同时有多个必需特征。手工按首个标签找货会漏查辅标签，常用标签和临时标签混杂，先挑单也可能抢走后一单唯一合适的衣物。交接固定顺序的多标签位图、词表覆盖及按装包人数和库存稀缺度安排的一件对一单取货表。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18300/healthz
curl --fail http://127.0.0.1:18300/api/workflow
```

直接访问 API 使用端口 19300，通过网关使用 18300，PostgreSQL 映射至 17800。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `lingwan-donation-bundles-s24.json` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-donation-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/clothing-bundle-cards` 定位 `lingwan-donation-bundles-s24.json`。自有批次通过 `POST /api/clothing-bundle-cards` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 多标签指示编码（MultiLabelBinarizer） 指标 `catalog_tag_coverage`。门槛为 ≥ 0.95，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18300/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-donation-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/textile-package-pairings?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

使用 item 和 request 两类卡片。点号分隔签片属性，none 代表没有属性。单张卡的属性字段限 512 个字符。词表只从库存卡采样，达到最低支持次数的属性按字典序排列；请求和库存都由 MultiLabelBinarizer 转为同一条 0/1 位串。每张卡片内的重复属性只计一次。逐卡逆变换核对已知标签，目录覆盖率用已编码的标签指派数除以总标签指派数。未收录的属性单列并交人工核对。每批目录最多支持 64 个词，超过时归并历史纸签再装包。

每个名额代表拣一件衣物并装入一个领用包。匹配同时检查尺码、全部必需属性和库存唯一性。请求依优先级、可选库存数、等待天数处理。新单没有空闲库存时搜寻增广路径，允许给已排定的请求换一件同样符合的衣物，以保留已承诺请求并尽量多配。计划给出取货点、交接点、没有候选库存的单、缺标签定义的单和未分配单。

样本为 120 件库存和 60 张领用单。检查签片乱序或重复不会改变位图、临时需求不会被当作无要求、一件衣物最多出现一次，以及零名额的待办和缺货状态。

## 分组样衣、稳定伙伴与并发签收

捐赠点把同一批衣物分组发给合作站，每组挑一件样衣、用它的纸签代表全组。该子系统在 `backend/src/groupforward/` 独立实现：规则引擎与台账只依赖标准库（HTTP 层沿用 FastAPI/Pydantic 与现有鉴权），不启动数据库也能跑全部领域测试；固定案例 `lingwan-group-forward-companions` 为 24 件衣物、西站/市集两站各 3 次历史签收（每站含 1 次已撤回签收）。中文回读报告见仓库根 `GROUP_FORWARD_READBACK.md` 与 `backend/demo/group_forward/READBACK.md`，复跑 `cd backend && python3 scripts/run_group_forward.py` 重新生成 JSON/CSV/报告。

**计算口径（与交接故事逐条对应）**

1. **纸签与相异签数**：纸签为点号分隔的属性名（`warm.hood`），`none` 表示无属性，卡内重复属性只计一次，词表按字典序固定位序。两件衣物的相异签数 = 两侧签集的对称差大小（即固定词表位图的汉明距离）。纸签补正后，新编一律读衣物的**当前**签集；原稿里记录的旧签串随原稿原样保留。
2. **始终同组的伙伴**：把每站历次签收（按 `seq, receipt_id` 排序）中每件衣物所在组的成员集合逐次取交，得到“始终同组”类；跨回执的组 id 不同，按成员集合相交而不是按组名匹配。每件衣物至少要有 2 名这样的伙伴（等价于稳定类不少于 3 件）。**撤回的回执/分组不删除、仍参与交集**；测试覆盖“忽略撤回会让结论变宽”的反事实。
3. **原稿优先、凑不齐再另编**：逐原组检查——组内每件衣物都必须在**同一原组内**有至少 2 名稳定伙伴。全部通过的组 `source=original` 照发原稿（保留原组 id、原样衣与原稿签串）；不合格组进入另编池。同一批原稿对不同站分别用各自历史判定，结论可以不同。
4. **另编的最小签数和**：`partition` 编法把待编池重新划分为每组至少 3 件（给每件两名组内伙伴），每组选使组内 Σ 相异签数最小的样衣（组 medoid，枚举即精确）；分区用子集 DP 求全局最优（≤18 件），并在测试中与暴力分区 oracle 对拍；更大池子走确定性最近邻贪心并标注 `proven_optimal=false`。`resample` 编法保留原组边界、只按当前签重选 medoid。所有并列最优样衣按 id 字典序全量返回，输出取最小 id 为唯一样衣。池子不足 3 件时给 `unplaceable_item_ids` 与 `complete=false`，不硬凑小组。
5. **并发签收按先后重验**：台账用一把可重入锁线性化所有写操作，每次签收在临界区内按当时历史做结构与已知衣号复核；服务层还校验签收组与当前转发清单的成员集合一致，不一致返回 `409 signoff_rejected`。
6. **重试不重复签收**：写接口支持 `Idempotency-Key`；同键同载荷重放返回首次回执（`replayed=true`）且不新增流水/历史，同键不同载荷返回 `409 request_key_conflict`。8 线程同键风暴实测只产生 1 条回执、7 次重放。
7. **撤回与原稿回读**：撤回只置 `withdrawn`/`withdrawn_group_ids` 标记并写流水，回执与分组仍在历史中可回读；原稿存入台账后深拷贝隔离，调用方篡改返回副本不影响再次回读。持久化兜底见 `backend/migrations/002_group_forward.sql`（`gf_cases/gf_originals/gf_receipts/gf_journal/gf_idempotency`）与 `src/groupforward/sql_store.py`。

**本批实算结论**（脚本与 48 项 pytest 可复现）：

| 站 | 编法 | 照发原组 | 不合格原组 | 新编组 | 最小相异签数和 | 节省 | 最优性 |
|---|---|---:|---:|---:|---:|---:|---|
| `west_partner` | partition | 4（DG1–DG4） | DG5-fleece-core、DG6-tail | RC-01 `[GF-014,015,016]` 样衣 GF-016 成本 2；RC-02 `[GF-017,021,022,023,024]` 样衣 GF-023 成本 9 | 11 | 3（原选样衣口径 14） | DP=暴力 oracle=11 |
| `market_partner` | resample | 5（DG1–DG5） | DG6-tail | 边界不变，样衣 GF-022→GF-021（并列最优 GF-021/023/024） | 7 | 2（原选 GF-022 成本 9） | 枚举最优 |

西站关键见证：撤回的 `W-R2-WITHDRAWN` 把 fleece 四核心在该次拆成 `[GF-014,015]`/`[GF-016,017]` 两对；三次取交后四人各只剩 1 名稳定伙伴，`DG5-fleece-core` 判不合格；若排除撤回回执，该组转为合格。市集撤回的 `M-R2-WITHDRAWN` 把尾组拆两对，只影响 `DG6-tail`。并发/幂等/撤回/回读实测全部通过（见报告第五节）。

**接口**（经网关 `http://127.0.0.1:18300/api/group-forward` 或直连 `:19300`；读操作任意登录用户，建案例/签收/撤回需 analyst 令牌）：

| 方法与路径 | 作用 |
|---|---|
| `POST /api/group-forward/plans` | 不落库试算一站的原稿优先转发计划（纯规则，请求体同 `PlanRequest`） |
| `POST /api/group-forward/cases` | 建案例：存不可变原稿、种入历次签收、逐站出计划（201） |
| `GET /api/group-forward/cases/{case_id}` | 案例与各站计划摘要 |
| `GET /api/group-forward/cases/{case_id}/readback` | 逐站回读原稿、含撤回的历史、完整计划与台账快照 |
| `GET /api/group-forward/cases/{case_id}/originals/{draft_id}` | 回读不可变原稿 |
| `GET /api/group-forward/cases/{case_id}/stations/{station_id}/history` | 历次签收（`include_withdrawn` 默认 true） |
| `POST /api/group-forward/cases/{case_id}/stations/{station_id}/sign` | 签收当前转发清单；头 `Idempotency-Key` 幂等；空体签当前计划 |
| `POST /api/group-forward/cases/{case_id}/stations/{station_id}/withdraw` | 撤回回执或组（体 `{"target": receipt_id|group_id}`），历史保留 |
| `GET /api/group-forward/journal` | 台账操作流水 |

测试：`cd backend && python3 -m pytest tests/test_gf_tags.py tests/test_gf_history.py tests/test_gf_groups.py tests/test_gf_ledger.py tests/test_gf_http.py tests/test_gf_cli.py -q`（共 48 项，含 DP 对拍暴力 oracle、8/10/12 线程并发与同键风暴、HTTP TestClient 鉴权/冲突/404、CLI 端到端再生成产物）。领域门面同时挂在 `src/domain/group_forward.py` 与 `src/domain/forwarding.py`。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `kind` | 类别字符串 |
| `size_band` | 类别字符串 |
| `tags` | 类别字符串 |
| `queue_days` | 0–90 |
| `priority` | 0–3 |
| `location` | 类别字符串 |

调优字段为 `min_stock_support`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本；`domain/group_forward.py`、`domain/forwarding.py` 是分组转发规则的领域门面。
- `backend/src/groupforward/` 是分组样衣/稳定伙伴/另编优化与并发签收子系统：`tags.py`（纸签与汉明相异数）、`history.py`（历次签收交集与稳定伙伴）、`groups.py`（原稿核验、medoid 与子集 DP 另编）、`ledger.py`（加锁台账、幂等、撤回、原稿回读）、`service.py`、`schemas.py`、`routes.py`（`/api/group-forward`）、`fixture.py`、`sql_store.py`。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束（`002_group_forward.sql` 为分组转发台账表）。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。
- `backend/tests/` 为分组转发子系统的 48 项 pytest（标签、历史交集、优化对拍、并发幂等、HTTP、CLI）；`backend/scripts/run_group_forward.py` 落盘 `backend/demo/group_forward/` 产物与根目录 `GROUP_FORWARD_READBACK.md`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
