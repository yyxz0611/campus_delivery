# 三个自建 Skill 与路由基线 · 深度追问手册

> 用途：兴智杯答辩现场专家追问的应答底稿
> 全部内容基于 2026-11-30 对仓库的实测，代码位置可逐条核对
> 阅读顺序建议：先看「零、必须先主动交底的三条」，再按被问到的顺序查

---

# 零、必须先主动交底的三条

评委如果真去翻代码，会发现三个「说的比做的多」的地方。**主动说，比被问出来强。**

| # | 事实 | 怎么处理 |
|---|---|---|
| 1 | `schema_semantic_layer` 的 Skill 文档写「新增 `tools/check_semantic.py`」，但**这个文件不存在**，覆盖率校验实际落在 `tests/test_ops_semantic.py` 的 10 个用例里 | 说：**校验落在了测试里，比独立脚本更合适**——测试天然是每次提交都会跑的闸门，独立脚本要靠人记得执行 |
| 2 | `router_auth_audit` 的**扫描器没有固化成脚本文件**，当时是一次性执行（AI 现场扫 + 人工确认哪些接口本来就该裸奔） | 说：**这是明确的短板，也是我下一步第一件要做的事**——把扫描器写成 `tools/auth_audit.py`，让它能进每次回归 |
| 3 | 路由基线**只比对「方法 + 路径」字符串，不覆盖函数参数签名** | 说：参数层靠工程纪律约束（写明「不得改动已有接口的路由函数签名」），**这道闸门不假装能管签名** |

> 这三条讲清楚，反而会加分：说明你知道自己的东西边界在哪。**评委最反感的不是有短板，是不知道自己的短板。**

---

# 一、路由基线：机制、取舍、局限

## 1.1 它到底是什么（一句话）

**给所有接口的「方法 + 路径」拍一张快照，之后每次改动都拿现状和快照比：少了就报错，多了就记一笔。**

## 1.2 实现细节（被问「具体怎么做的」时按这个讲）

**基线文件** `tools/project_baseline.json`，结构就两个键：

```json
{
  "routes": ["DELETE /api/admin/users/{user_id}", "GET /api/orders", "..."],
  "tables": ["anomalies", "balance_transactions", "..."]
}
```

**采集方式**（`tools/selfcheck.py:78-90`）：正则扫 `app/routers/*.py`，抓两样东西：
- 每个模块的 `APIRouter(prefix="...")`
- 每个 `@router.get/post/put/delete/patch("子路径")`

拼成 `"方法 前缀+子路径"` 字符串，排序后存基线。

**比对逻辑**（`tools/selfcheck.py:123-133`）：

```python
removed = sorted(set(expected) - set(current))   # 基线有、现状没有
added   = sorted(set(current) - set(expected))   # 现状有、基线没有
if removed:
    report.fail(f"路由基线被破坏，丢失 {len(removed)} 个接口：{removed}")
else:
    report.ok(f"路由基线完整（{len(current)} 个接口，新增 {len(added)} 个）")
```

**行为差异**（这是设计的核心）：

| 情况 | 结果 | 为什么 |
|---|---|---|
| 新增接口 | 通过，但报告「新增 N 个」 | 加接口是正常需求，拦住没法干活；但要让人看见这次加了什么 |
| 删除接口 | **失败，退出码 1** | 删接口几乎必然是事故，不是需求 |
| 改路径或改 HTTP 方法 | **失败**（表现为「删了一个旧的」） | 同上，前端会 404 |
| 只改函数参数 | **不拦截** | 见 1.4 局限 |

## 1.3 当前实测数字（一定要记住）

跑 `python tools/selfcheck.py` 的输出：

```
[PASS] 路由基线完整（48 个接口，新增 3 个）
```

拆开看：

| 项 | 数值 |
|---|---|
| 基线快照里的接口数 | **45** |
| 当前实际接口数 | **48** |
| 丢失（removed） | **0** |
| 新增（added） | **3** |

新增的 3 个具体是：

```
GET  /api/notifications/unread-count    ← 3.2 未读红气泡
POST /api/ops/ask                       ← 3.1 运营问答
POST /api/ops/raw                       ← 3.1 只读查询入口
```

> **这是很好的证据**：45 → 48 这 3 个接口正是 3.1/3.2 迭代加的功能，基线记录和功能演进对得上，说明基线不是编的。

## 1.4 已知局限（被追问「这能保证什么」时必须说）

四条，一条都别漏：

**① 不比函数签名。**
基线里存的是路径字符串，函数有几个参数、参数类型是什么、返回什么，统统不记录。所以「把 `def list_orders(status: str)` 改成 `def list_orders(status: str, building: str)`」这种变更，基线**拦不住**。

**② 不解析 `include_router` 的二次前缀。**
采集只看 `routers/*.py` 里的 `APIRouter(prefix=...)`。如果 `main.py` 里写了 `app.include_router(xxx, prefix="/v2")`，实际对外路径会变，但基线记录的仍是 `/api/...`。

**③ 用正则不用 AST。**
循环里动态生成的路由（`@router.get(f"/{name}")`）会漏扫。当前项目没有这种写法，所以没出问题，但这是隐患。

**④ `tables` 只比表名集合，不比字段。**
新增字段不会被拦。字段靠另一条路管：`scripts/align_schema.py` 做表结构对齐，加上 AGENTS.md 里写死的 R1（`create_all` 不补列，改字段必须补迁移）。

## 1.5 为什么这样设计（被问「为什么不写测试」时）

**核心回答**：因为**测试覆盖不到「没写的测试」**。

- AI 删掉一个接口，如果那个接口恰好没有专门的测试用例，测试全绿、CI 全绿，问题照样上线
- 但基线是**全量快照**——只要接口在基线里，删了就一定报错，跟有没有测试无关

所以两者是互补关系，不是替代关系：

| 手段 | 管什么 |
|---|---|
| 路由基线 | 管**有没有少东西**（全量、轻量、无依赖） |
| 225 项测试 | 管**功能对不对**（有覆盖率的局限） |
| align_schema | 管**表结构漂移** |

一句话总结：**基线管「没丢」，测试管「没坏」。**

## 1.6 怎么改进（对应「最想改哪里」那题）

三步，按优先级：

1. **采集从正则换成 AST**：记录函数名、参数名与类型注解、是否有 `Depends`、返回类型。基线从「路径集合」升级为「接口契约集合」。
2. **把 `include_router` 的前缀纳入采集**：扫 `main.py` 的 include 语句，算出真实对外路径。
3. **基线变更强制写理由**：现在 `--init` 直接覆盖，应改成要求 `--init --reason "..."`，把理由写进基线文件的 `meta` 里。

> 讲这段时要说清：**这三步都不难，难的是先意识到「路径对上不等于接口没坏」。** 我现在意识到了，但还没补完。

---

# 二、Skill 一：`schema_semantic_layer`（语义层构建）

## 2.1 它防的是什么事故

**语义层和真实数据漂移，导致生成的 SQL 能跑、返回 200、结果是错的。**

这比报错危险得多。报错你会查；静默查错你会拿着错数字去做决定。

具体场景：语义层里写着「订单状态有 `cancelled`（已取消）」，模型就生成 `WHERE status='cancelled'`，查询成功返回 0 条，运营看到「本周没有取消订单」——**实际上库里根本没有这个状态，从来没有过**。

## 2.2 真实产物长什么样（`app/services/ops_semantic.py`，437 行 / 18.6 KB）

不是 Skill 文档里写的简单四段，实际是 **10 个顶层常量 + 11 个函数**：

| 常量 | 作用 |
|---|---|
| `SEMANTIC_TABLES` | 表与字段的中文含义，每字段带 `role`（维度/时间/度量/敏感/外键/坐标）。**当前 2 张表：orders（17 列）、anomalies（14 列）** |
| `SEMANTIC_ENUMS` | 枚举全集，**每个值带语义属性**。共 **6 类**：order_status / order_source / anomaly_type / anomaly_status / reported_role / node_type |
| `SEMANTIC_METRICS` | 指标口径，把「超时」「已送达」这类词写死成表达式。共 **8 个指标** |
| `JOIN_HINTS` | 跨表连接的正确姿势（当前 1 条：`anomalies.order_id → orders.id`） |
| `SENSITIVE_FIELDS` | 敏感字段清单（**5 个**：顾客姓名、顾客手机号、商家电话、寝室号、异常上报人） |
| `DIMENSION_NORMALIZATION` | 维度归一（`梅园1栋 → 梅园`） |
| `COVERED_TABLES` | 实际覆盖的表，`tuple(SEMANTIC_TABLES)` = **只有 2 张** |

## 2.3 最值得讲的三个细节（现场就用这三个打动人）

**细节一：枚举值带语义属性，不是简单的中英对照**

```python
"order_status": {
    "pending":       {"label": "待配送",     "stage": 1, "is_completed": False, "off_flow": False},
    "delivered":     {"label": "已到寝完成", "stage": 7, "is_completed": True,  "off_flow": False},
    "abnormal":      {"label": "异常",       "stage": None, "is_completed": False, "off_flow": True},
}
```

为什么要带 `stage` 和 `is_completed`？
因为问题「送完了多少单」中的「送完」，模型不知道对应哪个状态。有了 `is_completed`，口径就是确定的；有了 `stage`，「完成之前卡在哪一步」也能算。**这不是给模型看的翻译表，是给模型的口径表。**

而 `abnormal` 的 `stage` 是 `None`、`off_flow` 是 `True`——源码里明确写了：「**异常是旁路态，不得视为配送中之后的一步**」。这种判断，模型自己绝对推不出来。

**细节二：`reserved` 段——`cancelled` 被显式禁掉**

```python
"reserved": {
    "cancelled": "constants.py 预留标签，库中 0 条且无写入路径，不得作为查询条件生成。",
}
```

这是「枚举值必须实测」的直接产物：`constants.py` 里确实定义了 `cancelled`，但实测库里 0 条、代码里也没有写入路径。所以它进「保留区」，生成 SQL 时被 `order_status_values(include_reserved=False)` 默认排除。

**这一点最能说明 Skill 不是空话**——它抓出了一个「代码里有、数据里没有」的幽灵值。

**细节三：指标口径写死在代码里**

```python
"timeout_delivered_count": {
    "label": "超时送达单数",
    "where": ("orders.status = 'delivered' "
              "AND orders.delivered_at IS NOT NULL "
              "AND orders.delivered_at > orders.expected_delivery_at"),
    "note": "分母为已送达单数；结果必须附带口径声明「超时=实际送达晚于承诺送达」",
}
```

「超时」在自然语言里至少有三种理解，这里写死成一种，而且要求结果**必须带上口径声明**。这就是 Skill 里说的「GLOSSARY 让同一个中文词只有一个定义」的落地。

## 2.4 校验落地在哪（被问「怎么保证它和库一致」）

**Skill 原本写的是 `tools/check_semantic.py`，实际落在 `tests/test_ops_semantic.py` 的 10 个用例。** 说清为什么这样更好：**测试是每次提交都会跑的闸门，独立脚本要靠人记得执行。**

10 个用例的名字本身就说明了它管什么：

| 用例 | 管什么 |
|---|---|
| `test_order_status_covers_all_real_values` | 枚举必须覆盖库里真实出现的值 |
| `test_cancelled_is_reserved_not_selectable` | `cancelled` 不可被生成成查询条件 |
| `test_anomaly_enums_cover_real_values` | 异常枚举同样要对得上真实值 |
| `test_field_names_match_orm_columns` | 语义层字段名必须和 ORM 列名一致 |
| `test_sensitive_fields_are_declared_and_marked` | 敏感字段必须被标记 |
| `test_covers_only_requested_tables` | 不许超出声明范围 |
| `test_render_prompt_rejects_unknown_table` | 未覆盖的表必须拒绝渲染 |
| `test_render_prompt_contains_all_statuses_and_guardrails` | 渲染给模型的提示词必须含全部状态和护栏说明 |
| `test_order_status_has_business_attributes` | 枚举必须带业务属性 |
| `test_metrics_use_sets_not_single_status` | 指标要用集合口径，不能只取单个状态 |

## 2.5 追问与答法

**Q：只覆盖 2 张表，剩下 10 张呢？**
> 诚实说：运营问答的高频问题集中在订单和异常两张表，其余 10 张还没做。`COVERED_TABLES` 明确只有 2 张，语义层不假装覆盖全部——不懂的表宁可拒答，也不编。

**Q：怎么保证枚举和库里真的一致？**
> 按 Skill 规定做 `SELECT status, COUNT(*) FROM orders GROUP BY status` 实测，2026-10-27 用自建的 MCP 数据库工具跑的真实库。文件开头的注释写明了「不采信 ORM 注释推断」——因为注释是历史遗留，和数据不符是常事。

**Q：为什么不直接把建表语句丢给模型？**
> 建表语句里没有三样东西：中文业务含义、哪个字段敏感、超时到底怎么算。这三样才是自然语言能不能被正确翻译的关键。

**Q：语义层坏了会怎么样？**
> 不会报错。SQL 跑得通、HTTP 200、表格有数字，只是数字是错的。**这就是为什么它必须有测试守着。**

---

# 三、Skill 二：`nl2sql_gate`（自然语言查库安全闸门）

## 3.1 它防的是什么事故

**AI 生成的 SQL 把库改坏，或者一次拉全表把库拖死。**

## 3.2 三级降级（为什么 L1 在最前面）

```
问题 → [L1 模板命中] → 命中就执行
         ↓ 未命中
       [L2 LLM 生成] → 过五道闸门 → 执行 → 失败回退
         ↓ 失败
       [L3 拒答] → 返回「无法理解」+ 推荐问题列表
```

**为什么 L1 必须在前**：高频问题占绝大多数，模板能覆盖的部分根本不该交给模型——**零 LLM 成本、零不确定性、零延迟**。把简单问题交给模型，是花钱买不确定性。

**为什么 L3 不重试超过 2 次**：重试会把延迟从秒级拖到分钟级，用户体验反而更差。宁可明确拒答，也不要转圈。

## 3.3 五道闸门（顺序不可调换，这点必须讲清）

| # | 闸门 | 规则 | 防什么 |
|---|---|---|---|
| 1 | 语句类型 | 必须 `SELECT` 或 `WITH` 开头 | 从根上排除写操作 |
| 2 | 危险关键字 | 命中 `insert/update/delete/drop/alter/create/attach/detach/pragma/replace/vacuum` 即拒 | 子查询里的写操作、`WITH ... DELETE` 这类 |
| 3 | 注释 | 含 `--` 或 `/*` 即拒；语句体内出现 `;` 也拒 | **注释能绕过闸门 2**（`DELETE/**/FROM`），多语句能拼接第二条 |
| 4 | 表白名单 | `FROM` / `JOIN` 后的表必须全在白名单内 | 查 `sqlite_master` 这类系统表、越权读未覆盖的表 |
| 5 | 行数上限 | 无 `LIMIT` 强制追加 `LIMIT 200`，结果再 `fetchmany(200)` 兜底 | 全表扫描拖垮服务 |

**闸门 3 是整套里最见功力的地方**——很多人只做关键字匹配，结果 `SELECT 1; DROP TABLE orders` 或者 `DELETE/**/FROM` 直接穿过去。源码里专门写了这句话：「闸门 3 最容易被忽略」。

## 3.4 校验落地

| 位置 | 内容 |
|---|---|
| `app/services/ops_sql_guard.py` | 闸门实现 |
| `tools/mcp_db/server.py` | `run_readonly_query`，实际执行入口 |
| `tests/test_ops_sql_guard.py` | 15 个测试函数，collect 展开 **39 项** |
| `tools/selfcheck.py:170-196` | `check_sql_gate` 跑 5 个用例，**直接 import MCP server 调用真函数** |

selfcheck 里的 5 个用例（放行/拒绝的期望是写死的）：

```python
("SELECT id FROM orders", True),                      # 放行
("DELETE FROM orders", False),                        # 闸门 1
("SELECT * FROM orders; DROP TABLE orders", False),   # 闸门 2/多语句
("SELECT * FROM sqlite_master", False),               # 闸门 4
("SELECT * FROM orders -- comment", False),           # 闸门 3
```

## 3.5 追问与答法

**Q：为什么不靠参数化查询，要自己写闸门？**
> 两者防的东西不一样。参数化防的是「值里藏 SQL」，这里防的是「整条语句结构就是模型生成的」——没有参数可绑。闸门管结构，执行管参数，不冲突。

**Q：注释为什么单独设一道？**
> 因为注释能拆开关键字。`DELETE/**/FROM orders` 在不做注释处理的匹配里可能就过了。同理多语句——`SELECT 1; DROP TABLE orders` 只查关键字也可能漏。所以闸门 3 同时禁注释和语句体内的分号。

**Q：强制 LIMIT 200 会不会漏数据？**
> 会，而且是有意的。单次查询设上限，避免一个大结果集把服务拖死；要全量走导出，不走问答。这是可用性优先的取舍。

**Q：白名单怎么维护？**
> 和语义层的覆盖范围一致。语义层没覆盖的表，闸门直接不放行——两道防线用同一份事实，不会互相打架。

**Q：真被绕过过吗？**
> 那 5 个自检用例就是防回归的。每次改动跑 `selfcheck`，这 5 条任何一条行为变了都会失败。

---

# 四、Skill 三：`router_auth_audit`（路由鉴权审计）

## 4.1 它防的是什么事故

**接口不报错、功能正常、谁都能调——然后某天被人从外部打穿。**

这类问题最麻烦的地方：**测试不会失败，功能演示一切正常，日志里也看不出来。**

## 4.2 三分类（C 类是最有价值的部分）

| 类别 | 判定 | 风险 |
|---|---|---|
| **A 类·有鉴权** | 挂了 `Depends(...)`，或函数体内调用 `parse_token` **且**对结果做了角色/归属判断 | 低 |
| **B 类·裸奔** | 完全不读 token | 高，任何人可调 |
| **C 类·读了不判** | 读了 token 但没校验角色，只要带任意合法 token 就能调 | **最高，手工审查最容易漏** |

**C 类的判定标准写得非常具体**：读完 `parse_token` 之后，必须出现针对 `role` 或 `user_id` 的比较或分支，否则归 C 类。

> 这个判据是关键——「读了 token」和「校验了 token」是两件事，很多代码开头 `parse_token` 一下、后面完全不用，看着像有鉴权，实际没有。

## 4.3 这个 Skill 的软肋（必须主动说）

**扫描器没有固化成脚本文件。** 当时是一次性执行：AI 现场解析路由、输出三分类报告、人工确认哪些接口本来就该裸奔（比如 `/api/auth/login`），然后改代码。

**这不是遗漏，是当时的取舍**——但要承认它是短板：
- 没有脚本，就没法在每次提交时自动跑
- 现在靠的是 52 条反向用例做回归，而不是靠扫描

**下一步就是把它写成 `tools/auth_audit.py`**，让「审计」和「回归」连起来。

## 4.4 校验落地：52 条反向用例

`tests/test_auth_guard.py`：**10 个测试函数，4 处 `parametrize`，collect 展开成 52 项。**

10 个函数分别是：

```
test_requires_login                        无 token → 401
test_admin_only_rejects_student            学生 token 打管理接口 → 403
test_admin_only_rejects_rider              骑手 token 打管理接口 → 403
test_student_cannot_touch_other_resources  学生越界访问他人资源 → 403
test_rider_cannot_patch_other_rider_order  骑手改别人订单 → 403
test_rider_cannot_add_node_to_other_order  骑手给别人的订单加节点 → 403
test_owner_rider_can_patch_and_add_node    本人订单 → 放行（正向）
test_student_can_read_own_order_and_tracking  学生读自己 → 放行（正向）
test_admin_can_access_admin_apis           管理员 → 放行（正向）
test_student_can_read_own_order_detail     学生读自己详情 → 放行（正向）
```

**注意结构**：既有「该拒绝的」，也有「该放行的」。只测拒绝会过度收紧，把正常用户也挡在外面；**权限的价值在拒绝，但正确性在边界两侧。**

## 4.5 追问与答法

**Q：扫描脚本在哪？能看看吗？**
> 直说：**没固化成脚本，是一次性执行的**。当时产出的是三分类报告和代码改动，回归靠 52 条反向用例。把扫描器写成 `tools/auth_audit.py` 是我下一步的计划——这样每次提交都能自动审计一遍，而不是只在做鉴权收口那一次扫。

**Q：为什么要用 52 条这么多？**
> 10 个场景 × 参数化组合（不同角色 × 不同资源归属 × 不同接口）。权限矩阵是组合问题，不参数化就得手写几十个函数。

**Q：鉴权为什么写在路由函数体里，不用 `Depends`？**
> **这是环境逼出来的选择，而且反而帮了我。** `Depends` 依赖 starlette 的请求上下文，测试要走 `TestClient`，而 `TestClient` 要起 event loop、开本地端口——在禁用本地 socket 的受限环境里直接报 `WinError 10051`，鉴权根本测不了。
> 写在函数体里，测试可以直接调用函数、断言抛出的 401/403，**不依赖 socket**。代价是每处要写几行，所以封装成 `order_access.can_access_order` / `can_write_order` 两个函数，各接口只调一行。

**Q：401 和 403 怎么分？**
> 401 = 没登录（缺 token 或 token 无效）；403 = 登录了但角色不对或不属于你。**不把 403 写成 404**——写成 404 会让排查权限问题时无从下手，你不知道是「没这条数据」还是「你没权限」。

**Q：为什么不能靠前端隐藏按钮？**
> Skill 的禁止事项里第一条就是这个。前端隐藏只是不显示，接口照样能直接调。**后端校验是唯一有效的校验。**

---

# 五、三个 Skill 的共同设计哲学（被问「这三个算不算原创」时）

四个共性，逐条讲：

**① 每个都针对一个「不报错但危险」的失败模式**

- 语义层漂移 → 查询静默查错
- SQL 无闸门 → 库被改坏
- 未鉴权接口 → 不报错，被打穿

**这三个失败模式的共同点：功能演示全都正常，只有出事那天才知道。** 这决定了它们不能靠人工 review，只能靠结构化检查。

**② 每个都带「禁止事项」——而禁止事项写的是踩过的坑**

看这几条：
- 「不得在语义层里写『约』『大概』这类模糊表述」
- 「不得用『前端会隐藏按钮』作为不做后端校验的理由」
- 「不得跳过报告直接改代码」

这些不是凭空想的规范，是**先犯过错才写下来的**。

**③ 每个都要求「先看事实、再动手」**

- 语义层：先 `list_tables` / `describe_table` / `DISTINCT` 实测，再生成
- SQL 闸门：先看语句结构，再决定放行
- 鉴权审计：先出报告、人工确认设计意图，**再改代码**

**④ 迁移成本 = 复制目录**

每个 Skill 是一个目录 + 一份 `SKILL.md`，内含执行步骤、判断口径、禁止事项、自检用例四段。换项目时复制过去就能用。

**一句总结**：「这三个 Skill 的价值不在于『我用了 AI』，而在于**我把三次踩坑的经验，固化成了三个每次提交都会自动执行的检查**。」

---

# 六、连环追问压力测试

评委可能连问，练这几组：

**第 1 组 · 逼问路由基线**
- Q：48 个接口，基线 45 个，那 3 个新的有没有测试？
  → 有，但分布不完全一样，要如实说：
  - `POST /api/ops/ask` → `tests/test_ops_auth.py:13`（断言在鉴权路径清单里）
  - `POST /api/ops/raw` → `tests/test_ops_router.py:12,16`（挂载 + 请求体 Schema）
  - `GET /api/notifications/unread-count` → `tests/test_api.py:198` 的 `test_unread_count_flow`。**这个文件依赖 `TestClient`，属于那 16 项在受限环境跑不了的用例**，正常开发环境下通过。这一条要主动说，别等被问。
- Q：那这 3 个新接口是谁加的，为什么不更新基线？
  → 是我在 3.1/3.2 迭代里加的。**故意没更新**——留着这 3 个「新增」，正好能向评委证明这道闸门真的在跑、真的能分辨新增和丢失。
- Q：如果 AI 把 `GET /api/orders` 改成 `POST /api/orders`，能拦住吗？
  → 能。removed 会命中 `GET /api/orders`，直接失败。
- Q：那如果只是加了个可选参数呢？
  → **拦不住。这就是我说的局限**——基线只存路径，不存签名。

**第 2 组 · 逼问语义层**
- Q：`cancelled` 你怎么确定库里没有？
  → `SELECT status, COUNT(*) FROM orders GROUP BY status` 实测，结果里没有。而且全项目搜不到写 `cancelled` 的代码路径。
- Q：那如果以后要支持取消订单呢？
  → 那就把它从 `reserved` 挪到 `values`，同时补上写入路径和测试。现在禁掉是因为「定义了但没实现」，放进去会让模型生成查不到数据的条件。
- Q：语义层会不会成为瓶颈，加张表就要改代码？
  → 会，而且我认为这是对的——语义层是「唯一事实来源」，它就该被显式维护，不该自动推断。自动推断出来的东西不可信。

**第 3 组 · 逼问 SQL 闸门**
- Q：模型生成 `WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x` 能过吗？
  → `WITH` 开头能过闸门 1，但闸门 2 会命中 `DELETE` 关键字，拒绝。
- Q：`pragma` 为什么要禁？
  → 能读库结构甚至改运行时行为，属于信息泄露面。
- Q：禁了注释，用户想查带注释的 SQL 怎么办？
  → 不给。闸门不做「聪明判断」，一律拒绝——**安全闸门的价值在于规则简单、可预测，不在于场景周全。**

**第 4 组 · 逼问鉴权**
- Q：52 条全是负向的吗？
  → 不是。10 个函数里有 4 个是正向（本人能读、本人能改、管理员能进），其余是负向。**只测拒绝会把正常用户也挡出去。**
- Q：怎么保证新加的接口不会漏鉴权？
  → **目前保证不了。** 这是我要补的：扫描器没固化，新接口不会自动被审计。现在的兜底是「新增权限判断必须补越权反向用例」这条纪律，靠人守。

**第 5 组 · 逼问整体**
- Q：这三个 Skill 你自己写的还是 AI 写的？
  → AI 起草，我判断和改。**判断标准是我踩过的坑**——比如「注释能绕过关键字匹配」这条，是我先知道有这个问题，才要求写进禁止事项的。AI 不会主动想到这些。
- Q：那你的原创性到底在哪？
  → 在**选哪些坑值得固化成 Skill**，以及**每个 Skill 的判断口径定在哪**。写文档这件事本身不难，难的是知道该防什么。

---

# 七、三句压舱话（追问到最后用）

1. **「基线管没丢，测试管没坏，语义层管口径没错——三件不同的事，不能互相替代。」**
2. **「这三个 Skill 写的不是规范，是踩过的坑。禁止事项那一段，每一行都对应一次事故。」**
3. **「我明确知道它们的边界：路由基线不管签名，鉴权扫描还没固化，语义层只覆盖 2 张表。知道边界在哪，比假装没有边界重要。」**

---

## 附：核对用命令

```bash
# 路由基线与表清单
python tools/selfcheck.py

# 基线与现状的差集（自己算一遍）
python -c "import json,io,sys; sys.path.insert(0,'tools'); from selfcheck import collect_routes; b=json.load(io.open('tools/project_baseline.json',encoding='utf-8')); cur=set(collect_routes()); exp=set(b['routes']); print('removed',sorted(exp-cur)); print('added',sorted(cur-exp))"

# 测试用例收集数
python -m pytest --collect-only -q
python -m pytest --collect-only -q tests/test_auth_guard.py   # 52
python -m pytest --collect-only -q tests/test_ops_sql_guard.py # 39

# 语义层结构与覆盖
python -c "import app.services.ops_semantic as m; print('覆盖表:', m.COVERED_TABLES); print('枚举:', list(m.SEMANTIC_ENUMS)); print('指标:', list(m.SEMANTIC_METRICS))"
```
