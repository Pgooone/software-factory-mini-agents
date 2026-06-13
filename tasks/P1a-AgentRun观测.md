# P1a·AgentRun 观测（细化 v1 · 待评审）

> 本文是 P1a 的**开工前细化**（项目铁律：先细化、评审通过再编码）。
> 来源：P1 冻结基线拆分（见 [P1-Planner与观测台.md](./P1-Planner与观测台.md) 文末「P1a/P1b 拆分说明」）。
> 本细化由 agent team 源码调研产出，落点均以 `重构后/` 实际源码 **file:行** 为依据（禁猜 API）。
> **评审通过前不开工编码。**

## 状态
- [x] 细化评审通过（2026-06-13 用户拍板：D1 轮询 / D3 降级 / WBS⑦ 含前端，全部采纳推荐）
- [x] **✅ 实现完成并验证**（后端 13 测试绿含 AgentRun 记录完整性 + 前端 typecheck/lint 绿；material 主入口与 handle/pi-WS 双路径均埋点；五区 layout 零改动、P0 零回归）
- 前置依赖：P0 完成（✅ 已完成）
- 阻塞下游：P1b（Planner / 四档自治）、P2+

---

## 0. 核心设计决策（评审重点）

### D1. SSE 实时 vs REST 轮询 —— P1a 推荐「后端发事件 + 前端 REST 轮询」
- 调研发现：`core/events.py:19-27` 的 `EVENTS` 白名单**不参与运行时校验**（纯文档约定，全仓无 import 过滤）；真正决定前端能否收到的是前端 `useSseStream.ts:15-23` 的 `EVENTS` 数组 + `route()` switch。
- **通道维度不匹配**：前端 EventSource 只订阅 `/sessions/{sid}/stream`（`useSseStream.ts:37`），而 AgentRun 是 project（pid）维度——前端当前收不到 pid 通道事件。
- **推荐**：后端照冻结基线 WBS⑤ 发 `agentrun.*` 事件（白名单 + publish，为 P6 实时看板铺路）；**前端 P1a 用 REST + TanStack Query 轮询消费**，不改 `useSseStream` 通道。SSE 实时消费推迟到 P6（五区看板）。
- 理由：P1a 是「先观测、低风险」，REST 轮询足以支撑观测台 DoD；跨栈通道改造属 P6。

### D2. 双执行路径都要记录
- material/requirement 有两条执行路径：① `state_machine.py handle()`（默认）；② pi-WS `_run_orchestrator`（`messages.py:318-355`，provider=pi）。**两条都要挂载 AgentRun，否则 pi 模式漏记**（最大坑）。

### D3. 字段降级（P1a 不强求全字段）
- `toolCalls`：唯一来源是 `tool.call` SSE 事件，当前未被任何对象收集 → **P1a 留空 `[]`**，真实收集留 P1b。
- `promptSnapshot`：handle 层只能拿到 active prompt 覆盖值（`prompt_ctx`），真实拼接 system 在 `llm.py` 各 provider 内部 → P1a 存近似快照，真实快照留 P1b。
- `autonomyLevel`：P1a 不引入四档（属 P1b），存 HITL 档位占位或默认 `"semi"`。
- `stage`：**零映射**——material/requirement 前后端同名 key（`stages.ts:31`、`gates.py:9` STAGE_FLOW 同名、`Artifact.stage`/`Task.stage` 同值）。intent→stage 仅一处换算：`parse_material→material`，`ord|crd|prd|gen→requirement`。

---

## 1. 范围与不做项
- **做**：AgentRun 一等实体 + 记录 material/requirement 两阶段执行（双路径）+ `agentrun.*` 事件（后端发）+ 前端只读观测台（列表 + 详情抽屉 + 只读时间线，REST 轮询）。
- **不做（留 P1b/P6）**：Planner、TaskGraph、AutonomyPolicy 实体与四档自治、暂停/改输入/重跑、toolCalls 真实收集、真实 system prompt 快照、前端 SSE 实时消费（P6）、五区栅格改造（P6）、edit/chat intent 记录（非「产出工件」型执行）。

## 2. 任务分解（WBS · 可勾选）
- [x] ① 后端 `AgentRun` ORM 实体（`entities.py`）+ `models/__init__.py` 登记
- [x] ② `services/agent_run.py`：`record_agent_run` async 上下文管理器（仿 `core/observability.py:12 span`）
- [x] ③ `state_machine.py handle()` material/requirement 分支挂载记录；`_save_material`(:400)/`_save_requirement`(:532) 改为返回 art.id
- [x] ④ `messages.py` pi-WS `generate` 分支(:318-355) 补记（双路径）
- [x] ⑤ `agentrun.created/updated` 事件：`events.py` 白名单 + `publish`（pid 通道，仿 `tasks.py:112`）
- [x] ⑥ `api/v1/agent_runs.py`：GET 列表 + 详情（手写 `_dto` camelCase）+ `__init__.py` 挂载
- [x] ⑦ 前端：`lib/api.ts`(+只读方法) + `stores/agentRun.ts` + `app/p/[pid]/runs/page.tsx` + `components/run/RunDetailDrawer.tsx`+`RunTimeline.tsx` + `components/shell/L2Stages.tsx`(+入口)
- [x] ⑧ 测试 + 端到端冒烟

## 3. 涉及代码模块 / 文件清单
- **后端新增**：`models/entities.py`(AgentRun)、`services/agent_run.py`、`api/v1/agent_runs.py`
- **后端修改**：`agents/orchestrator/state_machine.py`(handle 挂载 + `_save_*` 返 id)、`api/v1/messages.py`(pi-WS 补记)、`core/events.py`(白名单)、`api/v1/__init__.py`(挂载)、`models/__init__.py`(登记)
- **前端新增**：`stores/agentRun.ts`、`app/p/[pid]/runs/page.tsx`、`components/run/RunDetailDrawer.tsx`、`components/run/RunTimeline.tsx`
- **前端修改**：`lib/api.ts`(+GET 方法)、`components/shell/L2Stages.tsx`(:171 tools 数组 +入口)
- **参照不改**：`core/observability.py`(span 范式)、`delegate/service.py`(DelegateAudit running/succeeded/latency 范式)、`components/chat/ToolCallCard.tsx`(时间线节点)、`stores/task.ts`(Query+SSE 双轨)、`app/p/[pid]/tasks/page.tsx`(列表范式)

## 4. 接口契约变更
- **新增 SSE**（2）：`agentrun.created`（`{run_id,project_id,agent,stage,status:"running",started_at}`）/ `agentrun.updated`（`{run_id,status,ended_at?,error?}`）。白名单扩展点 `core/events.py:19`；按 pid 通道 publish（仿 `tasks.py:112`）。
- **新增 REST**（只读，2）：`GET /projects/{pid}/agent-runs?status=&stage=`（仿 `tasks.py:37`，`paged()`）；`GET /agent-runs/{run_id}`（仿 `tasks.py:67`/`artifacts.py:92`，`ok()`，404 用 `AppError`）。
- **文档同步**：`重构后/CLAUDE.md` 「七事件」→「九事件」（追加 agentrun.*）；`PROGRESS*.md` 登记；母体文档不改；文档库验收基线只追加不改写（冻结铁律）。

## 5. 数据模型变更
- **新表 `agent_run`**（走 `create_all` 自动建，**不登记 `_INCREMENTAL_COLUMNS`**——那只给旧表加列；需在 `models/__init__.py` import+`__all__` 登记以被 metadata 发现）。
- **AgentRun 字段**（严格对齐 `entities.py` 写法，列工具来自 `base.py:23-34`）：

| 列 | 类型 | 可空 | 默认 | 参照 |
|---|---|---|---|---|
| id | String(36) PK | 否 | new_uuid | `PK()` base.py:23 |
| project_id | String(36) FK→project.id | 否 | — | Artifact:64 |
| stage | String | 是 | — | Task.stage:112 |
| agent_role | String | 否 | — | Session.agent:41 |
| input_artifact_ids | JSON | 是 | list | Message.attachments:56 |
| prompt_snapshot | Text | 是 | None | ArtifactVersion.content:100 |
| tool_calls | JSON | 是 | list | Message.attachments:56 |
| output_artifact_id | String(36) 软引用 | 是 | None | UploadedFile.parsed_artifact_id:90 |
| status | String | 否 | "pending" | DelegateAudit.status:184 |
| autonomy_level | String | 否 | "semi" | Project.hitl_mode:27 |
| timing | JSON dict | 是 | None | StageGate.report:199 |
| created_at/updated_at | — | — | created()/updated() | Task:117-118 |

- 索引：`Index("idx_agent_run_proj","project_id","stage","created_at")`（仿 Notification:210）。
- **output_artifact_id 用软引用非 FK**（先落库 running 时 output 为空，且失败不应被工件级联删）。**无 pydantic Read 类**（仓库惯例，输出靠路由 `_dto`）。

## 6. 验收标准 / DoD（可勾选）
- [x] material/requirement 两阶段（**含 pi-WS 路径**）每次执行生成可查 AgentRun（完整输入→输出数据流；toolCalls/prompt 允许降级空）
- [x] GET 列表/详情端点返回正确，信封 `{data,meta}` + 分页
- [x] `agentrun.created/updated` 发出 + 入白名单 + 文档更新
- [x] 前端 L2 出现 AgentRun 入口 → `/p/[pid]/runs` 列表 → 详情抽屉只读时间线（输入→prompt→工具→输出）
- [x] 前端轮询刷新运行态；**无任何写按钮**
- [x] core/coding/stub 端到端可复现；`npm run typecheck`+`lint` 绿；**五区 layout 零改动**；后端现有测试零回归

## 7. 测试与验证方法（可勾选）
- [x] AgentRun 记录完整性测试（material/requirement 各一次执行落库字段正确）
- [x] 双路径覆盖（handle + pi-WS 都生成 AgentRun）
- [x] `agent_runs` 端点契约测试（列表分页 + 详情 404）
- [x] 前端观测台列表/详情交互冒烟 + typecheck/lint
- [x] 回归：`backend/tests/test_integration.py` 不退化

## 8. 风险与回滚方案
- **双路径漏记（最大坑）**：handle + pi-WS 都要挂；`handle()` 是 async generator，记录 end 须在 generator 耗尽后（上下文管理器包整个分支体含 yield）；cancelled（`messages.py:381` 提前 return）补记 status=cancelled。
- **stub 路径 prompt/toolCalls 恒空**：CI/本地默认 stub，这两字段会一直空，可视化容忍空值。
- **记录失败不得阻断主流程**：`record_agent_run` 包 try 容错，AgentRun 是旁路观测，不动主执行逻辑。
- **五区栅格**：P1a 绝不动 `app/p/[pid]/layout.tsx`，走独立二级路由 `/p/[pid]/runs` + Radix Dialog 浮层（看板化属 P6）。
- 回滚：观测旁路，整体可摘除不影响 P0 功能。

## 9. 依赖
- P0 完成（✅）；后端 FastAPI/SQLAlchemy/Pydantic；前端 Next.js/Zustand/TanStack Query。
- 前端编码依赖后端契约先冻结（事件名 + 端点形状，本细化已给出，评审即冻结）。

## 10. 预估工作量
- **中**（后端实体 + 记录 + 只读端点 + 前端只读观测台；不含 Planner/四档自治/实时 SSE 消费）。

---

## 评审结论（2026-06-13 已拍板定案）
1. **D1 = 采纳**：后端发 `agentrun.*` 事件 + 前端 REST（TanStack Query）轮询消费；SSE 实时消费推 P6。
2. **D3 = 采纳降级**：P1a `toolCalls` 留空、`promptSnapshot` 存近似（active prompt）；真实收集留 P1b。
3. **WBS⑦ = 含前端**：P1a 后端 + 前端观测台都做，端到端可见运行。
→ 细化定稿，开工编码。实现顺序：后端（实体→记录链路→事件→只读端点）→ 前端（列表/详情/时间线，REST 轮询）→ 测试。
