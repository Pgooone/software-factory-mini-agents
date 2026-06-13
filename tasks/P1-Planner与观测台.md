# P1·Planner + 任务图 + 观测台 + 4 档自治度

> 本文件忠实复刻《Phase 细化工作簿》P1 定稿 v1.1 + 进度字段；文末「⚠️ 评审发现与修正」为本轮源码核对后**追加**内容，不改写冻结基线。
> 冻结基线出处：《子页 E·分期重构路线图》Phase 1。
> 细化状态：✅ 已定稿 v1.1 · 2026-06-11（评审通过，待 P0 完成后开工）。

## 状态
- [ ] **本 Phase 整体完成**
- 当前状态：未开始
- 前置依赖：P0 完成（真 Agent 内核可用）
- 阻塞下游：P2–P6 依赖 P1（AgentRun / 自治度 / 观测台 / agentrun.* 事件）

---

## 1. 范围与不做项
- **做项**：
  - ① 新增 Planner Agent，把「当前阶段目标」拆解为动态任务图 TaskGraph；
  - ② 新增 AgentRun 一等实体并全程记录（输入工件 / Prompt 快照 / 工具调用 / 输出工件 / 状态 / 自治档）；
  - ③ 观测台前端最小版：实时列出 AgentRun 及其数据流转，可暂停 / 改输入重跑；
  - ④ AutonomyPolicy 四档（全手动 / 低 / 中 / 高），逐项目·逐阶段·逐 Agent 可配。
- **不做项**：Critic 评审与返工环（P2）、真 Agent 化设计及之后阶段（P3+）、多 Agent 黑板互发消息（P2）。

## 2. 任务分解（WBS · 可勾选）
- [ ] ① 后端定义 `AgentRun` / `TaskGraphNode` / `TaskGraphEdge` / `AutonomyPolicy`（ORM + Pydantic）
- [ ] ② 编排层新增 `PlannerService`：阶段上下文 → TaskGraph（先支持线性 + 单层并行）
- [ ] ③ 把 P0 已真 Agent 化的 material/requirement 执行包装为 AgentRun
- [ ] ④ AutonomyPolicy 解析：决定每个 AgentRun 自动执行 / 暂停等待 / 全手动
- [ ] ⑤ SSE 新增 `agentrun.*` 事件
- [ ] ⑥ 前端观测台：AgentRun 列表 + 详情抽屉 + 暂停/重跑 + 自治度选择器
- [ ] ⑦ 联网 CI 编译 + 端到端冒烟

## 3. 涉及代码模块 / 文件清单
- 后端：`backend/app/entities.py`（新实体）、`app/agents/orchestrator/planner.py`（新增）+ `state_machine.py`（接入）、`app/services/autonomy.py`（新增）、`app/sse`、`app/api/v1/`（agent-run + autonomy 路由）。
- 前端：`frontend/src/stores/agentRun.ts`（新增）、components 观测台、`lib/api.ts`、`lib/autonomy.ts`。

## 4. 接口契约变更
- 新增 `GET /api/v1/projects/{pid}/agent-runs`、`GET /agent-runs/{id}`、`POST /agent-runs/{id}/pause|resume|rerun`、`GET|PUT /projects/{pid}/autonomy-policy`。
- 新增 SSE 事件 `agentrun.created/updated/paused/resumed`（**须把「七类语义事件」铁律显式扩展为新白名单并更新文档**）。

## 5. 数据模型变更
- 新增 `AgentRun`（id/projectId/stage/agentRole/inputArtifactIds/promptSnapshot/toolCalls/outputArtifactId/status/autonomyLevel/timing）、`TaskGraphNode`、`TaskGraphEdge`、`AutonomyPolicy`（scope=project|stage|agent + level）。
- 复用 `Artifact`/`ArtifactVersion`/`RtmNode`/`StageGate`/`HitlDecision`。

## 6. 验收标准 / DoD（可勾选）
- [ ] 给定阶段目标，Planner 产出可执行 TaskGraph 并落库，由 `DagScheduler` 执行
- [ ] 每次 Agent 执行均生成观测台可查的 AgentRun（含完整输入 → 输出数据流）
- [ ] 四档自治度可逐 Agent 生效（高=全自动、全手动=每步等确认）
- [ ] 暂停 / 改输入 / 重跑可用
- [ ] `agentrun.*` 已入白名单 + 文档更新
- [ ] core/coding 双内核与 stub 端到端均可复现

## 7. 测试与验证方法（可勾选）
- [ ] planner 拆图单测
- [ ] autonomy 四档分支单测
- [ ] AgentRun 记录完整性测试
- [ ] SSE 事件契约测试
- [ ] 观测台前端交互冒烟

## 8. 风险与回滚方案
- TaskGraph 复杂度失控 → P1 限定线性 + 单层并行。
- AgentRun 记录膨胀 → 只存快照引用 + 分页。
- 新事件破坏「七类事件」约束 → 显式扩展白名单并更新文档。
- 回滚开关：autonomy 默认「全手动」、Planner 可旁路（沿用 P0 顺序执行）。

## 9. 依赖
- P0 完成（真 Agent 内核可用）；pi-coding-agent 会话/工具循环；FastAPI / SQLAlchemy / Pydantic、Zustand / Next.js。

## 10. 预估工作量
- **大**（后端编排 + 新实体 + 前端观测台并行推进）。

---

## 关键事实更正（源码核对 · 来自工作簿 v1.1，不可遗漏）
1. **已有任务图执行器，勿重造**：`orchestrator/dag.py` 已实现 `DagScheduler`（按 Task.code + 依赖拓扑分层、同层并发）。P1 的 TaskGraphNode/TaskGraphEdge 定位为其**持久化建模层**——落库后转成 deps 喂给 DagScheduler 执行，不要另写执行器。
2. **命名冲突规避**：`orchestrator/policy.py` 已被「重试/超时/升级」(RetryPolicy / EscalateToHitl) 占用。AutonomyPolicy 必须放 `app/services/autonomy.py`，**不得并入 policy.py**。
3. **自治度复用既有 HITL**：现网 HITL 已有 Auto/Semi/Manual。四档＝在此之上扩展并映射：高=Auto、全手动=每步 hitl.request，复用 pending_change/hitl 通道，勿另起。
4. **SSE 七类白名单已确认**：现网恰为 `message.delta / message.end / task.update / artifact.created / hitl.request / stage.gate / tool.call`。新增 `agentrun.*` 必须显式加入 `core/events` 白名单并更新文档。
5. **阶段键不一致须对齐**：`gates.py` 的 STAGE_FLOW 是粗粒度 7 段（`S0/material/requirement/S2_design/S3_dev/S4_test/S5_release`），与前端 13 STAGES 不是同一套。约定：`AgentRun.stage` 存前端 13-stage key，编排门禁仍用 STAGE_FLOW，P1 增加二者映射表，禁止混用。

---

## ⚠️ 评审发现与修正（2026-06-13 源码核对追加 · 不属冻结基线）

> 已核实 `dag.py:42-54`（一把跑完整图、`asyncio.gather` 同层并发、无 checkpoint/挂起）、`gates.py:9,16-17`（STAGE_FLOW 7 段 + 严格邻接 `j==i+1`）。

### R1-1【严重】「复用 DagScheduler」对拓扑成立、对执行语义不成立
- **问题**：`dag.py` 的 `run(pid, deps)` 是**一把跑完整图**——逐层 `asyncio.gather` 并发，**无 checkpoint、无挂起、无中途 HITL 暂停点**。而 P1 的 DoD 明写「暂停 / 改输入 / 重跑」、「全手动=每步等确认」。一整层 `gather` 并发跑，「逐步确认」无处插入；协程内存挂起 ≠ 可持久化、可跨进程恢复、可「改某节点输入重跑」。
- **修正**：把这部分**显式列为新增工作量**（不是「喂 deps」）：
  - [ ] 给 DagScheduler 增加节点级 **checkpoint / 挂起-恢复 / 单步**能力（或在其上包一层可恢复执行器）；
  - [ ] 「全手动」语义改为**单步推进**模型，不与同层 `gather` 并发冲突。

### R1-2【严重】3 档 HITL → 4 档自治度存在机械缺口
- **问题**：现网 Semi 是**单一行为**（非 Auto 即建 pending_change + hitl.request）。高=Auto、全手动=每步 hitl 清楚，但**「低」「中」都落在 Semi 这一个行为上**，无法区分。
- **修正**：[ ] 在 `services/autonomy.py` 定义**逐动作分级**：低＝阶段内自治、仅「阶段跳转 + 敏感工具」审批；中＝护栏内自治、仅「门禁/Critic 报警」介入。这是**新增分级逻辑**，非「复用 HITL」。

### R1-3【严重】Planner 先于 Critic（P2）裸奔，建议拆分 + 前移观测
- **问题**：LLM Planner 动态生成 DAG 是全线最增熵组件，却比能兜住它的质量门（Critic, P2）早一个 Phase。且 P1 一个 Phase 塞了 5 个大件（Planner + TaskGraph + AgentRun + AutonomyPolicy + 前端观测台），其中 AgentRun 观测**与 Planner 解耦、低风险高价值**。
- **修正（建议，需你拍板，见 progress.md 全局风险）**：
  - [ ] 评估拆分 **P1a（AgentRun 记录 + 最小时间线观测，无 Planner）/ P1b（Planner + TaskGraph + 自治度）**；先有观测再上 Planner，便于调试；
  - [ ] 评估把一个**极简 Critic / 校验**前移到 P1b 末尾给 Planner 兜底（与 P2 完整 Critic 不冲突）。

### R1-4【中】明确旧状态机的退役时点
- **问题**：子页 D §1.4 称硬编码状态机「**退役**」，本 Phase 回滚栏又说「Planner **可旁路**、沿用 P0 顺序执行」——**何时真正删旧状态机全文未定**，重演内核 B→A 极力避免的「长期双路径」陷阱。
- **修正**：[ ] 仿内核 A 阶段设一个**显式「删除旧 state_machine 推进逻辑」关卡**（建议挂在 P2 评审-返工闭环稳定之后），写明触发条件与回滚边界。

---

## 📐 P1a / P1b 拆分说明（2026-06-13 采纳 G4/R1-3 · 追加，不改冻结基线）

> 用户 2026-06-13 拍板采纳 R1-3 拆分。本节把上方冻结基线的 WBS/DoD 划归 P1a / P1b 两个子阶段，
> 依赖链 `P0 → P1a → P1b → P2`。**P1a 详细 10 项细化将单独产出并评审，评审通过方可开工编码**（项目铁律）。

### P1a — AgentRun 观测（先做，无 Planner，低风险高价值）
- **核心**：在 P0 现有「顺序执行 material/requirement」之上，把每次 Agent 执行记录为一等实体 AgentRun 并最小可视化；**不引入 Planner / 动态 DAG / 四档自治**。
- **归入 WBS**：①（仅 `AgentRun` 实体，不含 TaskGraphNode/Edge）、③ 包装 material/requirement 执行为 AgentRun、⑤ `agentrun.*` SSE 事件、⑥ 前端观测台（AgentRun 列表 + 详情抽屉 + **只读时间线**）。
- **不做**：Planner、TaskGraph、AutonomyPolicy、暂停/改输入/重跑（依赖执行器 checkpoint，属 P1b）。
- **DoD 子集**：每次 Agent 执行生成可查 AgentRun（完整输入→输出数据流）；`agentrun.*` 入白名单 + 文档更新；core/coding/stub 端到端可复现。

### P1b — Planner + 任务图 + 4 档自治度（依赖 P1a）
- **归入 WBS**：①（`TaskGraphNode`/`TaskGraphEdge`/`AutonomyPolicy` 实体）、② `PlannerService`、④ AutonomyPolicy 解析、⑦ CI。
- **承接评审项**：R1-1（给 `DagScheduler` 增 checkpoint/挂起/单步，支撑暂停/改输入/重跑 + 全手动单步）、R1-2（`services/autonomy.py` 逐动作分级：低/中）、R1-3 后半（评估极简 Critic 前移给 Planner 兜底）。
- **DoD 子集**：Planner 产出可执行 TaskGraph 落库经 `DagScheduler` 执行；四档自治逐 Agent 生效；暂停/改输入/重跑可用。

### 落点提醒（沿用上方关键事实更正）
- AutonomyPolicy → `services/autonomy.py`（勿并入 `policy.py`）。
- TaskGraph 是 `DagScheduler` 的持久化建模层，勿重造执行器。
- `AgentRun.stage` 存 13-stage key，门禁用 STAGE_FLOW 7 段，P1a 即需建映射表。
