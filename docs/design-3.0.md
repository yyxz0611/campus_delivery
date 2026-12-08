# 校园外卖配送对接平台 3.0 — 技术设计文档


> 版本：v4.0 | 日期：2026-12-08 | 形态：FastAPI + LangGraph 多 Agent + Vue3 单页 + Three.js 三维孪生
> 前序文档：`docs/design.md`（v1.0，2.0 基线设计）——本文档为 3.0 的**完整重写版**，2.0 文档保留作历史版本对照

---

## 0. 文档说明

### 0.1 版本演进

| 版本 | 核心形态 | 状态 |
|---|---|---|
| 2.0 | FastAPI + 规则驱动服务层（12 张表 / 9 路由 / 8 服务，按 `docs/design.md` 口径） | 已结项，已提交 GitHub（原始基线已改写为 `28939e3`） |
| **3.0** | 在 2.0 之上叠加 **LangGraph Supervisor 多 Agent 层**（异常应急 + 运营分析两个业务子 Agent），LLM 负责意图理解与编排，确定性算法仍由原服务层承担 | 本文档描述的版本 |
| **3.1** | 运营分析并入 AI 助手对话（`ops_agent` + `ask_ops_metrics`），独立分析页签下线；补齐统一鉴权依赖与只读闸门 | 2026-10-28 增量，已包含在本文档 |
| **3.2** | 图片审核链路升级：节点照片上传（仅 admin/rider、节点必选）、OCR 缺字软审核三态（不阻断上传）、图片风险权重并入订单风险、风险监管 Agent 工具、高风险管理员定向预警（持久化查重）、通知未读红气泡 + 全量未读数接口 | 2026-11-29 增量，已包含在本文档 |
| **3.3** | 图片内容理解主备链路（主 MiniMax-M3.1-Flash 多模态、备本地 moondream，均实测可用）；AI 助手支持图片附件；轨迹可操作工具（查轨迹/推进节点/补录备注/查照片）；自动审批开关（关=推进前确认，开=自动推进）；运营汇报改 ECharts 图表 + 简洁分析（替代纯表格）；轨迹页照片可放大保存 | 2026-11-29 增量，已包含在本文档 |
| **3.4** | 楼栋名归一（中文数字/「号楼」/空格统一为「园区+阿拉伯数字+栋」，读写两侧均归一，兼容历史数据）；推进与上报位置弹窗支持可选现场照片（自动挂到本次节点并进入审核）；消息中心按身份细粒度隔离 + 同一事件分角色文案（`notifications` 新增 `event_type`，学生屏蔽照片审核类消息，骑手只见自己订单，查不到学生不再广播全体） | 2026-11-29 增量，已包含在本文档 |
| **3.5** | **鉴权收口**：管理类接口（人员管理 / 调度 / 异常处置与联系人 / 通知测试推送）仅管理员；订单写操作（推进状态 / 补录轨迹 / 上传照片）仅骑手本人订单或管理员、学生只读；读接口按订单归属（管理员全通 / 骑手按 rider_user_id / 学生按楼栋归一 + 寝室 + 姓名）；鉴权判定写在路由函数体内（`parse_token` + 角色判断），并补 52 条越权反向回归用例 | 2026-11-30 增量，已包含在本文档 |
| **3.6** | **订单来源统一手动录入**（OCR 自动录入下线，图片只用于轨迹留痕与质量审核）；**楼栋归一覆盖到调度坐标侧**——查坐标前先归一，未知楼栋回退致远居锚点（高德 POI 实测 103.884634, 30.785989）而非哈希偏移（旧偏移最远约 5.4 km，会把楼栋甩到校园外）；调度按归一楼栋分组，同一栋楼不再拆成多个车次 | 2026-11-30 增量，已包含在本文档 |
| **3.7** | **多校门路线**：校门扩为一号门/北门/西门/西北门，调度按订单登记经纬度就近分配交接门（无坐标默认西门），车次按门分组；**渐进式路线**：每趟输出 `stops` 站点序列，前端只画到「当前待送楼栋」，该楼栋送达后自动延伸到下一栋；**通知中心**：全部标为已读补成功/失败反馈，未读计数改用后端全量数（此前只统计已加载的前 50 条） | 2026-11-30 增量，已包含在本文档 |
| **3.8** | **调度地图改单图模式**：多趟车的路线不再叠在同一张图上（易混淆），改为地图上方一排**车次标签**，点击标签即切换查看该趟车的路线；标签显示车次号、交接门、运单量与当前待送楼栋，渐进式路线逻辑保持不变 | 2026-11-30 增量，已包含在本文档 |
| **3.9** | **取证闭环落地（P0）**：`PHOTO_REQUIRED_NODES` 接线——校外交接 / 到寝交接缺证每个节点 +50 风险并定向通知管理员（持久化查重、不阻断流程）；OCR 寝室号「读到但不符」分级——不符 +70（到寝节点不符直接 100），疑似 OCR 误读（缺位/多位且编辑距离近）转人工不判错；提取号码时过滤订单号与手机号。**P1 定位来源可审计**：轨迹节点新增 `location_source`（browser/manual/ip/gnss），轨迹页显示来源徽标，HTTPS 部署方案见 `docs/部署_域名HTTPS与定位恢复.md` 与 `deploy/nginx-campus.conf`。**P2 楼道空间数据**：新增 `building_floors` / `room_spots` 两表与 `/api/spaces/*` 6 个接口（楼栋名统一归一后查库、`verified` 闸门决定能否用于配送决策），已录入致远居 6 栋 5 层 80 个寝室点位。**消息中心子栏板与私聊**：消息中心拆为「系统通知 / 私聊」，新增 `chat_threads` / `chat_messages` 两表与 `/api/chats/*` 5 个接口（管理员 ↔ 骑手/学生一对一）。**骑手岗位细分**：配送侧拆为骑手 / 运输车驾驶员 / 楼下站点人员，共享 `DELIVERY_ROLES` 权限。**室内定位**：楼道内改用「楼栋+楼层+寝室」三级定位，节点坐标取楼栋坐标并记录楼层寝室，前端提供室内图入口 | 2026-12-02 增量（其中三维投影视图前端由并行分工完成） |

| **3.9 规划全案** | **定位与取证分层升级**：①实时定位改为「车端优先 + 手机兜底」双通道（车端 GNSS/北斗模块 → 高德 Web 服务 IP 定位 → 浏览器 geolocation → 手动选点）；②骑手角色细分为**运输车驾驶员**（`driver`）与**楼下站点工作人员**（`station`），运输车由车端模块上报位置与轨迹，楼下站点改用「楼栋 + 楼层 + 寝室」三级定位；③**楼道平面图**上线（致远居消防疏散通道图），支持按楼栋/楼层/寝室定位并在轨迹页叠加；④**寝室号核对纳入风险指标**：`external_handover` 与 `dorm_delivery` 两节点强制取证，OCR 识别的寝室号与订单不一致时直接计高风险；⑤`PHOTO_REQUIRED_NODES` 从「仅定义」接线为「缺证不断单、但自动升级风险 + 管理员介入」；⑥**楼道空间数据与三维投影视图**（3.9B，另见 `docs/设计_3.9B_楼道空间数据与三维投影视图.md`）：新增 `building_floors` / `room_spots` 两表承载楼栋-楼层-寝室三级空间数据，以实地勘测的致远居 6 栋疏散图矢量化得到楼层骨架，末端定位由 GPS 改为「楼栋+楼层+寝室」，并提供可旋转放大的楼层投影视图；⑦OCR 识别的寝室号与订单不一致时按独立高权重计入风险（+70，高于黑图 60），理由是「补拍能解决的不该高风险，补拍解决不了的必须高风险」 | 2026-12-02 规划（其中 P0/P1 定位来源/P2 数据层与接口已落地，三维视图前端由并行分工完成） |

| **3.10** | **订单管理交互重构**：删除「批量导入演示订单」入口；搜索改为模糊匹配 + 下拉直选（可输入部分字符选中，不必输全串）；删除订单行内重复的「室内图」按钮，改为工具栏单一入口（管理员可切换楼栋，站点自动用自己负责楼栋）；**室内定位下线**（楼道内 GPS 无意义，改用「室内图 + 照片验收」）；浏览器定位启用并每 5 秒自动刷新；轨迹页复用调度地图（订单相关用户可看运输车位置与路径，到楼下站点后位置冻结）；**站点人员可见范围**按负责楼栋隔离，运输车配送员只看到自己车次的订单 | 2026-12-06 增量，已包含在本文档 |
| **3.11** | **致远居 6 栋三维数字孪生**：`frontend/space_twin.html` 单文件（Three.js r147，本地 UMD + CDN 降级），按实地勘测的疏散图矢量化建模——E 字型三条楼道、每层 81 间寝室、阳台统一在第 7–8 格、楼梯占 1 格；**批量高亮**待送寝室（站点一次送一筐，按楼栋点亮全部待送间，楼层按钮显示该层待送数，侧栏汇总卡显示总数与分布）；每 5 秒轮询待送清单，订单推进到寝后高亮自动消失 | 2026-12-05 ~ 12-06 增量，已包含在本文档 |
| **3.12** | **异常处置闭环重构**：异常从「一排按钮」升级为**五阶段工单状态机**（受理 → 核查 → 处置 → 结案 → 复盘），每阶段有硬性准入门槛；**定责六类**（商家 / 配送人员 / 楼下站点 / 学生 / 不可抗力 / **平台系统问题**）；SLA 分级（P1 2h / P2 4h / P3 24h）与超时预警；证据链（`evidence` JSON）累积；**协商结算**替代固定补偿（金额自选、补偿对象与责任对象分别指定、一罚一补、幂等防重复赔付、系统通知 + 私聊双通道）；**反馈报修**独立表与页签（平台系统问题走独立流程，不占订单异常）；**归档库**（完结卷宗按定责/类型分类归档，可搜索预览与取回） | 2026-12-07 ~ 12-08 增量，已包含在本文档 |
| **3.13** | **外卖平台对接契约（设计层）**：`/api/integration/contract` 输出字段映射、事件定义、签名方式与前置条件；`/api/integration/{platform}/push` 提供 mock 实现（HMAC-SHA256 签名校验 + `order_id` 幂等 + 楼栋名归一）。真实对接需平台开放平台资质与商户授权，拿到资质后替换数据源即可，契约不变 | 2026-12-06 增量（设计层），已包含在本文档 |
| **4.0** | **关键节点照片强制 + 全站输入控件统一**：校外交接 / 到寝交付**不传照片无法推进**（`PHOTO_REQUIRED_NODES` 从「仅定义」真正接线为「阻断式准入」）；到寝交付的照片提示「寝室号与外卖同框」；异常**定位环节改为管理员手动选择**（下拉 + 「其他」自定义，系统不再自动推断——自动推断会把已送达订单判成「配送完成」）；全站输入框/下拉/文本域统一视觉规范（圆角、聚焦光环、自绘箭头与搜索图标） | 2026-12-08 增量，本文档描述的版本 |

### 0.2 本文档的写作约束

- 所有模块数、表数、接口数、测试数均**取自代码实际统计**，不含规划项；
- 3.0 已实现与未实现的部分在第 10 章「已知边界」集中列出，不做美化；
- 涉及阈值、容量、路由规则的具体数值，与 `app/constants.py`、`app/config.py`、各 `services/*.py` 保持一致。

### 0.3 代码规模实测

| 项 | 数值 | 统计方式 |
|---|---|---|
| 后端 Python 文件 | 79 个 | `app/` 下全部 `.py`（含 `agents/` 15 个） |
| 后端代码行数 | 12560 行 | 同上 |
| 服务模块 | 22 个业务服务 | `app/services/`（不含 `__init__.py`） |
| 路由模块 | 15 个 | `app/routers/`（不含 `__init__.py`） |
| 业务接口 | **79 个** | `tools/project_baseline.json` 的 `routes` 口径（不含 `main.py` 内联 9 条） |
| 数据表 | **19 张** | `tools/project_baseline.json` 的 `tables` 口径 |
| 测试文件 / 用例 | 19 个 / **246 项收集**（实测 231 项通过，15 项因沙箱禁 socket 未启动） | `pytest --collect-only -q` / `pytest -q` |
| 前端资源 | `index.html` 79KB / `app.js` 88KB / `style.css` 67KB / `space_twin.html` 158KB / `vue.global.prod.js` 143KB / `three.min.js` 594KB | `frontend/` |
| 前端代码量 | `index.html` 1514 行 / `app.js` 2300 行（170 方法 + 65 数据字段 + 17 计算属性）/ `style.css` 3959 行 | 实测 |

测试用例分布：

| 测试文件 | 用例数 | 覆盖对象 | 受限环境实测 |
|---|---|---|---|
| `tests/test_agents_graph.py` | 35 | Supervisor 路由三级降级、图结构、子 Agent 异常兜底 | 全部通过 |
| `tests/test_ops_agent.py` | 8 | 运营子 Agent 路由判定、表格提取、错误载荷处理 | 全部通过 |
| `tests/test_ops_semantic.py` | 10 | 语义层表/字段/枚举覆盖、中文列名与结论生成 | 全部通过 |
| `tests/test_ops_sql_guard.py` | 39 | 只读闸门：语句类型、关键字、注释、白名单、强制 LIMIT | 全部通过 |
| `tests/test_ops_query_service.py` | 9 | 查询执行与结果序列化、时间与数值类型处理 | 全部通过 |
| `tests/test_ops_intent_guard.py` | 10 | 意图边界、拒答行为、删除类意图拦截 | 全部通过 |
| `tests/test_ops_router.py` | 8 | 接口挂载、请求体 Schema、闸门错误码 | 全部通过 |
| `tests/test_ops_auth.py` | 7 | 运营接口鉴权：无 token、伪造 token、角色不符、多角色放行 | 全部通过 |
| `tests/test_assistant_sessions.py` | 13 | 会话按角色隔离、通知工具权限矩阵 | 全部通过 |
| `tests/test_api.py` | 16 | 订单全链路、节点照片上传鉴权与三态审核、图片风险预警与查重、未读数、异常闭环、调度 | 全部通过（本地实测 150 项通过，15 项受环境限制） |

> **测试运行环境说明**：246 项中，除 `test_api.py` 的 16 项外共 230 项直接调用函数与 LangGraph 图，可在任意环境运行，本次实测全绿。
> `test_api.py` 的 16 项依赖 `starlette.TestClient`，其内部需启动 anyio event loop（涉及本地 socket），在**禁用本地 socket 的受限运行环境**下会被系统拦截并报 `OSError: [WinError 10051]`，属环境限制而非代码缺陷；在允许本地 socket 的正常开发环境下该 16 项通过。

---

## 1. 系统架构

### 1.1 四层架构总览（3.0）

```
┌──────────────────────────────────────────────────────────────┐
│                      前端（浏览器）                            │
│   Vue3 CDN 免构建单页（无 node/npm 构建链）                    │
│   10 个功能页，按登录角色过滤（admin 10 / driver 7 /            │
│   station 7 / student 6）                                      │
│   概览/人员管理/订单管理/配送轨迹/照片审核/异常应急/            │
│   统筹调度/通知中心/AI 助手/个人中心                              │
│   ＋ 独立页 space_twin.html（Three.js 三维数字孪生）             │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTP / JSON
┌───────────────────────────▼──────────────────────────────────┐
│                  后端应用层（FastAPI，15 个路由模块）           │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌───────────┐  │
│  │ 业务路由   │ │  AI 助手   │ │  安全层    │ │  数据层   │  │
│  │ orders     │ │ /api/      │ │ HMAC token │ │ SQLAlchemy│  │
│  │ tracking   │ │ assistant  │ │ PBKDF2     │ │ 2.1 同步  │  │
│  │ photos     │ │ ★ 3.0 新增 │ └────────────┘ └───────────┘  │
│  │ anomalies  │ └─────┬──────┘                                  │
│  │ dispatch   │       │                                         │
│  │ notifications│  ┌──▼────────────────────────────────────┐   │
│  │ admin      │  │  ★ 智能体层（LangGraph，3.0 新增）      │   │
│  │ balance    │  │  supervisor ─► anomaly_agent ─► finalize│  │
│  │ auth       │  │   (Router)     ops_agent ─────►          │  │
│  │ ops ★新增  │  │   (ReAct，共 13 个业务工具)               │  │
│  │ spaces     │  │                                        │  │
│  │ chats      │  │                                        │  │
│  │ feedback   │  │                                        │  │
│  │ integration│  │                                        │  │
│  └────────────┘  │   └── contextvars 注入 db session/登录身份│  │
│                   └──────┬──────────────────────────────────┘   │
└──────────────────────────┼───────────────────────────────────────┘
                           │
      ┌────────────────────┼────────────────────┬───────────────┐
      │                    │                    │               │
┌─────▼────────┐  ┌────────▼─────────┐  ┌───────▼───────┐ ┌─────▼─────┐
│ 华为云 RDS   │  │ 华为云 DCS Redis │  │  MiniMax API  │ │ 高德 Web   │
│ MySQL        │  │ 通知流 + 热点缓存 │  │ (OpenAI 兼容)  │ │ 服务 API   │
│ 19 张业务表  │  │ ↓ 降级进程内实现  │  │ minimax-m3    │ │ 步行路径   │
└──────────────┘  └──────────────────┘  └───────────────┘ └───────────┘
      │
┌─────▼──────────────────────────────────────────────────────────┐
│  华为云 OCR（通用文字识别）—— 照片中单号/寝室号校验，可选挂载   │
└────────────────────────────────────────────────────────────────┘
```

### 1.2 华为云产品拓扑

| 华为云产品 | 用途 | 在 3.0 架构中的位置 |
|---|---|---|
| CodeArts 代码智能体 | 全程开发（需求→编码→自检→部署） | 开发阶段 |
| RDS MySQL | 19 张业务表持久化 | 数据层 |
| DCS Redis | 通知流 + 热点缓存（未配置降级进程内） | 缓存层 |
| OCR 通用文字识别 | 照片中外卖单号 + 寝室号校验（可选启用） | 服务层（AI） |
| ECS | 应用部署（`<ECS公网IP>:8000`） | 计算层 |
| SWR | 容器镜像托管 | 构建层 |
| VPC + 子网 + 安全组 | 网络隔离 | 网络层 |

### 1.3 3.0 相对 2.0 的架构变更

| 维度 | 2.0 | 3.0 | 变更性质 |
|---|---|---|---|
| 请求入口 | 9 个业务路由、45 个接口 | 11 个路由、48 个接口，新增 `/api/assistant/chat`、`/api/ops/ask`、`/api/ops/raw`、`/api/notifications/unread-count` | 新增 |
| 智能编排 | 无（前端点按钮 → 后端规则执行） | LangGraph Supervisor 按自然语言意图路由至 2 个子 Agent | **新增** |
| 业务能力实现位置 | 全部在 service 层 | **仍在 service 层**，LLM 只做理解与编排 | **不变**（关键原则） |
| 运营统计 | 管理员手工翻列表 / 导 Excel 自算 | 语义层 + 指标口径 + 只读闸门，AI 助手对话内出表 | **新增** |
| 工具调用安全 | HTTP 层鉴权 | 复用同一 HMAC token + 同一订单权限模型；新增统一鉴权依赖 `require_role` | 复用 + 补齐 |
| 数据表 | 12 张 | 12 张（**未新增表**） | 不变 |
| 部署依赖 | RDS/DCS/高德 | 同上 + 外部 LLM 端点（MiniMax） | 新增一项外部依赖 |

**架构原则（贯穿全文）**：LLM 只承担「意图理解 + 编排 + 自然语言交互」三件事；**所有确定性算法（高德路径规划、贪心 TSP、车次装箱、照片审核阈值、异常补偿、超时判定、余额变更）仍由 2.0 的 service 层执行**，不被 LLM 化、不由模型输出决定业务结果。

---

## 2. 模块设计

### 2.1 路由模块（`app/routers/`，15 个）

| 模块 | 路由前缀 | 职责 | 3.0 变化 |
|---|---|---|---|
| `auth` | `/api/auth` | 注册/登录/角色切换/改密/找回密码，签发 HMAC token | — |
| `orders` | `/api/orders` | 订单 CRUD、批量导入、状态流转（自动生成轨迹节点），按角色过滤 | — |
| `tracking` | `/api/tracking` | 轨迹节点录入与查询（6 节点全链路） | — |
| `photos` | `/api/photos` | 节点照片上传（仅 admin/rider、节点必选）+ PIL/numpy 质量审核 + 可选 OCR/图像标签识别，三态审核结论 | **3.2 升级：鉴权收口 + 节点必选 + 软审核** |
| `anomalies` | `/api/anomalies` | 异常上报 → 定位 → 核查 → 补偿 → 闭环，含超时扫描 | — |
| `dispatch` | `/api/dispatch` | 车次规划 / 路线 / 人力分配 | — |
| `notifications` | `/api/notifications` | 通知历史、已读、删除、全量未读数（DB 持久化，跨设备同步） | **3.2 新增 `/unread-count`** |
| `admin` | `/api/admin` | 管理员专属：人员管理、重置密码、解绑角色、关联订单 | — |
| `balance` | `/api/balance` | 虚拟余额流水查询 / 充值 | — |
| **`assistant`** | **`/api/assistant`** | **自然语言聊天入口，内部走 LangGraph Supervisor** | **3.0 新增** |
| **`ops`** | **`/api/ops`** | **运营统计入口：`/ask` 自然语言取数、`/raw` 只读 SQL 调试（均仅管理员）** | **3.0 新增**
| **`spaces`** | **`/api/spaces`** | **楼道空间数据：楼栋 / 楼层骨架 / 寝室点位查询；`verified` 闸门决定能否用于配送决策** | **3.9 新增** |
| **`chats`** | **`/api/chats`** | **私聊：管理员 ↔ 配送人员 / 学生一对一会话；联系人按订单关联筛选，可移除（隐藏而非拉黑，有新往来会自动恢复）** | **3.9 新增** |
| **`feedback`** | **`/api/feedback`** | **反馈报修：平台系统问题（bug / 数据错误）独立流程，提交即通知管理员并按 P1 优先处理** | **3.12 新增** |
| **`integration`** | **`/api/integration`** | **外卖平台对接契约与 mock 推送（真实对接需平台资质，契约见 3.13）** | **3.13 新增** |

`/api/assistant` 对外只有 1 个接口：

| 方法 | 路径 | 请求体 | 响应 |
|---|---|---|---|
| POST | `/api/assistant/chat` | `{message: str, thread_id: str}` | `{reply: str, thread_id: str, table: object \| null}` |

`table` 字段仅在运营统计类回复中出现，结构为 `{summary, intent, columns, column_labels, rows, overview}`，由前端渲染为对话内表格。

异常策略：任何内部错误都**降级为一条友好回复（HTTP 200）**，不把 500 堆栈抛给前端，真实原因写服务端日志。

`/api/ops` 对外 2 个接口，均挂 `require_role("admin")`：

| 方法 | 路径 | 请求体 | 说明 |
|---|---|---|---|
| POST | `/api/ops/ask` | `{question: str}` | 自然语言取数，返回 `{sql, columns, column_labels, rows, row_count, summary, overview, intent, elapsed_ms}`；范围外问题返回 400 并给出可问方向 |
| POST | `/api/ops/raw` | `{sql: str}` | 直接执行 SQL，经只读闸门校验；违规返回 400 |

### 2.2 服务模块（`app/services/`，22 个）

| 模块 | 职责 | 关键依赖 |
|---|---|---|
| `auth_service` | 密码 PBKDF2 哈希、token 签发/校验、一人多角色密码唯一性校验、内置管理员初始化 | `app.security` |
| `order_service` | 订单创建/批量导入/查询、状态机单调前进（只前进不倒退）、状态流转自动生成轨迹节点 | `risk_service` |
| `tracking_service` | 轨迹节点写入与查询、订单完整日志（轨迹 + 异常）拼装 | SQLAlchemy |
| `image_audit` | 四项图像指标计算 + 三态审核判定（passed/pending/rejected）+ 华为云 OCR 调用与降级 | PIL, numpy, `app.huawei` |
| `vision_service` | 图片内容理解主备链路：主 MiniMax-M3.1-Flash 多模态、备本地 moondream，均失败降级 unverified | requests |
| `anomaly_service` | 异常上报/定位/核查留痕/超时自动补偿/闭环解决/关联联系人 | `balance_service`, `notification_service` |
| `dispatch_service` | 楼栋聚合、车次装箱、贪心 TSP 路线、楼下人力分配 | `amap_client` |
| `amap_client` | 高德地理编码 + 步行路径规划 + polyline 解码 + haversine 降级 | requests |
| `balance_service` | 虚拟余额充值/补偿/退款/消费与流水 | SQLAlchemy |
| `notification_service` | 通知落库 + Redis 推送 + 按身份的细粒度可见性 + 分角色文案 + 已读/删除状态 | `app.redis_client`, `building_service` |
| `building_service` | 楼栋名归一（中文数字 → 阿拉伯数字、「号楼」→「栋」、去空格、末尾数字补「栋」），写入侧归一、读取侧归一比较 | — |
| `risk_service` | 规则化配送风险打分（停留时长 / 超时 / 异常信号 / 照片审核加权），输出可解释原因 | SQLAlchemy |
| `risk_monitor_service` | 高风险订单检查与管理员定向预警（notifications 持久化查重，同一订单只提醒一次） | `risk_service`, `notification_service` |
| `email_service` | SMTP 发送验证码（QQ 邮箱 465 SSL） | smtplib |
| `admin_service` | 人员列表/详情/重置密码/解绑角色/关联订单轨迹 | SQLAlchemy |
| `ops_semantic` | 语义层：表/字段中文名、枚举全集、指标口径、结果列名映射、结论文案生成 | 无（纯数据定义） |
| `ops_query_service` | 自然语言意图匹配 → 取 SQL → 过闸门 → 只读执行 → 结果整形（含 summary/overview） | `ops_sql_guard`, `ops_semantic` |
| `ops_sql_guard` | 只读闸门：语句类型、关键字、注释、表白名单、强制 LIMIT | 无 |
| `anomaly_case_service` | 异常工单：自动定级、SLA 计算、五阶段推进与准入门槛判定、定责分类与判据、归档与归档库分类统计 | `models` |
| `chat_service` | 私聊会话与消息、联系人列表（按订单关联）、联系人隐藏 | `building_service` |
| `photo_service` | 节点照片落盘 → 图像审核 → 入库 → 通知 → 风险复核（供「推进状态时必须带照片」与独立上传共用） | `image_audit`, `risk_monitor_service` |
| `order_access` | 订单归属校验：管理员全通 / 配送人员按本人订单或车次 / 学生按楼栋归一 + 寝室 + 姓名 | `building_service` |

### 2.3 智能体层（`app/agents/`，3.0 新增，17 个 Python 文件）

其中 12 个为实现文件，3 个为包初始化文件（`__init__.py`）。

| 文件 | 职责 | 关键设计 |
|---|---|---|
| `graph.py` | LangGraph 图定义：supervisor → anomaly_agent / ops_agent → supervisor → finalize | 三级降级路由；懒加载单例；防来回打转 |
| `agents/anomaly_agent.py` | 异常应急子 Agent（ReAct 循环） | 基于 `create_react_agent`；外层包异常兜底 |
| `agents/ops_agent.py` | 运营分析子 Agent（ReAct 循环） | 调 `ask_ops_metrics` 取结构化表格；LLM 不可用时降级为直接调服务层，保证一定有结果 |
| `tools/anomaly_tools.py` | **5 个**工具：`query_order_log` / `report_anomaly` / `list_my_anomalies` / `get_anomaly_case` / `advance_anomaly_case` | 工具内部复用 service 与权限模型；后两个对应五阶段工单，门槛不满足时如实返回原因 |
| `tools/notification_tools.py` | 1 个工具：`send_notification` | 权限矩阵由代码强制，非由 prompt 约束 |
| `tools/risk_tools.py` | 2 个工具：`list_high_risk_orders` / `scan_risk_and_alert` | 仅管理员可用；预警由确定性规则触发并持久化查重，不由 LLM 决定 |
| `tools/tracking_tools.py` | 4 个工具：`get_order_tracking` / `advance_order_status` / `add_tracking_note` / `get_node_photos` | 推进/补录仅骑手本人订单或管理员；推进受自动审批开关控制 |
| `tools/ops_tools.py` | 1 个工具：`ask_ops_metrics` | 非管理员直接返回「仅管理员可用」；工具只调服务层，不生成 SQL |
| `llm.py` | 模型工厂：`get_llm(temperature=0.1)` | MiniMax 经 OpenAI 兼容端点接入 LangChain |
| `context.py` | `contextvars` 传递 db session 与当前登录身份 | 工具在 LLM 调用链中仍能拿到身份 |
| `prompts.py` | Supervisor 与子 Agent 的 system prompt 集中管理 | prompt 只约束表述与顺序，不承担安全 |
| `text_utils.py` | `strip_think` / `loads_first_json` | 清洗推理模型 `<think>` 块与噪声文本中的 JSON |

**状态定义**（`AgentState`）：

```python
class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]   # 消息累积，add_messages 归约
    next: str                                  # 下一跳：anomaly_agent / ops_agent / FINISH
    reply: str                                 # 给用户的一句话回复
    routed: bool                               # 本轮是否已路由（防打转）
    table: dict                                # 运营统计的结构化表格（结论/列名/行/概览）
```

**图结构**：

```
START → supervisor ─┬─(next=anomaly_agent)→ anomaly_agent → supervisor
                    ├─(next=ops_agent)────→ ops_agent ────→ supervisor
                    └─(next=FINISH)───────→ finalize ─────→ END
```

- `supervisor` 在 `routed=True` 或本轮已有 AI 回复时直接返回 `FINISH`，避免 supervisor ↔ agent 互相打转；
- 路由状态在**每轮请求入口重置**（`routed=False`），保证多轮对话中每轮都能重新路由；
- `finalize` 负责兜底文案：模型没给回复时输出默认引导语。

**模型配置**：

| 项 | 值 | 来源 |
|---|---|---|
| 模型 | `minimax-m3` | `MINIMAX_MODEL` |
| 端点 | `https://api.minimaxi.com/v1`（OpenAI 兼容） | `MINIMAX_BASE_URL` |
| 温度 | 0.1 | `get_llm()` 默认值 |
| 最大 token | 8192 | `MINIMAX_MAX_TOKENS`（推理链会占用预算，过小会截断回答） |
| 降级开关 | `minimax_enabled = bool(MINIMAX_API_KEY)` | 未配置时 `/api/assistant/chat` 返回 503 |

### 2.4 安全层（`app/security.py`）

- **HMAC 签名 token**：格式 `uid.role.exp.sig`，TTL 7 天，密钥 `AUTH_SECRET` 从 `.env` 注入；
- 校验使用 `hmac.compare_digest`（常量时间比较，防时序侧信道）；
- **PBKDF2 密码哈希**：迭代 100000 次 + 随机盐；
- **角色隔离**：token 绑定单一角色，同一自然人可用多个角色登录，但每个角色一套独立密码（注册/改密/重置时校验唯一性）。

### 2.5 前端（`frontend/`）

| 文件 | 说明 |
|---|---|
| `index.html` | Vue3 模板 + 10 个功能页定义 |
| `app.js` | 应用逻辑：`visibleTabs` 按角色过滤；学生视图的「订单管理」自动改名为「我的订单」 |
| `style.css` | 样式 + 全站输入控件统一视觉规范 |
| `vue.global.prod.js` | 本地托管的 Vue3 生产包（无外网 CDN 依赖） |
| `echarts.min.js` | 本地托管的 ECharts（运营图表） |
| `three.min.js` | 本地托管的 Three.js r147（三维孪生用） |
| `space_twin.html` | **致远居 6 栋三维数字孪生单文件页**（Three.js 场景 + 楼层骨架 + 寝室高亮 + 待送轮询） |

功能页共 10 个：`概览 / 人员管理 / 订单管理 / 配送轨迹 / 照片审核 / 异常应急 / 统筹调度 / 通知中心 / AI 助手 / 个人中心`。`visibleTabs` 按当前登录角色过滤可见集合（admin 10 / driver 7 / station 7 / student 6）；学生视图下「订单管理」自动改名为「我的订单」。另有独立页 `space_twin.html`（三维数字孪生），经 `/space-twin` 路由提供，不属于主 SPA 的页面体系。

**异常页三页签结构**（3.12 起）：`异常工单`（工作台，只显示未归档的在办工单）/ `反馈报修`（平台系统问题独立流程）/ `归档库`（已完结卷宗，按定责或异常类型分类，可搜索预览与取回）。

---

## 3. 数据库设计

### 3.1 ER 关系

```
users ──┬── user_credentials（1:N，角色凭据，唯一 user_id+role）
        ├── orders（1:N，rider_user_id 关联）
        ├── balance_transactions（1:N，余额流水）
        └── notification_user_states（1:N，已读/删除状态）

orders ──┬── delivery_nodes（1:N，轨迹节点）
         ├── photo_records（1:N，照片审核）
         ├── anomalies（1:N，异常记录）
         └── notification_subscriptions（1:N，通知订阅）

delivery_nodes ─── photo_records（1:N，节点关联照片）

notifications ─── notification_user_states（1:N，用户已读状态）

vehicle_trips（独立，order_ids JSON 关联订单）
staff_shifts（独立，按楼栋分配人力）
```

### 3.2 表结构明细（19 张）

#### users — 平台自然人
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| name | VARCHAR(64) | 姓名 |
| phone | VARCHAR(32) UNIQUE INDEX | 手机号，唯一确认「人」 |
| email | VARCHAR(128) | 邮箱 |
| balance | FLOAT | 虚拟余额（补偿入账） |
| dorm_building / dorm_room | VARCHAR | 宿舍楼栋 / 寝室号（学生订单过滤依据） |
| created_at / last_login_at | DATETIME | |

#### user_credentials — 角色凭据
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| user_id | INT FK→users.id INDEX | |
| role | VARCHAR(16) | admin / rider / student |
| password_hash | VARCHAR(128) | PBKDF2 哈希 |
| **UNIQUE(user_id, role)** | | 一人一角色一密码 |

#### orders — 外卖订单
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_no | VARCHAR(64) UNIQUE INDEX | 订单号 |
| customer_name / customer_phone | VARCHAR | 用餐人 |
| dorm_building / dorm_room | VARCHAR | 送达地址（学生权限过滤依据） |
| vendor_name / vendor_phone | VARCHAR | 商家 |
| food_items | TEXT | 餐品 |
| status | VARCHAR(32) INDEX | `pending → picked → handover → in_campus → arrived_site → dorm_delivery → delivered`（另有 `cancelled` / `abnormal`） |
| source | VARCHAR(16) | `ocr` 自动 / `manual` 手动 |
| longitude / latitude | FLOAT NULL | 实时位置 |
| rider_user_id | INT FK→users.id NULL INDEX | 承接骑手 |
| created_at / expected_delivery_at / delivered_at | DATETIME | |

#### delivery_nodes — 配送轨迹节点
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id INDEX | |
| node_type | VARCHAR(32) | `pickup / external_handover / internal_transport / site_arrival / dorm_delivery / completed` |
| occurred_at | DATETIME | 时间戳 |
| longitude / latitude | FLOAT NULL | 经纬度 |
| courier_name / vehicle_id | VARCHAR | 配送员 / 车辆 |
| note | TEXT | 备注 |

#### photo_records — 照片审核
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id INDEX | |
| node_id | INT FK→delivery_nodes.id NULL | |
| file_path | VARCHAR(256) | 相对路径 `uploads/…` |
| audit_status | VARCHAR(32) | pending / passed / rejected |
| audit_metrics | JSON | `{brightness, edge_variance, entropy, color_entropy}` |
| audit_result | JSON | `{is_black, is_blurry, is_flower_noise, has_order_no, has_room, has_context, ocr_mode}` |
| reject_reason | TEXT | 拒收原因 |

#### anomalies — 配送异常
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id INDEX | |
| anomaly_type | VARCHAR(32) | `lost` 外卖丢失 / `not_delivered` 未配送到寝 / `other` 其他（自定义说明） |
| reported_at | DATETIME | 上报时间 |
| reported_by / reported_by_user_id / reported_role | | 上报人（3.0 新增 `reported_role` 用于 Agent 路径） |
| status | VARCHAR(32) | `pending → investigating → located → compensated → resolved` |
| located_node_type | VARCHAR(32) NULL | 问题环节（4.0 起由管理员手动指定，不再自动推断） |
| located_custom | VARCHAR(64) | 选「其他」时管理员填写的具体环节 |
| handle_log | JSON | 处理留痕（动作/操作人/描述/时间戳） |
| compensation_granted / compensation_amount | BOOL / FLOAT | 是否已结算 / 金额 |
| resolution | TEXT | 结算结论（一罚一补的摘要） |
| **case_no** | VARCHAR(32) INDEX | 工单号 `AN-YYYYMMDD-XXXX`（3.12） |
| **priority** | VARCHAR(8) | `P1` 2h / `P2` 4h / `P3` 24h 的 SLA 分级（3.12） |
| **stage** | VARCHAR(16) | 五阶段工单状态：`intake → verify → action → close → retro`（3.12） |
| **assignee_user_id** | INT NULL INDEX | 工单负责人（3.12） |
| **sla_due_at** | DATETIME NULL | SLA 截止时间，超时标红（3.12） |
| **attribution** | VARCHAR(24) | 定责：merchant / rider / station / student / force_majeure / **platform**（3.12） |
| **verify_conclusion** | TEXT | 核查结论（推进到「处置」的前置条件，3.12） |
| **close_summary** | TEXT | 结案报告（推进到「复盘」的前置条件，3.12） |
| **evidence** | JSON | 证据链：定位 / 阶段推进 / 结算 / 归档的累积记录（3.12） |
| **archived_at / archive_note** | DATETIME NULL / TEXT | 归档时间与说明，归档后不在工作台显示（3.12） |

#### vehicle_trips — 运输车次
| 字段 | 类型 | 说明 |
|---|---|---|
| id / trip_no | INT PK / VARCHAR(64) UNIQUE | 车次编号 |
| scheduled_at / driver_name | DATETIME / VARCHAR | 计划时间 / 司机 |
| capacity / load | INT | 容量 40 / 已装载数 |
| route | JSON | `[{point, lon, lat}]` 路线折线 |
| order_ids | JSON | 携带订单 id 列表 |
| status | VARCHAR(32) | scheduled / departed / arrived / finished |

#### staff_shifts — 楼下人力分配
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| dorm_building | VARCHAR(64) INDEX | 楼栋 |
| shift_time / time_window | VARCHAR | 班次日期 / 时间窗 |
| courier_name | VARCHAR | 配送员 |
| order_count | INT | 承接单量（人均上限 30） |

#### notification_subscriptions — 通知订阅
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id NULL INDEX | |
| channel | VARCHAR(32) | app_push / sms / inapp |
| contact | VARCHAR(64) | 联系方式 |
| active | BOOL | 是否启用 |

#### notifications — 通知记录
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id NULL INDEX | |
| title / content | VARCHAR(128) / TEXT | |
| target_role | VARCHAR(16) NULL INDEX | 按角色广播 |
| target_user_id | INT NULL INDEX | 定向到具体用户 |
| event_type | VARCHAR(32) INDEX | 事件类型（订单录入/配送进度/照片审核/异常上报/异常处理/补偿发放/风险预警/系统消息），用于按业务维度做可见性与文案区分 |
| created_at | DATETIME INDEX | |

#### notification_user_states — 用户通知状态
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| notification_id | INT FK→notifications.id INDEX | |
| user_id | INT FK→users.id INDEX | |
| is_read / is_deleted | BOOL | 每人独立 |
| read_at | DATETIME NULL | |
| **UNIQUE(notification_id, user_id)** | | |

#### balance_transactions — 余额流水
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| user_id | INT FK→users.id INDEX | |
| order_id | INT FK→orders.id NULL INDEX | |
| type | VARCHAR(16) | recharge / compensation / **penalty**（责任扣款）/ refund / consume |
| amount | FLOAT | 正数=入账，负数=扣减 |
| balance_after | FLOAT | 变动后余额 |
| description / created_at | TEXT / DATETIME INDEX | |

#### order_pings — 位置心跳（3.10）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| order_id | INT FK→orders.id INDEX | 与业务节点分离，纯位置采样 |
| user_id | INT FK→users.id INDEX | 上报者 |
| latitude / longitude / accuracy | FLOAT | 坐标与精度 |
| source | VARCHAR(16) | browser / manual / ip |
| created_at | DATETIME INDEX | 每 5 秒一次 |

#### feedbacks — 反馈报修（3.12）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| title / description | VARCHAR(120) / TEXT | 平台系统问题（bug / 数据错误 / 功能异常） |
| photos | JSON | 截图列表 |
| reporter_user_id / reporter_name / reporter_role | | 报修人 |
| priority | VARCHAR(8) | 系统问题一律 P1 |
| status | VARCHAR(16) INDEX | pending / handling / resolved / closed |
| created_at / handled_at | DATETIME | |
| handler_name / handle_note | VARCHAR / TEXT | 处理人与处理说明 |

#### chat_threads — 私聊会话（3.9）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| initiator_user_id / receiver_user_id | INT FK→users.id INDEX | 一对一 |
| order_id | INT FK→orders.id NULL | 关联订单，用于相关性判定 |
| created_at / last_message_at | DATETIME | 联系人排序依据 |

#### chat_messages — 私聊消息（3.9）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| thread_id | INT FK→chat_threads.id INDEX | |
| sender_user_id | INT FK→users.id INDEX | |
| content | TEXT | |
| read_at / created_at | DATETIME | |

#### chat_contact_hides — 联系人隐藏（3.9）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| user_id / peer_id | INT FK→users.id | |
| hidden_at | DATETIME | |
| **UNIQUE(user_id, peer_id)** | | 移除联系人 = 隐藏而非拉黑；有新订单往来会自动恢复 |

#### building_floors — 楼栋楼层骨架（3.9）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| building / floor | VARCHAR / INT | |
| skeleton | JSON | 矢量化楼层骨架（疏散图数字化） |
| functional_rooms | JSON | 功能房（洗衣房 / 自习室等） |
| source / verified / remark | | 来源、`verified` 闸门决定能否用于配送决策 |

#### room_spots — 寝室点位（3.9）
| 字段 | 类型 | 说明 |
|---|---|---|
| id | INT PK | |
| building / floor / room_no | | 三级空间定位 |
| corridor / side / seq | | 楼道 / 左右侧 / 序号 |
| x / y / w / h | FLOAT | 归一化 0~1 坐标 |
| nearest_stair / tags | | 最近楼梯 / 标签 |
| **UNIQUE(building, floor, room_no)** | | |

### 3.3 3.0 与数据层的关系（重要）

3.0 **没有新增任何数据表**，原因是：

1. AI 会话的短期记忆由 LangGraph checkpoint 承担（当前 `MemorySaver`，进程内）；
2. Agent 的每一次工具调用最终都落到 2.0 的既有表上——异常写 `anomalies`，通知写 `notifications` + `notification_user_states`，查询读 `orders` / `delivery_nodes`；
3. 因此**3.0 不产生新的数据孤岛**，审计与回溯仍沿用同一套表。

生产环境若要持久化多轮对话，只需把 `build_graph()` 中的 `checkpointer=MemorySaver()` 换成 `langgraph.checkpoint.redis.RedisSaver`（基于 `settings.redis_url`），**无需改表**。

---

## 4. 关键流程

### 4.1 AI 助手请求全链路（3.0 核心）

```
前端「AI 助手」Tab 发送 message
   │
   ▼
POST /api/assistant/chat   {message, thread_id}
   │
   ├─ ① 鉴权：parse_token(X-Auth-Token)
   │      失败 → HTTP 401「请先登录后再使用 AI 助手」
   │
   ├─ ② 可用性：settings.minimax_enabled
   │      为假 → HTTP 503「AI 助手未配置」
   │
   ├─ ③ 会话隔离：resolve_thread_id(current, requested)
   │      前缀 = "{user_id}_{role}"
   │      请求带后缀且前缀匹配 → 采用；否则回落默认会话
   │
   ├─ ④ 上下文注入：set_context(db, current)  ← contextvars
   │      把 db session 与登录身份放进同步调用链
   │
├─ ⑤ 图执行：graph.invoke({messages:[user], routed:False, table:None},
   │                        config={configurable:{thread_id}})
   │      supervisor → anomaly_agent / ops_agent → supervisor → finalize
   │
   ├─ ⑥ 回复提取：_extract_reply(messages)
   │      取最后一条有内容 AI 消息，剥离 thinking 块
   │
   └─ ⑦ 返回 {reply, thread_id, table}
           table 非空（运营统计）→ 前端在气泡下方渲染为表格
           table 每轮入口重置为 None，避免上一轮表格残留
           任何异常 → 兜底回复（HTTP 200），异常写日志
          finally: reset_context(tokens)
```

### 4.2 Supervisor 三级降级路由

模型表现不可控，因此路由设计为三级降级，**任何一级失败都能得到回复，绝不抛错**：

```
① function calling（with_structured_output(Router, method="function_calling")）
      └─ 解析失败或未返回 tool_calls
            │
            ▼
② 模型输出 JSON 文本
      └─ 清洗  thinking → 去 ``` 围栏 → loads_first_json 提取首个合法 JSON
            └─ 仍失败
                  │
                  ▼
③ 关键词规则兜底
      命中运营统计特征词（23 个）        → ops_agent
      否则命中异常/通知类关键词（41 个） → anomaly_agent
      均未命中                          → FINISH（输出默认引导语）
```

**路由决策 schema**（Pydantic `Router`）：

| 字段 | 类型 | 约束 |
|---|---|---|
| `next` | `Literal["anomaly_agent", "ops_agent", "FINISH"]` | 只允许三个取值 |
| `reply` | `str` | 给用户看的一句话中文回复 |

**关键词兜底表**（两张表，共 67 个词）：

**运营统计**（`OPS_KEYWORDS`，23 个，优先匹配）：

`超时 / 迟到 / 未按时 / 按楼栋 / 各楼栋 / 哪个楼栋 / 楼栋分布 / 订单量 / 单量 / 订单数量 / 订单总数 / 多少单 / 异常类型 / 异常分布 / 异常状态 / 异常处理进度 / 订单状态 / 状态分布 / 占比 / 统计 / 汇总 / 排名 / 趋势`

**异常、通知与风险**（`ANOMALY_KEYWORDS`，44 个）：

- 异常类：`丢失 / 丢单 / 丢了 / 丢件 / 不见 / 没收到 / 未收到 / 没有收到 / 没送到 / 未送达 / 没送达 / 未送到 / 没送 / 未送 / 送错 / 送错楼 / 送错楼栋 / 异常 / 投诉 / 餐品 / 洒了 / 餐洒 / 凉了 / 漏餐 / 错餐 / 缺餐 / 坏掉`
- 风险监管类：`风险 / 高风险 / 预警`
- 通知类：`通知 / 发消息 / 发个消息 / 发信息 / 联系管理员 / 联系骑手 / 联系学生 / 告诉管理员 / 转告 / 催一下 / 催单 / 催个单 / 发个通知 / 留言`

**防打转机制**：supervisor 入口检查 `state.routed` 或「本轮已有 AI 回复」→ 直接 `FINISH`。多轮对话中每轮请求入口把 `routed` 重置为 `False`，保证第二轮能重新路由。

### 4.3 异常应急 Agent 的 ReAct 流程

```
用户：「订单 12345 到现在还没送到寝室，帮我上报一下」
   │
   ▼
anomaly_agent（ReAct 循环，create_react_agent）
   │
   ├─ 思考 → 需要订单真实状态
   │    └─ tool: query_order_log(order_no="12345")
   │            ├─ 查不到订单      → 返回「未找到订单…请核对订单号」
   │            ├─ 无权访问        → 返回「您无权查询该订单…」
   │            └─ 有权            → 返回 JSON：订单状态 + 6 类轨迹节点 + 既有异常记录
   │
   ├─ 思考 → 确认存在且未送达
   │    └─ tool: report_anomaly(order_no, anomaly_type="not_delivered", description)
   │            └─ 复用 anomaly_service.report_anomaly
   │                 ├─ 落库 anomalies（status=pending，handle_log 留痕）
   │                 ├─ 订单状态置 abnormal
   │                 └─ 通知管理员
   │
   └─ 回复：「已上报，异常已登记，后续会有负责人跟进」
```

工具调用约束（写进 `ANOMALY_AGENT_PROMPT`）：

1. 给出结论或上报前**必须先调 `query_order_log`**，禁止凭空判断；
2. 严禁编造订单号、金额、轨迹节点；
3. 补偿金额由平台规则决定，**Agent 不得擅自承诺具体数额**；
4. 订单不存在或无权访问时如实告知，不假装成功。

### 4.4 运营分析 Agent 的取数流程

```
用户问「上周各楼栋超时订单数量」（管理员）
   ├─ supervisor 路由 → ops_agent
   │
   ├─ ops_agent 调 tool: ask_ops_metrics(question)
   │      ├─ 工具内校验身份：非 admin → 直接返回「仅管理员可用」
   │      ├─ ops_query_service.ask(question)
   │      │     ├─ 意图匹配（5 类模板）→ 命中则取预置 SQL
   │      │     │     └─ 未命中 → 抛 UnsupportedQuestion（明确拒答，不猜）
   │      │     ├─ ops_sql_guard.validate_sql（只读 / 白名单 / LIMIT / 禁注释）
   │      │     └─ 只读执行 → 结果整形（summary / overview / column_labels）
   │      └─ 返回 JSON 字符串
   │
   ├─ ops_agent 从 ToolMessage 解析出结构化表格 → 写入 state.table
   └─ 回复：一句结论（前端在气泡下方渲染表格）
```

**降级路径**（`ops_agent` 的 `safe_ops_agent`）：模型不可用或本轮未触发工具时，
直接调 `ops_query_service.ask()` 得到同样结构的结果——**不经过 LLM，仍能出表**。

**设计约束**：运营子 Agent **不生成 SQL**。模型只负责把问题交给工具，
取数由服务层按预置口径执行；因此「模型写错 SQL 把数据查错或删掉」这一类风险被结构性排除。

**能力边界（如实说明）**：当前支持 5 类指标——各楼栋超时统计、异常类型分布、
异常处理进度、各楼栋订单量、订单状态分布。范围外问题明确拒答并给出可问方向，
不接 LLM 自由生成 SQL。

### 4.5 工具调用的权限校验（安全关键）

工具函数不自行判断权限，而是**复用 2.0 的订单权限模型**（`app/agents/tools/anomaly_tools.py` 与 `notification_tools.py` 内各有一份同构实现）：

| 当前身份 | 可访问订单的条件 |
|---|---|
| 管理员 admin | 全部订单 |
| 骑手 rider | `order.rider_user_id == 当前 user_id` |
| 学生 student | `user.dorm_building == order.dorm_building` **且** `user.dorm_room == order.dorm_room` **且** `user.name == order.customer_name` |

身份来自 `contextvars`（`get_current_user()`），即 FastAPI 注入的同一个 token 解析结果——**Agent 不存在提权路径**。

### 4.6 通知工具的权限矩阵

`send_notification(target, title, content, order_no="")` 的目标支持：

- `admin` / `rider` / `student` —— 按角色广播给该角色所有人；
- `user:<手机号>` —— 定向到指定用户。

| 调用者 | 可用目标 | 校验 |
|---|---|---|
| 管理员 | 任意角色 / 任意指定用户 | 指定手机号必须存在，否则返回「未找到手机号…」 |
| 学生 / 骑手 | 仅 `admin` | 指定用户或非 admin 角色一律拒绝 |

填写 `order_no` 时额外校验订单访问权，无权则**不发送**并如实返回。

### 4.7 异常工单五阶段状态机（3.12）

```
受理 intake ──→ 核查 verify ──→ 处置 action ──→ 结案 close ──→ 复盘 retro ──→ 归档
   （无门槛）      需已定位环节      需核查结论      需定责        需结案报告
                  + 核查结论        + 需补偿时先结算
```

**阶段职责（严格分工，不重叠）**：

| 阶段 | 管理员要做的事 | 提供的输入控件 |
|---|---|---|
| 受理 | 无（直接推进） | 无 |
| 核查 | 看轨迹 → 选问题环节 → 联系相关人核实 → 写核查结论 | 轨迹/联系按钮组、问题环节下拉（含「其他」自定义）、核查结论 |
| 处置 | 定责 → 协商结算 | 定责下拉、协商结算按钮 |
| 结案 | 写结案报告 | 结案报告输入框 |
| 复盘 | 归档（可取回） | 归档按钮 |

**定位环节由管理员手动指定**：早期版本由系统按「轨迹最后一个节点的下一环节」自动推断，实测会把已送达订单判成「配送完成」，无参考价值。现改为下拉选择（含「其他」可自填），**系统不替管理员判断责任**。

**准入门槛**（后端 `gate_check` 强制，前端实时提示缺什么）：

| 推进到 | 门槛 |
|---|---|
| 核查 | 无（定位在核查阶段完成） |
| 处置 | 已定位问题环节 + 核查结论非空 |
| 结案 | 已选定责；定责为商家/配送/站点/平台时须先完成补偿 |
| 复盘 | 结案报告非空 |

> **设计约束（踩坑总结）**：门禁要求的字段，其输入控件**必须与门禁处于同一步**（推进到 X 需要的字段，必须在 X 的**前一个阶段**可填）。否则必然死锁。该约束已固化为 `lab_report/check_deadlock2.py` 自动检查。

### 4.8 协商结算（3.12）

```
管理员选择补偿对象 + 责任对象 + 金额
        ↓
幂等校验（已结算则拒绝，防连点重复赔付）
        ↓
balance_transactions  一罚一补：
   补偿对象  +amount（type=compensation）
   责任对象  -amount（type=penalty）
        ↓
三方通知：上报人 / 补偿对象 / 责任对象
   系统通知（notifications）+ 私聊（chat_messages）双通道
        ↓
写入 anomalies.evidence（kind=settlement）与 handle_log
```

### 4.9 关键节点照片强制准入（4.0）

```
PATCH /api/orders/{id}/status
        ↓
目标状态 → 节点类型（STATUS_TO_NODE）
        ↓
节点 ∈ PHOTO_REQUIRED_NODES {external_handover, dorm_delivery}
        ↓
未带 photo_base64 → 400「「校外交接」必须上传现场照片才能推进」
        ↓
带照片 → 推进状态 → 照片挂到刚生成的节点 → 走 photo_service（审核/通知/风险复核）
```

**到寝交付的照片提示**：界面标注「此照片需寝室号与外卖同框，用于核对是否送达正确寝室」，与 OCR 寝室号校验形成闭环。

### 4.10 三维孪生待送高亮（3.11）

```
站点人员在室内图查看本栋三维模型
        ↓
GET /api/orders/pending-rooms?building=致远居6栋
   （站点人员限定为自己负责的楼栋）
        ↓
applyMultiHighlight(rooms)  逐间换高亮材质 + 线框笼
        ↓
楼层按钮显示该层待送数（角标）、侧栏汇总卡显示总数与分布
        ↓
每 5 秒轮询（pendingRoomsKey 比对，无变化不重建，避免闪烁）
        ↓
订单推进到寝 → 对应高亮自动消失
```

### 4.7 保留的 2.0 核心流程

3.0 未改动以下流程的算法与实现，仅在自然语言入口下被 Agent 调用：

**① 订单全链路（6 节点轨迹）**

```
商家出餐 → [pickup] 取餐
         → [external_handover] 校外交接（骑手 → 运输车）
         → [internal_transport] 校内运输
         → [site_arrival] 楼下站点到达
         → [dorm_delivery] 到寝交付
         → [completed] 配送完成
每个节点：时间戳 + 经纬度 + 配送员；状态流转自动生成节点，状态只前进不倒退
```

**② 节点照片上传与三态审核流程（3.2 升级）**

```
仅 admin/rider 可上传（未登录 401 / 学生 403 / 骑手越权他人订单 403）
必须指定配送节点且节点须属于该订单（否则 400）
    │
    ▼
上传照片（始终保存，不阻断）→ PIL + numpy 计算四项指标
    ├─ 平均亮度 < 30 / 拉普拉斯方差 < 60 / 颜色熵 > 7.0
    │      → audit_status = rejected（质量不通过，已保存）
    ├─（可选）华为云 OCR：缺外卖单号或寝室号
    │      → audit_status = pending（待人工复核，已保存，不再拒收）
    ├─（可选）华为云图像标签：画面清晰但未识别到外卖内容
    │      → audit_status = pending（待人工复核）
    └─ 质量正常且核验通过 → audit_status = passed
OCR / 图像标签未配置或调用异常 → 降级为 unverified，不视为识别失败、不加风险分
上传落库后 → risk_monitor_service 检查订单风险
    └─ 风险分 ≥ 60（高）→ 定向通知管理员（同一订单持久化查重，只提醒一次）
```

**③ 异常补偿闭环**

```
上报「未收到」
  ├─→ 按订单号定位异常环节 → located_node_type
  ├─→ 通知管理员 + 骑手核查
  └─→ 超时扫描（阈值 600 秒）
        ├─ 超时且未补偿 → 自动补偿：入账学生虚拟余额（默认 5.0 元）+ 退款 + 通知
        └─ 未超时 → 继续等待
```

**④ 统筹调度流程**

```
待调度订单（状态 ∈ handover/in_campus/arrived_site/dorm_delivery）
  ├─→ 按楼栋聚合
  ├─→ 车容量 40 装箱 → 生成车次（车次号 TRIP<时分秒>-<序号>）
  ├─→ 高德步行路径规划求楼栋间真实路网距离
  ├─→ 最近邻贪心 TSP 排序（校外交接点固定西门）
  └─→ 人力按人均 30 单分配到各楼栋
```

> 路网贴合要点：高德 `polyline` 的首末点是**道路吸附点**，不是手填坐标。楼栋标注点一律取折线末点、下一段起点取上一段末点，折线才能首尾相接，否则会出现穿楼直线。

---

## 5. 技术选型

| 层 | 技术 | 选型理由 |
|---|---|---|
| 前端 | Vue3（本地托管 CDN 包） | 免构建单页；无 node/npm 环境仍可迭代 |
| 后端框架 | FastAPI 0.116.1 | 类型注解 + 自动 OpenAPI 文档 |
| ORM | SQLAlchemy 2.1.1（同步） | 同步栈避免额外 async 驱动；2.0 风格统一 |
| 数据校验 | Pydantic 2.11.7 | 与 FastAPI 原生集成；Agent 路由决策同样用 Pydantic schema 约束 |
| Agent 编排 | LangGraph 1.2.16 | 状态图 + checkpoint 天然适配「多轮 + 工具调用 + 会话隔离」 |
| LLM 接入 | langchain-openai 1.7.2 → MiniMax（OpenAI 兼容端点） | 无需专用 SDK，模型可换 |
| Agent 记忆 | langgraph-checkpoint 4.3.0（当前 `MemorySaver`） | 生产可换 `RedisSaver` 接 DCS |
| 图像处理 | Pillow 11.3.0 + NumPy 2.3.2 | 质量指标本地实时计算 |
| 地图服务 | 高德 Web 服务 API | 真实路网路径规划 |
| 缓存/消息 | 华为云 DCS Redis 6.2.0（降级进程内） | 通知流实时推送 |
| 云数据库 | 华为云 RDS MySQL（pymysql / psycopg2 二选一） | 托管、内网访问 |
| 云 AI | 华为云 OCR | 通用文字识别校验单号/寝室号 |
| 容器化 | Docker（python:3.13-slim）+ systemd | 镜像可移植 + 守护进程 |
| 测试 | pytest | 246 项用例 |

**为什么用 LangGraph 而不是裸 LangChain AgentExecutor**：需要「主调度 → 子 Agent → 回主调度 → 收尾」的可控多跳结构、每轮重置路由状态、以及按 `thread_id` 隔离的多轮记忆，这三点用状态图实现比 AgentExecutor 直接。

---

## 6. 安全设计

### 6.1 沿用 2.0 的防护

| 威胁 | 防护措施 |
|---|---|
| 密码泄露 | PBKDF2（100000 次迭代 + 随机盐） |
| Token 伪造 | HMAC-SHA256 签名（`uid.role.exp.sig`），`compare_digest` 常量时间比较，7 天 TTL |
| 越权访问 | 角色隔离：学生按寝室+姓名过滤，骑手按 `rider_user_id` 过滤 |
| 手机号泄露 | 订单对非管理员脱敏 |
| 一人多角色歧义 | 同一用户多角色密码必须互不相同（注册/改密/重置时校验） |
| AK/SK 泄露 | 凭证仅从 `.env` 注入，不硬编码，`.gitignore` 排除 |

### 6.2 3.0 新增的 LLM 侧防护

| 威胁 | 防护措施 |
|---|---|
| **提示注入导致越权取数** | 工具执行前一律走 `_can_access_order` 判定，无权即拒绝；**权限判断在代码里，不在 prompt 里** |
| **伪造 thread_id 读取他人会话** | `resolve_thread_id` 强制前缀 `{user_id}_{role}` 匹配，不匹配一律回落本身份默认会话；已有 6 条专项单测 |
| **Agent 越权发通知** | `send_notification` 内置权限矩阵：学生/骑手只能通知 admin；定向用户仅 admin 可用 |
| **模型编造业务事实** | 工具返回结构化真实数据；prompt 明令禁止编造订单号/金额/轨迹；补偿金额由平台规则决定，Agent 不承诺 |
| **模型异常导致 500** | 路由三级降级 + 子 Agent 异常兜底 + 路由层全局 try/except，最终都返回 HTTP 200 的友好文案 |
| **推理模型思考链泄漏给用户** | `strip_think` 统一剥离 `<think>…</think>`（含未闭合截断） |
| **响应体泄露内部堆栈** | 对外只返回友好文案，真实异常写服务端日志 |

### 6.3 已知安全待办

| 项 | 现状 | 建议 |
|---|---|---|
| `AUTH_SECRET` 默认值 | 代码内有兜底默认值 | 生产环境必须在 `.env` 覆盖 |
| SMTP 邮箱授权码 | 存在于配置文件 | 移入环境变量并轮换，不入库不进包 |
| `MINIMAX_API_KEY` | 仅在 `.env` | 保持不入库；生产建议加网关限流与调用配额 |
| 会话记忆持久化 | 内存态，重启丢失 | 生产切 `RedisSaver` 后可做审计留痕 |
| `admin` 路由鉴权 | 6 个接口仍只挂 `get_db`，未统一收口；新增的 `require_role` 目前只挂在 `/api/ops` 上 | 已具备统一依赖，收口动作待完成 | 将 `require_role("admin")` 挂到 admin 路由全部接口，并补「无 token 401 / 角色不符 403」反向用例 |

---

## 7. 部署架构

```
华为云 ECS（<ECS公网IP>）
  ├── /opt/campus_delivery/          项目代码
  ├── /root/venv/                    Python 3.11.6 虚拟环境
  ├── systemd campus-delivery.service 守护进程
  └── :8000                          对外提供 API + 前端静态资源

华为云 RDS MySQL（内网）      → campus_delivery 库（19 张表）
华为云 DCS Redis（内网）      → 通知流 + 热点缓存
外部 MiniMax API（OpenAI 兼容）→ LLM 推理（出网访问）
```

### 7.1 3.0 部署新增步骤

```bash
cd /opt/campus_delivery
pip install langchain==1.4.6 langchain-openai==1.7.2 langgraph==1.2.16 langgraph-checkpoint==4.3.0
```

`.env` 新增配置：

```bash
MINIMAX_API_KEY=<你的 key>
MINIMAX_BASE_URL=https://api.minimaxi.com/v1
MINIMAX_MODEL=minimax-m3
MINIMAX_MAX_TOKENS=8192
```

验证：

```bash
curl -s http://127.0.0.1:8000/api/meta
# 期望看到 redis_mode=redis、database=华为云 RDS MySQL
```

### 7.2 一键开通脚本

`scripts/provision.py` 支持子命令：

| 命令 | 作用 |
|---|---|
| `probe` | 只读列出可用 project / VPC / Subnet / RDS flavor / DCS spec |
| `create-rds` / `create-dcs` | 默认 `dry_run` 演练，加 `--apply` 才真正创建 |
| `wait <instance_id>` | 轮询状态直到 `ACTIVE` 并打印内网连接串 |

### 7.3 本地自测脚本

| 脚本 | 用途 |
|---|---|
| `scripts/check_assistant.py` | 不起 Web 服务，直接驱动 LangGraph 图，打印每轮路由结果、调用过的工具、最终回复，并统计本次新增的通知条数（验证 `send_notification` 真的落库） |
| `scripts/check_minimax_tools.py` | 校验 MiniMax 端点的 function calling 与工具 schema 兼容性 |

---

## 8. 可量化指标

### 8.1 工程指标

| 指标 | 数值 | 口径 |
|---|---|---|
| 后端规模 | 79 个 Python 文件 / 12560 行 | `app/`（含 `agents/` 15 个） |
| 自动化测试 | **246 项收集**；实测 231 项通过，15 项因沙箱禁本地 socket 未启动（环境限制） | `pytest --collect-only -q` / `pytest -q` |
| 路由模块 | 15 个 | `app/routers/` |
| 业务接口 | **79 个**（另加 `main.py` 内联 9 条：含 `/health`、`/space-twin` 与静态文件） | 见附录 A / `tools/project_baseline.json` |
| 服务模块 | 22 个业务服务 | `app/services/` |
| 数据表 | **19 张** | SQLAlchemy ORM / `tools/project_baseline.json` |
| 前端页面 | 10 个功能页，按角色过滤可见（admin 10 / driver 7 / station 7 / student 6） | `frontend/index.html` |
| 前端代码量 | `index.html` 1514 行 / `app.js` 2300 行 / `style.css` 3959 行 | 实测 |
| Agent 工具 | **13 个** | 5 异常类 + 1 通知类 + 1 运营类 + 2 风险监管类 + 4 轨迹操作类 |
| 异常工单状态机 | 5 阶段 / 6 类定责 / 3 级 SLA | `anomaly_case_service.py` |
| 三维孪生 | 致远居 6 栋 81 间寝室，Three.js r147 单文件 | `frontend/space_twin.html` |
| 运营可答指标 | 5 类 | `ops_query_service.QUESTION_PATTERNS` |
| 路由降级层数 | 3 级（function calling → JSON 文本 → 关键词） | `app/agents/graph.py` |
| 会话隔离维度 | 2 维（user_id × role） | `resolve_thread_id` |

### 8.2 业务指标

| 指标 | 数值 | 说明 |
|---|---|---|
| 异常补偿响应 | 上报后 **600 秒**（10 分钟）超时自动触发，入账 < 1 秒 | `ANOMALY_TIMEOUT_SECONDS` / `COMPENSATION_AMOUNT` |
| 默认补偿金额 | 5.0 元 | 自动入账学生虚拟余额并原路退款 |
| 轨迹节点 | 6 节点全链路（时间戳 + 经纬度 + 配送员） | `constants.NODE_TYPES` |
| 单车装载 | 40 单/车 | `VEHICLE_CAPACITY` |
| 人力分配 | 人均 30 单 | `COURIER_CAPACITY` |
| 照片审核阈值 | 亮度 < 30 / 拉普拉斯方差 < 60 / 颜色熵 > 7.0 → 质量不通过；OCR 缺字 → 待复核（不拒收） | `image_audit.audit_image` |
| 图片风险权重 | 黑图 +60 / 花图 +30 / 模糊 +20 / 清晰但缺单号或未见外卖 +10 / 齐全 +0；同节点取最新、跨节点取最高 | `risk_service.photo_risk_weight` |
| 高风险预警 | 风险分 ≥ 60 定向通知管理员，同一订单只提醒一次（持久化查重） | `risk_monitor_service` |
| 图片内容理解 | 主 MiniMax-M3.1-Flash 多模态、备本地 moondream，实测演示图正确判为无外卖；均失败降级 unverified | `vision_service` |
| 自动审批开关 | 关=Agent 推进前给确认提示；开=自动推进；仅骑手本人订单/admin 可推进 | `tracking_tools.advance_order_status` + 前端开关 |
| 运营图表 | 分布/占比类出饼图、数量对比类出条形图（ECharts），配一句话结论，明细表可折叠 | `ops_query_service.build_chart` |
| 楼栋名归一 | 写入侧统一为「园区 + 阿拉伯数字 + 栋」，读取侧归一比较；「梅园一栋」「梅园1号楼」「梅园 1 栋」与「梅园1栋」等价，兼容历史存量数据 | `building_service.normalize_building` / `same_building` |
| 消息可见性 | 管理员全见；骑手只见定向给自己或自己订单的骑手广播；学生只见定向给自己或自己订单的学生广播，且屏蔽照片审核类；查不到学生时不再广播全体 | `notification_service._is_visible` |
| 接口鉴权 | 管理类接口仅管理员；订单写操作仅骑手本人订单或管理员、学生只读；读接口按订单归属；判定写在路由函数体内，不依赖 `Depends` 依赖 | `order_access.can_access_order` / `can_write_order` |
| 越权反向用例 | 52 条（未登录 401 / 越权 403 / 归属外 403 / 本人与管理员放行） | `tests/test_auth_guard.py` |
| 静态资源版本串 | `app.js` / `style.css` / `vue.global.prod.js` / `echarts.min.js` 统一带 `?v=YYYYMMDD`，**每次改前端必升版本**；否则浏览器缓存旧 JS 配新模板 → 模板调用不存在的方法 → Vue 渲染报错 → 整页白屏 | `frontend/index.html` |
| 全局错误捕获 | 页面顶部捕获 `error` / `unhandledrejection` 并显示红色错误条（消息 + 文件行号 + stack），出错时不再「无提示白屏」 | `frontend/index.html` |
| 岗位收敛 | 配送侧只保留**配送车驾驶员**(driver) 与**楼下站点人员**(station) 两个岗位（原「骑手」已下线）；权限统一由 `DELIVERY_ROLES` 判定 | `app/constants.py` / `app/services/auth_service.py` |
| 室内高亮 | `/api/spaces/.../rooms` 每间返回 `has_order`（该寝室有未送达订单），供室内平面图高亮 | `app/routers/spaces.py` |
| 订单来源 | 统一手动录入（`source` 恒为 `manual`）；OCR 自动录入已下线，图片只作轨迹留痕与质量审核 | `order_service.create_order` / `batch_create` |
| 楼栋坐标归一 | 查坐标前先归一，「致远居一栋」命中「致远居1栋」；未知楼栋回退致远居锚点（高德 POI 实测 103.884634, 30.785989），不再用最远约 5.4 km 的哈希偏移 | `dispatch_service._coords` / `plan_dispatch` |
| 分栋坐标来源 | 高德**无分栋 POI**（POI 只有致远居整体与「致远居1舍」；搜「致远居N舍」会模糊回退到 1 舍），故分栋坐标取自**地理编码接口**按「成都工业学院郫都校区致远居N栋」的地址库匹配值（2026-11-30 实测） | `dispatch_service.CAMPUS_BUILDINGS` |
| 楼栋坐标回归 | 5 条（归一命中 / 未知楼栋不落校外 / 楼栋与校门在锚点邻域 / 来源统一 / 同栋楼不拆车次） | `tests/test_campus_coords.py` |
| 多校门路线 | 校门一号门/北门/西门/西北门；按订单登记经纬度就近分配交接门，无坐标默认西门；车次按门分组 | `dispatch_service._gate_for_order` / `GATES` |
| 渐进式路线 | 每趟输出 `stops` 站点序列；前端只画到「当前待送楼栋」，该楼栋送达后自动延伸到下一栋（每 12 秒刷新方案） | `dispatch_service.plan_dispatch` / `app.js:routeUpTo` |
| 单图车次切换 | 多趟路线不叠在一张图；地图上方车次标签（车次号/交接门/运单量/当前站点），点击标签切换查看该趟路线 | `app.js:selectTrip` / `drawMap` |
| 消息中心子栏板 | 消息中心拆为「系统通知 / 私聊」两个栏板（不再各板块挤在一页）；私聊支持管理员 ↔ 骑手/学生一对一，会话与消息落库、按会话记未读 | `app/routers/chats.py` / `app/services/chat_service.py` |
| 骑手岗位细分 | 配送侧拆为「骑手 / 运输车驾驶员 / 楼下站点人员」，三者共享订单写权限与轨迹可见性（`DELIVERY_ROLES` 常量统一判定，避免新增角色看不到订单）；管理员可与配送侧/学生私聊，配送侧只能与管理员私聊 | `app/constants.py` / `app/services/auth_service.py` |
| 室内定位 | 楼道内 GPS 失效，改为「楼栋 + 楼层 + 寝室」三级定位：节点坐标取楼栋坐标并记录楼层寝室；前端提供三级选择（数据来自 `/api/spaces/*`）与室内图入口 | `app/services/order_service.py` / `frontend/app.js:onIndoorBuilding` |
| 通知已读反馈 | 全部标为已读返回标记条数并弹提示，失败弹错误详情；未读计数改用后端全量数（此前只统计已加载的前 50 条） | `app.js:markAllRead` / `unreadCount` |
| 通知分组折叠 | 通知中心按类型分四组（异常处置 / 配送流程 / 风险权重 / 其他），每组可折叠并显示条数与未读数；组内按时间倒序；长内容默认两行、点击展开；历史 `event_type=system` 的通知按标题关键词兜底归类 | `app.js:notifGroups` / `notifCategory` |
| 概览页通知摘要 | 概览页「最新通知」是**时间线形态**（时间点 + 分类 + 标题 + 单行摘要 + 要点），与通知中心的分组折叠是两种不同界面；**只显示全局最新 6 条**（不是每组各取几条）；概览不提供跳转入口，两处互不跳转 | `app.js:notifLatest` / `notifKindName` |
| 前端静态资源版本串 | `app.js` / `style.css` / `vue.global.prod.js` 引用带 `?v=YYYYMMDD`，避免浏览器缓存旧 JS 配新模板导致整页白屏 | `frontend/index.html` |
| 通知要点高亮 | 从消息正文抽取重点信息并着色：异常原因（红）、订单号（蓝）、风险系数（橙）；风险类消息的原因标注为「风险原因」 | `app.js:notifHighlights` |
| 学生端隐藏自动审批 | 学生不能推进配送节点，AI 助手的自动审批开关对学生角色直接不渲染，避免误解 | `index.html` 的 `chat-options` |
| 多门与站点回归 | 3 条（就近选门 / 门集合含北门西北门 / 按门分组且带 stops） | `tests/test_dispatch_gates.py` |
| 关键节点缺证 | 校外交接 / 到寝交接已发生但无照片 → 每个缺证节点 +50 风险并定向通知管理员（不阻断流程、持久化查重、补拍后消除） | `risk_service.missing_proof_nodes` / `risk_monitor_service` |
| 寝室号不符分级 | 读到但与订单不符 +70（到寝节点不符直接 100）；疑似 OCR 误读（缺位/多位且编辑距离近）转人工不判错；提取时过滤订单号与手机号 | `image_audit.judge_room_mismatch` / `risk_service.photo_risk_weight` |
| 取证与风险回归 | 6 条（缺识别证与通知去重 / 补拍消除 / 号码提取 / 编辑距离 / 不符分级 / 权重分级） | `tests/test_evidence_risk.py` |
| 颜色熵区分度 | 噪声 14.6 vs 正常 1.3（> 10 倍） | 实测样本 |
| 异常状态机 | 5 态 | pending → investigating → located → compensated → resolved |
| 异常类型 | 2 类 | lost / not_delivered |

---

## 9. 代码结构索引（3.0 相关）

```
campus_delivery/
├── app/
│   ├── agents/                          ← ★ 3.0 智能体层
│   │   ├── graph.py                     Supervisor 图 + 三级降级路由
│   │   ├── llm.py                       MiniMax → LangChain ChatModel 工厂
│   │   ├── context.py                   contextvars 传递 db session / 登录身份
│   │   ├── prompts.py                   system prompt 集中管理
│   │   ├── text_utils.py                <think> 剥离 + JSON 提取
│   │   ├── agents/anomaly_agent.py      异常应急 ReAct 子 Agent
│   │   ├── agents/ops_agent.py          运营分析 ReAct 子 Agent（出结构化表格）
│   │   └── tools/
│   │       ├── anomaly_tools.py         query_order_log / report_anomaly / list_my_anomalies
│   │       ├── notification_tools.py    send_notification
│   │       └── ops_tools.py             ask_ops_metrics（仅管理员）
│   ├── routers/
│   │   ├── assistant.py                 ★ 3.0 新增：/api/assistant/chat
│   │   └── ops.py                       ★ 3.0 新增：/api/ops/ask、/api/ops/raw
│   ├── auth_deps.py                     ★ 统一鉴权依赖 require_role
│   ├── services/                        15 个业务服务（含运营语义层/查询/只读闸门）
│   ├── models.py                        12 张表（3.0 未新增）
│   ├── security.py                      HMAC token
│   ├── config.py                        环境变量配置
│   ├── redis_client.py                  DCS Redis + 进程内降级
│   └── main.py                          应用装配 + /api/meta
├── frontend/                            Vue3 单页（13 Tab，AI 助手内嵌表格）
├── tests/
│   ├── test_agents_graph.py             35 项
│   ├── test_ops_agent.py                8 项
│   ├── test_ops_semantic.py             10 项
│   ├── test_ops_sql_guard.py            39 项
│   ├── test_ops_query_service.py        9 项
│   ├── test_ops_intent_guard.py         10 项
│   ├── test_ops_router.py               8 项
│   ├── test_ops_auth.py                 7 项
│   ├── test_assistant_sessions.py       13 项
│   └── test_api.py                       16 项
├── tools/
│   ├── selfcheck.py                     五道闸门自检（语法/路由基线/表/敏感信息/SQL）
│   ├── project_baseline.json            路由与表清单基线
│   └── mcp_db/                          零依赖只读数据库 MCP（4 个工具）
├── scripts/
│   ├── provision.py                     华为云 RDS/DCS 一键开通
│   └── align_schema.py                  表结构对齐（create_all 不补列）
├── AGENTS.md                            工程上下文与变更纪律
├── .codeartsdoer/skills/                三个可复用 Skill（语义层/闸门/鉴权审计）
├── docs/design.md                       2.0 设计文档（历史版本）
└── docs/design-3.0.md                   本文档
```

---

---

## 9.5 楼道空间数据与三维孪生（3.9B 方案 → 3.11 落地）

> 详细方案见 `docs/设计_3.9B_楼道空间数据与三维投影视图.md`。本节记录方案的结论摘要与**实际落地后的技术选型修正**。

### 9.5.1 定位为什么要在末端换手段

外卖到寝室的最后几十米，**GPS 是失效的**——误差 5～15 米，而「3 栋 4 单元 502」这种信息 GPS 给不了，
**空间数据能给**。因此定位分层处理：

| 阶段 | 跨度 | 手段 | 精度要求 |
|---|---|---|---|
| 校外 → 校门 | 数百米～数公里 | 车端 GNSS/北斗模块 | 低（3–10 米足够） |
| 校门 → 楼下站点 | 数十米～数百米 | 高德 Web 服务 + 车端连续上报 | 中 |
| **楼下站点 → 寝室** | **数十米** | **楼栋 + 楼层 + 寝室（三级空间定位）** | **楼层级 + 房间号** |

### 9.5.2 空间数据的实测来源

成都工业学院致远居 6 栋为 **E 字型、3 条楼道**（1–5 栋为 U 字型 2 条楼道，见[学院论坛资料](http://www.ceczyz.com/forum.php?mod=viewthread&action=printable&tid=3352)）；
现场实拍消防疏散图 4 张（含人工标注），确认了三条规律：

1. **同一条楼道内，奇数寝室在左、偶数在右**（三个楼道一致）；
2. **房间号 = 楼栋 + 楼层 + 序号**（6 栋 5 层为 65xx；「温馨提示」公告中的自习室号 6383/6483/6583 印证了 `6+层+序号` 的编码规则）；
3. **同一层内房间号沿楼道连续，但跨楼道会跳回**，且**功能房（洗衣房等）占用号位形成空洞**。

> **由此得出一个关键设计结论**：奇偶分布规律跨层一致，但**每层的「号段 → 位置」映射不同**，
> 因此**不能靠公式推算，必须逐层存一份映射**。这正是新增两张表而非加字段的原因。

### 9.5.3 三维孪生的技术选型（方案结论已被实现修正）

**原方案结论**：采用 SVG + CSS 3D 变换的等轴测「楼层爆炸视图」，不引入 Three.js 等三维引擎。理由是项目技术栈为 Vue3 CDN 免构建 + 传统 CSS，引入构建类依赖违反 R4/R6。

**实际落地（3.11）改用 Three.js r147 单文件页**（`frontend/space_twin.html`，本地 UMD + CDN 降级）：

| 维度 | 原方案（SVG + CSS 3D） | 实际实现（Three.js） | 原因 |
|---|---|---|---|
| 依赖引入 | 零新增依赖 | 新增一个本地托管的 `three.min.js`（594KB，MIT） | Three.js 提供 UMD 单文件，**不引入构建链**，与 R4/R6 不冲突——原判断「引入三维引擎即违反免构建约束」不成立 |
| 楼层表达 | 2D 矢量路径堆叠 | 真实 3D 体块 + 材质 + 光照 | 站点人员需要的是「这间房在走廊哪一侧」的直观空间感，等轴测 SVG 的平面化表达不够 |
| 阳台/楼梯 | 需手工画符号 | 体块 + 栏杆 + 标高可直接建模 | 致远居 6 栋实测布局含阳台（占 2 格）与楼梯（占 1 格），三维体块表达更自然 |
| 逐间高亮 | SVG path 支持 | 换材质 + 线框笼（`applyMultiHighlight`） | 两者都可实现，但三维高亮的层次感更强 |

**布局模型（由实地勘测反推并验证）**：

- 每列统一 **15 格模数**（15 × 1.8667 = 28.0m）；
- **楼梯占 1 格**（C1 右列、C2 左列、C3 左列），**阳台占 2 格且统一在第 7–8 格**（楼中段 z 13.87~17.6）；
- 三列房间数：C1 左 13 + 阳台、C1 右 14、C2 左 14、C2 右 13 + 阳台、C3 左 14、C3 右 13 + 阳台 = **81 间**；
- 交叉验证全部吻合：6513↔6516、6525↔6528、6541↔6542、6568↔6567。

**待送批量高亮**（3.11 新增）：站点人员一次送一筐，`GET /api/orders/pending-rooms?building=` 返回该楼待送寝室，前端逐间换高亮材质 + 线框笼，楼层按钮显示该层待送数，侧栏汇总卡显示总数与分布；每 5 秒轮询，清单无变化不重建（避免闪烁），订单推进到寝后对应高亮自动消失。

### 9.5.4 边界（必须如实说明）

- 疏散图是**消防疏散用途的示意图，不是施工图**——只能表达空间关系，不能表达尺寸、门窗、卫生间进深；
- 现仅完成**致远居 6 栋**建模（5F 共 81 间），**4F 与其余楼栋未做**；其余楼栋进入室内图会提示「该楼栋模型尚未建立」；
- 人工标注可能出错，因此每层带 `verified` 标记，**未校对楼层只展示不参与配送决策**；
- 其他楼栋为 U 字型（2 楼道），**不得把 6 栋的形状硬编码**；
- 三维页为**独立单文件页**，不接入 Vue 主 SPA 的状态体系，通过 URL 参数（`?building=&floor=&rooms=`）与主应用联动。

## 10. 已知边界与演进方向

本节如实列出 3.0 尚未实现或有限制的部分，供评审与后续迭代参考。

### 10.1 已实现但有明确限制

| 项 | 现状 | 影响 | 后续动作 |
|---|---|---|---|
| **关键节点照片必传（4.0 已落地）** | `PHOTO_REQUIRED_NODES` 已真正接线：推进到校外交接 / 到寝交付时未带照片直接 400 拒绝；照片随状态一起提交并挂到新节点 | **阻断式准入**：现场网络不可用时骑手在地下室交不了单，只能事后补录 | 保持阻断（这是取证完整性的底线）；补录入口已开放在「照片审核」页 |
| **异常工单的定级与 SLA 依赖人工触发** | SLA 计时从工单生成开始，但**没有后台定时巡检**——超时状态需管理员打开页面时才被看到 | 超时工单不会主动推送提醒 | 已加入 `sla_due_at` 与卡片倒计时；定时巡检见「下一期候选方向」 |
| **仅致远居 6 栋建有三维模型** | 其余楼栋进入室内图会提示「该楼栋模型尚未建立」；5F 已按疏散图矢量化，4F 与其余楼层尚未建模 | 站点人员在未建模楼栋无法用三维图找寝室 | 按楼栋逐步补充 `building_floors` / `room_spots` |
| **外卖平台对接仅为契约与 mock（3.13）** | `/api/integration/contract` 输出完整契约；`/api/integration/{platform}/push` 为 mock 实现（签名校验 + 幂等 + 楼栋归一均真实生效） | 真实平台事件尚未接入，订单仍需人工录入 | 已产出契约与 mock，拿到平台开放平台资质与商户授权后替换数据源即可，契约不变 |
| **OCR「未读到」与「读到但不符」未区分（3.9 规划）** | `image_audit.audit_image` 已按 `expected_room in ocr_text` 判定 `has_room`，但 `audit_result` 未保留**实际识别到的号码**；`risk_service.photo_risk_weight` 中「未识别到订单号/寝室号」与「未识别到外卖」同为 +10 | **送错房间（识别到别的寝室号）与拍摄角度不佳（没读到）在风险上等价**，前者实际危害更大却只有 10 分 | 3.9 P0：保留 OCR 实际识别内容，新增 `room_mismatch` 判定，不一致按独立高权重计入；并对疑似 OCR 误读（如 `502` vs `S02`）转人工复核而非直接判错 |
| **实时定位精度单一（3.9 规划）** | 位置数据仅来自浏览器 `navigator.geolocation`（HTTP 环境不可用，见 `frontend/index.html:755`）与前端手动选点；`amap_client` 未接 IP 定位；`vehicle_trips` 无实时位置字段（`route` 仅为静态规划路线） | 运输车在途位置不可见；到寝室阶段 GPS 误差 5～15 米，与「楼栋+楼层+寝室」的精度需求完全不匹配 | 3.9 P1/P2：车端 GNSS 模块上报 + 高德 IP 定位兜底 + **末端改用楼栋/楼层/寝室三级定位**（楼道平面图） |
| **楼道空间数据缺失（3.9B 规划）** | 无楼栋-楼层-寝室结构表，无楼道平面图资源；现仅完成致远居 6 栋 5 层的**现场勘测与人工标注**（4 张疏散图照片，含三个楼道的奇偶分布与号段规则），其余楼层与楼栋未勘测 | 楼下站点人员需人工记忆每层多少单、哪间是哪间；照片无法与空间位置对照；末端定位仍只能靠 GPS，而 GPS 在楼道内误差 5～15 米 | 3.9B T1–T8：新增 `building_floors` / `room_spots` 两表；楼层骨架由疏散图矢量化得到（**存矢量路径而非图片**，以支持逐层渲染与房间高亮）；每层带 `verified` 标记，**未人工校对的楼层只展示、不参与配送决策**；末端定位改「楼栋+楼层+寝室」三级，室内 GPS 失效时以空间数据替代 |
| **业务子 Agent 数量** | 已有 `anomaly_agent` 与 `ops_agent` 两个真实业务子 Agent；`supervisor` 与 `finalize` 是编排节点 | 订单分拣、路径规划仍是确定性算法 + 前端按钮调用，未接入自然语言入口 | 新增分拣/调度 Agent 时沿用现有 tools + context 模式 |
| **运营统计覆盖面** | 只支持 5 类指标；范围外问题明确拒答并给出可问方向，不接 LLM 自由生成 SQL | 管理员问超出 5 类的问题时需要换一种问法或联系管理员 | 按需扩充 `QUESTION_PATTERNS`；LLM 兜底作为下一步评估项 |
| **checkpoint 持久化** | `MemorySaver`，进程内多轮记忆，**重启即丢** | 服务器重启后对话上下文不保留 | 换 `langgraph.checkpoint.redis.RedisSaver`（DCS），无需改表 |
| **OCR 校验** | 由 `HW_OCR_ENABLED` 控制，**可选挂载**；缺单号/寝室号已改为待复核（pending），不再拒收 | 未启用时文字项为 unverified，不加风险分 | 生产开启并做好超时与降级监控 |
| **图片内容理解** | 由 `VISION_ENABLED` 控制；主 MiniMax-M3.1-Flash 多模态（实测可用）、备本地 moondream（实测可用） | 均未配置或失败时 `has_food` 为 unverified，不伪造识别结果、不加风险分 | 真实外卖照片的识别准确率需用真实样本验收 |
| **高德 Key** | 未配置时降级为 haversine 直线距离 | 路线不再是真实路网，路线图上会出现直线段 | 生产配置 `AMAP_KEY` |
| **通知渠道** | `app_push` 为主要通道，落库 + Redis 推送；短信/站内为枚举预留 | 未真正对接短信网关 | 需要时再接 |
| **通知可见性** | 按「收件人定向 + 角色广播 + 订单归属」三重判定，学生屏蔽照片审核类消息 | 历史数据 `event_type` 为 `system`，不参与业务维度过滤，等价于普通系统消息 | 需要更细维度时扩展 `NOTIFICATION_EVENTS` 取值 |
| **邮箱验证码** | SMTP 直连 QQ 邮箱 | 依赖单账号配额 | 生产建议换邮件服务 |
| **API 测试运行环境** | `test_api.py` 依赖 `starlette.TestClient`，需本地 socket 支持 | 禁用本地 socket 的环境中 16 项无法启动 TestClient（`WinError 10051`） | CI 与开发机放开本地回环端口即可，与业务代码无关 |

### 10.2 版本状态

- 代码已提交 Git 并推送至公开仓库（`yyxz0611/campus_delivery`，`main` 分支）。基线提交 `28939e3` 之后历次增量：
  `9f0d307`（3.0 智能体层）→ `0ed8b6d`（AI 助手入口）→ `c325e0b`（3.0 设计文档）→ `ab1062c`（3.2 照片三态审核）→
  `c066319`（3.4/3.6/3.7 鉴权收口与多门路线）→ `8d44f18`（3.3/3.8 前端增强）→ `72830e9`（3.8 文档同步）→
  `fd2bc60` / `f160339`（自动填充污染修复）→ **本次提交（3.10–4.0 订单管理 / 三维孪生 / 异常闭环 / 照片强制 / 平台契约）**；
- 工作区临时文件（`campus_delivery.db`、`.env`、`output/` 交付包、`samples/` 参考位图、`_pb_build/` 构建脚本、前端备份文件）已由 `.gitignore` 排除，未进入版本库；
- `.env` **从不入库**，仓库内只有可公开的 `.env.example`。

### 10.3 下一期候选方向

1. **异常工单 SLA 定时巡检**：后台任务按 `sla_due_at` 扫描超时工单并定向提醒管理员（当前只在前端倒计时展示）；
2. **更多楼栋三维建模**：把 `building_floors` / `room_spots` 扩到 4F 与其余楼栋，解除「只有 6 栋可用」的限制；
3. **外卖平台真实接入**：拿到开放平台资质后替换 mock 数据源，契约不动；
4. **分拣与调度 Agent**：让「批量导入后自动装箱排线」可以用自然语言触发，但算法仍走 `dispatch_service`；
5. **多轮对话持久化**：接 DCS Redis 后支持跨设备继续会话；
6. **订单 Agent**：只读解释型 Agent，回答「我的订单到哪了」，复用 `query_order_log`；
7. **A/B 与灰度**：Supervisor 路由策略可插拔，便于对比关键词兜底与模型路由的准确率。

---

## 附录 A：接口清单速查

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/login` | 登录并签发 token |
| POST | `/api/auth/register` | 注册 |
| POST | `/api/auth/send-code` | 发送邮箱验证码 |
| POST | `/api/auth/change-password` | 修改某角色密码 |
| POST | `/api/auth/update-profile` | 更新资料 |
| POST | `/api/auth/reset-password` | 重置密码 |
| DELETE | `/api/auth/account` | 注销账号 |
| POST | `/api/orders` | 新建订单 |
| POST | `/api/orders/batch` | 批量导入 |
| GET | `/api/orders` | 订单列表（按角色过滤） |
| GET | `/api/orders/{id}` | 订单详情 |
| PATCH | `/api/orders/{id}/status` | 状态流转（自动生成轨迹节点） |
| GET | `/api/tracking/{order_id}` | 订单轨迹 |
| POST | `/api/tracking/nodes` | 手工补录轨迹节点 |
| GET | `/api/tracking/log/{order_no}` | 订单完整日志 |
| POST | `/api/photos/upload` | 上传照片并审核 |
| GET | `/api/photos/{id}` | 照片与审核结果 |
| POST | `/api/anomalies` | 上报异常 |
| GET | `/api/anomalies` | 异常列表 |
| GET | `/api/anomalies/{id}/contacts` | 关联骑手/学生联系方式 |
| POST | `/api/anomalies/{id}/locate` | 定位异常环节 |
| POST | `/api/anomalies/{id}/handle` | 追加处理留痕 |
| POST | `/api/anomalies/{id}/compensate` | 手动触发补偿 |
| POST | `/api/anomalies/{id}/resolve` | 闭环解决 |
| POST | `/api/anomalies/check-timeouts` | 超时扫描（触发自动补偿） |
| POST | `/api/dispatch/plan` | 生成并持久化调度方案 |
| GET | `/api/dispatch/plan` | 预览调度方案 |
| GET | `/api/dispatch/trips` | 最近车次 |
| GET | `/api/dispatch/staff` | 最近人力分配 |
| POST | `/api/notifications/subscribe` | 订阅通知 |
| GET | `/api/notifications/subscriptions` | 订阅列表 |
| GET | `/api/notifications/history` | 可见通知历史（按身份过滤；3.4 起需登录） |
| **GET** | **`/api/notifications/unread-count`** | **★ 3.2：当前用户全量未读数（不受 history limit 截断）** |
| POST | `/api/notifications/{id}/read` | 标记已读 |
| POST | `/api/notifications/read-all` | 全部已读 |
| DELETE | `/api/notifications/{id}` | 删除（仅自己可见状态） |
| POST | `/api/notifications/test` | 测试推送 |
| GET | `/api/admin/users` | 人员列表 |
| GET | `/api/admin/users/{id}` | 人员详情 |
| POST | `/api/admin/users/{id}/reset-password` | 重置密码 |
| DELETE | `/api/admin/users/{id}/credentials/{role}` | 解绑角色 |
| DELETE | `/api/admin/users/{id}` | 删除人员 |
| GET | `/api/admin/users/{id}/orders` | 人员关联订单 |
| GET | `/api/balance/transactions` | 余额流水 |
| POST | `/api/balance/recharge` | 充值（管理员） |
| **POST** | **`/api/assistant/chat`** | **★ 3.0：AI 助手对话** |
| **POST** | **`/api/ops/ask`** | **★ 3.0：自然语言取运营统计（仅管理员）** |
| **POST** | **`/api/ops/raw`** | **★ 3.0：只读 SQL 调试入口，经闸门校验（仅管理员）** |
| **GET** | **`/api/orders/directory`** | **★ 3.10：录单补全目录（楼栋 + 人员），供手动录入时联动提示** |
| **GET** | **`/api/orders/pending-rooms`** | **★ 3.11：本楼待送寝室清单（站点人员仅限自己负责的楼栋），供三维图批量高亮** |
| **GET** | **`/api/tracking/{order_id}/pings`** | **★ 3.10：位置心跳序列（每 5 秒一条）** |
| **GET** | **`/api/spaces/buildings`** | **★ 3.9：楼栋列表（已建模者带 `verified` 闸门）** |
| **GET** | **`/api/spaces/floors`** | **★ 3.9：某楼栋的楼层骨架** |
| **GET** | **`/api/spaces/rooms`** | **★ 3.9：某楼层的寝室点位** |
| **GET** | **`/api/spaces/lookup`** | **★ 3.9：楼栋 / 楼层 / 寝室三级反查** |
| **GET** | **`/api/spaces/floor-from-room`** | **★ 3.9：由寝室号反查楼层** |
| **GET** | **`/api/spaces/tasks`** | **★ 3.9：某楼栋某层的待送任务清单** |
| **GET** | **`/api/chats/contacts`** | **★ 3.9：私聊联系人（按订单关联筛选，管理员置顶）** |
| **POST** | **`/api/chats/threads`** | **★ 3.9：开启或复用会话** |
| **GET** | **`/api/chats/threads/{id}/messages`** | **★ 3.9：会话消息** |
| **POST** | **`/api/chats/threads/{id}/messages`** | **★ 3.9：发送消息** |
| **DELETE** | **`/api/chats/contacts/{peer_id}`** | **★ 3.9：移除联系人（隐藏而非拉黑）** |
| **POST** | **`/api/chats/contacts/{peer_id}/restore`** | **★ 3.9：恢复联系人** |
| **POST** | **`/api/feedback`** | **★ 3.12：提交反馈报修（平台系统问题）** |
| **GET** | **`/api/feedback`** | **★ 3.12：反馈列表** |
| **PATCH** | **`/api/feedback/{id}`** | **★ 3.12：处理反馈（仅管理员）** |
| **GET** | **`/api/anomalies/{id}/case`** | **★ 3.12：工单视图（阶段 / 门槛 / SLA / 定责 / 证据链）** |
| **POST** | **`/api/anomalies/{id}/advance`** | **★ 3.12：推进工单到下一阶段（门槛不满足返回具体原因）** |
| **GET** | **`/api/anomalies/{id}/settle_parties`** | **★ 3.12：结算可选对象（补偿 / 责任）** |
| **POST** | **`/api/anomalies/{id}/settle`** | **★ 3.12：协商结算（幂等，一罚一补，三方通知）** |
| **GET** | **`/api/anomalies/archived`** | **★ 3.12：归档库（按分类筛选 + 关键词搜索）** |
| **GET** | **`/api/anomalies/archive_categories`** | **★ 3.12：归档库分类统计（按定责 / 按类型）** |
| **POST** | **`/api/anomalies/{id}/archive`** | **★ 3.12：归档完结卷宗** |
| **POST** | **`/api/anomalies/{id}/unarchive`** | **★ 3.12：从归档库取回工作台** |
| **GET** | **`/api/integration/contract`** | **★ 3.13：外卖平台对接契约（字段映射 / 事件 / 签名 / 前置条件）** |
| **POST** | **`/api/integration/{platform}/push`** | **★ 3.13：平台事件接收（HMAC 签名校验 + 幂等 + 楼栋归一）** |
| **GET** | **`/api/integration/logs`** | **★ 3.13：平台推送记录（仅管理员）** |
| GET | `/api/meta` | 云服务与运行状态 |
| GET | `/health` | 健康检查 |
| GET | `/space-twin` | 致远居 6 栋三维数字孪生页 |

## 附录 B：Agent 工具契约

| 工具 | 参数 | 返回 | 前置条件 |
|---|---|---|---|
| `query_order_log` | `order_no: str` | JSON：订单 + 轨迹节点 + 异常记录 | 订单存在且当前身份有权 |
| `report_anomaly` | `order_no: str`, `anomaly_type: str`（`lost` / `not_delivered` / `other`）, `description: str = ""` | JSON：异常 id / 状态 | 订单存在且有权；建议先调 `query_order_log`；选 `other` 须在描述中写清具体情况 |
| `list_my_anomalies` | 无 | JSON 数组：本人上报的异常 | 已登录 |
| `get_anomaly_case` | `anomaly_id: int` | JSON：阶段 / 下一阶段与门槛 / SLA 剩余 / 定责 / 证据链 | 已登录且有权查看该工单 |
| `advance_anomaly_case` | `anomaly_id: int`, `to_stage: str`, `verify_conclusion: str = ""`, `attribution: str = ""`, `close_summary: str = ""` | JSON：`ok` / 当前阶段 / 下一阶段 / 门槛是否满足 | 仅管理员；阶段只能逐级推进；门槛不满足时如实返回原因（不得假装已推进） |
| `send_notification` | `target: str`, `title: str`, `content: str`, `order_no: str = ""` | JSON：通知 id / 目标 / 是否发送 | 目标合法；定向用户仅 admin；`order_no` 需有权 |
| `ask_ops_metrics` | `question: str` | JSON：`summary` / `intent` / `columns` / `column_labels` / `rows` / `overview`；失败返回 `error` | 当前身份必须是 admin；问题命中 5 类指标之一 |
| `list_high_risk_orders` | 无 | JSON：高风险订单数 + 每单订单号/风险分/原因 | 当前身份必须是 admin |
| `scan_risk_and_alert` | 无 | JSON：扫描数 / 高风险数 / 新提醒数 / 高风险清单 | 当前身份必须是 admin；预警走持久化查重，不由 LLM 决定 |
| `get_order_tracking` | `order_no: str` | JSON：订单 + 轨迹节点（含照片地址/审核结论）+ 异常记录 | 按订单权限模型 |
| `advance_order_status` | `order_no: str`, `note: str = ""` | JSON：`requires_confirmation`（未开自动审批）或 `executed` + 新状态 | 骑手本人订单 / admin；自动审批开启才真正推进 |
| `add_tracking_note` | `order_no: str`, `node_type: str`, `note: str` | JSON：是否更新 + 节点 + 备注 | 骑手本人订单 / admin |
| `get_node_photos` | `order_no: str` | JSON：照片数 + 每张照片的图片地址/审核状态 | 按订单权限模型 |

---

> 文档版本 v3.9（2026-12-02）　编制依据：`campus_delivery` 工作区代码实测统计　关联仓库：`https://github.com/yyxz0611/campus_delivery`