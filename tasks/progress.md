# sf-mini 重构总体进度

> 本文件是 sf-mini「确定性流水线引擎 → 多 Agent 协作软件工厂」重构的总进度看板。
> 每个 Phase 的细化内容见同目录 `P0`–`P6` 文件（忠实复刻《Phase 细化工作簿》定稿 + 进度字段 + 评审追加）。
> **维度区分**：Phase（P0–P6）= 重构本系统的**建设阶段**；STAGE（13 阶段）= 系统对外产出的**产品阶段**。两者不同维度。
> 最近更新：2026-06-14（**P2 整体完成**：Critic 评审 + 返工环 + 黑板 A2A，后端全量 pytest 161 绿 + 前端 typecheck/lint 绿；critic_enabled/rework_enabled 默认关零回归。**MVP v1（P0–P2）达成**，下一步 G5 go/no-go 关卡待拍板）。

---

## 快速恢复（新对话 / 接手必读）

- **活动仓库**：`重构后/`（git 仓库；工作空间根 `sf-mini/` 不是 git）。母体只读第一权威：`重构前源代码/software-factory-mini-master/`。
- **当前状态**：**P0 核心完整收尾、真实验证**。`agent-service` 内核 `pi-agent-core → pi-coding-agent` 已做实（`src/kernel/codingSession.ts` 的 `CodingAgentSession`，387 行，实现 `IAgentSession` 全部方法）；coding 内核经**真 DeepSeek 端到端产出规范 CRD**（`CR-` 编号 + 上溯到真实上游 `R-`，G1 结构化断言已补强为 schema+上溯链、连跑稳健通过）；material 阶段（`runStructure`）亦真出字冒烟通过；**全量 26 测试带 key 全绿（0 skip）、tsc 绿、core 默认路径零回归**（`AGENT_KERNEL` 默认 core，coding 可选回落）。
- **下一步**（详见「三、当前焦点」）：**P0/P1a/P1b/P2 均已完成**（P2：Critic 评审 + 返工环 + 黑板 A2A，后端 161 pytest 绿/前端 typecheck·lint 绿/critic_enabled 默认关零回归，详见 [P2-Critic与黑板.md](./P2-Critic与黑板.md) 文末签收）。**MVP v1（P0–P2）已达成 → 下一步 G5 go/no-go 关卡待用户拍板**（是否继续重量级 P3–P6）；B→A 删 core 挂此后（G6）。
- **关键文档**：决策 `doc/决策记录.md`；P0 依据 `doc/P0.0-迁移映射表与spike结论.md` / `doc/P0.0a-整轮结束边界-定案.md` / `doc/P0-内核API实现指南.md` / `doc/P0-主体迁移-实现计划.md`；各 Phase 细化 `tasks/P0`–`P6.md`。
- **如何验证 / 运行**（cwd=`重构后/agent-service`）：
  - 类型检查：`npm run build`；全量测试：`npm test`（26 项，无 key 时 2 个 coding 冒烟 skip）。
  - coding 内核真实出字（需 key，留空 LLM_MODEL 即用内置 deepseek-v4-pro）：`LLM_API_KEY=<deepseek-key> node_modules/.bin/tsx --test src/kernel/coding-kernel.smoke.test.ts`。
- **协作约定**：在 `重构后/` 内演进、**每步一个 commit**、关键节点停下等用户拍板（不擅自越级编码）。

---

## 〇、全局风险与跨 Phase 修正（2026-06-13 评审 · ✅ G1-G9 已全部采纳，详见 [doc/决策记录.md](../doc/决策记录.md)）

> 以下为本轮**源码核对**后发现、跨多个 Phase 的承重点风险。已核实文件：`codingSession.ts:41-46`、`events.py:18-27`、`dag.py:42-54`、`gates.py:9,16-17`、`policy.py:19-30`、`llm.py:79-206`。各 Phase 文件末「⚠️ 评审发现与修正」是其落点。

**致命级（开工前必须先解决）**
- [x] **G1（已采纳·取方案乙）确定性策略**（→ P0 R0-1）：CI 断言从「字节/sha256 相等」改为**结构化断言**（schema + 编号/上溯链完整 + 覆盖率不退化）；脚本化假 Agent 方案甲否决。落地随 P0 实施。
- [x] **G2（已采纳+更正）P0.0 spike 改本地执行**（→ P0 R0-2）：本机可装/运行内核，「无法离线验证」前提作废；spike 仍为开 P0 主体前的强制 GO/NO-GO 关卡。**本轮进行中。**

**严重级（强烈建议纳入）**
- [ ] **G3 「复用」需正名为「扩展」**：DagScheduler 缺 checkpoint/挂起/单步（→ P1 R1-1）；policy 重试 ≠ 反馈式返工（→ P2 R2-1）；3 档 HITL → 4 档自治度缺逐动作分级（→ P1 R1-2）。三处都要在工作簿**显式计入新增工作量**。
- [x] **G4（已采纳·2026-06-13 拍板）重排 + 拆分降风险**：Planner（P1）先于 Critic（P2）裸奔、观测台压到 P6（最难调试的 P2–P5 反而工具最弱）。**已拆 P1a（AgentRun 观测，无 Planner）/ P1b（Planner+自治度）**，最小时间线观测前移（→ P1 R1-3、P6 R6-1）。
- [ ] **G5 设 MVP 与去留关卡**：全线严格线性、P0+P1 做完前无可交付。建议把 **P0–P2 定为 MVP v1**（2 阶段真 Agent + 观测 + 评审返工闭环），P2 后**显式 go/no-go** 再决定是否吃下重量级 P3–P6。AgentRun 数据模型/前端观测台脚手架可与 P0 **并行**起步。

**中 / 轻级**
- [ ] **G6 旧状态机退役时点**（→ P1 R1-4）：D §1.4 说「退役」、P1 又说「可旁路」，何时真删未定。仿内核 A 阶段设显式删除关卡，避免长期双路径。
- [x] **G7 「0.85」语义偷换**（→ P2 R2-2）：RTM 0.85（规则、确定）≠ Critic LLM 评分阈值（未校准、不可复现）。Critic 阈值单独命名、单独校准、与规则门并存。**✅ P2 落地：critic_pass_score 默认 0.7，与 COVERAGE_GATE=0.85 并存独立。**
- [ ] **G8 诚实边界写明**（→ P4 R4-1、P5 R5-1）：可复现性止于 P3；P4 起「出代码/跑单测」CI 仅验契约层；阶段 8/11/12（部署/发布/运维）为薄/模拟实现，「13 阶段全绿」需加注。
- [x] **G9（已落地）文档回补**（→ P0 R0-4）：已将仓库内 `CLAUDE.md` 的「SSE 六事件」回补为**七事件**（补 `tool.call`，对齐 `events.py:18-27`）。

---

## 一、模块完成清单（Phase 级 · 顺序推进）

- [~] **P0 内核迁移** — agent-service `pi-agent-core → pi-coding-agent`：**核心完整完成 + 真实出字验证（26/26 带 key 全绿）**（剩工具/钩子/HITL 真触发冒烟，已记录为可选深化见 [doc/P0-可选深化-待验证项.md](../doc/P0-可选深化-待验证项.md)；B→A 删 core 挂 P2 后）→ [P0-内核迁移.md](./P0-内核迁移.md)
- [x] **P1a AgentRun 观测**（记录 + 最小时间线，无 Planner）— **✅ 完成**（后端实体+双路径埋点+只读端点+13 测试绿；前端观测台 typecheck/lint 绿）→ [P1a-AgentRun观测.md](./P1a-AgentRun观测.md)
- [x] **P1b Planner + 任务图 + 4 档自治度**（依赖 P1a）— **✅ 完成**（WBS ①~⑮，后端 143 pytest 绿 + 前端 typecheck/lint 绿，planner_enabled 默认关零回归）→ [P1b-Planner与自治度.md](./P1b-Planner与自治度.md)
- [x] **P2 Critic 评审 + 返工环 + 黑板 A2A** — **✅ 完成**（①~⑥，后端 161 pytest 绿 + 前端 typecheck/lint 绿，critic_enabled/rework_enabled 默认关零回归；MVP v1 达成）→ [P2-Critic与黑板.md](./P2-Critic与黑板.md)
- [ ] **P3 真 Agent 化阶段 3「设计」** → [P3-设计阶段.md](./P3-设计阶段.md)
- [ ] **P4 真 Agent 化阶段 4-6「开发/审查/单测」** → [P4-开发审查单测.md](./P4-开发审查单测.md)
- [ ] **P5 真 Agent 化阶段 7-13 + 能力进化闭环** → [P5-后置阶段与能力进化.md](./P5-后置阶段与能力进化.md)
- [ ] **P6 协作看板 / 观测台前端** → [P6-协作看板前端.md](./P6-协作看板前端.md)

> ✅ 已采纳的关卡（G1-G9 全部采纳，详见 [doc/决策记录.md](../doc/决策记录.md)）：
> - [x] P0.0 **本地** spike（GO/NO-GO，G2 已更正为本地执行）— 已完成（CONDITIONAL-GO）
> - [ ] MVP v1 = P0–P2，P2 后去留关卡（G5）— **P2 已完成、MVP v1 达成，G5 待用户拍板**
> - [ ] 旧状态机删除关卡（G6，挂 P2 评审-返工闭环稳定之后）

---

## 二、路线总览表

| Phase | 标题 | 状态 | 工作量 | 前置依赖 | 文件 |
|---|---|---|---|---|---|
| P0 | 内核迁移与真 Agent 化 | ✅ 核心完成（剩可选深化） | 中 | 无（起点） | P0-内核迁移.md |
| P1a | AgentRun 观测（记录 + 最小时间线，无 Planner） | ✅ 完成 | 中 | P0 | P1a-AgentRun观测.md |
| P1b | Planner + 任务图 + 4 档自治度 | ✅ 完成 | 大 | P1a | P1b-Planner与自治度.md |
| P2 | Critic 评审 + 返工环 + 黑板 A2A | ✅ 完成 | 大 | P1 | P2-Critic与黑板.md |
| P3 | 设计阶段（STAGE 3） | 未开始 | 中-大 | P1+P2 | P3-设计阶段.md |
| P4 | 开发/审查/单测（STAGE 4-6） | 未开始 | 大 | P1+P2+P3 | P4-开发审查单测.md |
| P5 | 后置阶段（STAGE 7-13）+ 能力进化 | 未开始 | 很大 | P1~P4 | P5-后置阶段与能力进化.md |
| P6 | 协作看板/观测台前端 | 未开始 | 大 | P1~P5 | P6-协作看板前端.md |

依赖链（严格线性）：`P0 → P1a → P1b → P2 → P3 → P4 → P5 → P6`。

---

## 三、当前焦点

**✅ P0.0 本地 spike 已完成（2026-06-13）→ 判定 CONDITIONAL-GO**，见 [doc/P0.0-迁移映射表与spike结论.md](../doc/P0.0-迁移映射表与spike结论.md)。
- 结论：内核具备复现 agent-service 全部对外契约的能力（55 项映射无「缺能力」阻断），但对抗校验抓到 **1 项真阻断**——`agent_end-once` 边界需重新定案。
- **✅ 设计前置① 已完成**（2026-06-13）→ [doc/P0.0a-整轮结束边界-定案.md](./../doc/P0.0a-整轮结束边界-定案.md)：边界定案 = `await session.prompt()`（非 `waitForIdle`/非事件守卫），`turn-boundary.spike.test.ts` 6/6 通过、全量 24 测试 + tsc 构建均绿。
- **✅ P0 主体迁移核心完成**（真实 DeepSeek 端到端验证）（计划见 [doc/P0-主体迁移-实现计划.md](./../doc/P0-主体迁移-实现计划.md)，9 子步骤）：
  - [x] 子步骤① **IAgentSession 接缝**（解耦内核选择，build+测试绿）。
  - [x] **API 调研 + 决策**（ultracode 8-Agent 钉死 7 块 API）→ [doc/P0-内核API实现指南.md](./../doc/P0-内核API实现指南.md)，B1–B5 全部定案。
  - [x] **②–⑧ CodingAgentSession 做实**（`codingSession.ts` 387 行）：构造装配 + 事件映射 + 4 钩子 + before_agent_start 提示词覆写 + run·post 方法 + 技能·中断。离线构造冒烟 READY_OK、tsc + 测试绿、core 零回归。
  - [x] 子步骤⑨ **真实「出字」冒烟 + G1 结构化断言（已补强）通过**：`coding-kernel.smoke.test.ts`（key 门控），真 DeepSeek `deepseek-v4-pro` 约 2.8s 产出规范 CRD（`CR-001..003` + 上溯到真实 `R-001..003`），`message.delta`/`message.end` 事件齐全。G1 断言已从「仅 CR-/『上溯』字样」补强为 **schema 格式（#/## 分节 + 列表）+ 上溯到真实上游 R- 编号**，连跑两次稳健；material 阶段（`runStructure`）亦补真出字冒烟（schema 格式，落 `{_raw}`）；**全量 26 测试带 key 全绿（0 skip）**。
- **✅ P0 已收尾（2026-06-13 拍板转 P1）**：
  - [x] runStructure（material）真出字冒烟 — 已完成（schema 格式断言，落 `{_raw}`）。
  - [~] 工具/钩子/HITL 真触发冒烟 — **保留为可选深化**，待验证项与实施方案见 [doc/P0-可选深化-待验证项.md](../doc/P0-可选深化-待验证项.md)；删 core（G6）前一并补。
- **✅ P1a 已完成（2026-06-14）**：AgentRun 实体 + material主入口/handle/pi-WS 三处埋点 + `agentrun.*` 事件 + 只读端点（13 测试绿、P0 零回归）；前端 L2 入口 → `/p/[pid]/runs` 观测台（列表 + 详情时间线，REST 轮询，typecheck/lint 绿）。详见 [P1a-AgentRun观测.md](./P1a-AgentRun观测.md)。
  - 注：后端运行验证用临时依赖目录 `/tmp/p1a-libs`（本机缺 `python3-venv` 无法建 venv，依赖装临时目录跑 pytest）；前端已 `npm install`。均非仓库产物。
- **✅ P1b 完成（2026-06-14）**：WBS ①~⑮ 全做完（commit 6ccf081…be9d46d + CI/文档），**后端全量 pytest 143 绿 + 前端 typecheck/lint 绿**，`planner_enabled` 默认关 → core 默认路径全程零回归。每步 build+对抗审查 agent team，承重 review 发现均已修。**下一步 P2**（Critic 评审 + 返工环 + 黑板 A2A；MVP v1=P0–P2 的最后一环，P2 后 go/no-go 关卡 G5）。下方为 P1b 实现留痕：
  - **D1~D6 定案**（细化评审）：
  - D1=B 新建 `orchestrator/scheduler.py`（ResumableScheduler，仅复用 `dag._toposort`，dag.py 不动；checkpoint=TaskGraphNode.status）；D2=A `TaskGraphNode/Edge` 独立表（与「5 步进度条」Task 解耦）；D3=A 统一存 13-stage + 新建 `orchestrator/stage_map.py`（门禁 `to_flow()` 翻 7 段）；D4=B 四档与三档**并存翻译**（不动 hitl_mode）；D5 命名 `manual/low/medium/high`+scope 就近覆盖+缺省 medium；D6=A 纳入纯结构 `PlanValidator`（非 LLM）。
  - 决定性事实：`DagScheduler`(dag.py:12-64) 是「一把 gather 跑完整图」+**全仓零调用方零测试**的脚手架（唯一净资产 `_toposort`，R1-1 是显式新增非「喂 deps」）；`Task` 表已被进度条占用须独立建表；现网 Semi/Manual 工件路径行为相同不阻断（坐实 R1-2）；pi-coding-agent 内核**无 planner 能力**（仅七工具），Planner 须编排层自建。
  - **实现顺序**（依赖排序，每步一 commit）：✅① 三实体+models 登记（6ccf081）→ ✅② stage_map（97f02f9，含 gates 幂等收口；stage_gates 收口推迟见细化）→ ✅③ autonomy（407b969，纯逻辑，接线留⑧）→ ✅⑤ llm.plan_taskgraph+stub（ba571b4，确定性 ord→crd→prd 线性图）→ ✅④ planner+PlanValidator（5bb2232，生成+校验+落库，不执行）→ ✅(E1 回改 787b8f0：edges 唯一真相、input_artifact_ids 持真工件留空)→ ✅⑥ scheduler 可恢复执行器（442f685，机制+stub runner+对抗审查修 2 high）→ ✅⑦ state_machine 接 Planner+旁路开关(planner_enabled 默认 False)+真 per-node runner（4a397f6，对抗审查修 expire 脆弱点）→ ✅⑧ 既有 HITL 判定点接四档（464c64b，autonomy.effective_approval 桥接，无匹配 policy 零回归；对抗审查修 H1）→ ✅⑨ AgentRun tool_calls/prompt_snapshot 真实收集（1b512f1，core/run_collect contextvar，stub 仍空零回归）→ **▶⑩~⑮ 收尾：prompt 槽位/端点(pause·resume·rerun·autonomy-policy·taskgraph)/前端(写操作+自治度选择器+TaskGraph 视图,不动五区 layout)/测试/CI** → P1b 完成。core 默认路径全程零回归。
  - **收尾**：✅⑩ prompt 槽位 + ✅⑫ 端点（0e230f9：node pause/resume/rerun + autonomy-policy GET|PUT + taskgraph GET，对抗审查修 2 low）→ ✅⑬ 前端（be9d46d：TaskGraphView 节点写操作 + AutonomyPolicyPanel + lib/autonomy，不动五区 layout，typecheck/lint 绿）→ ✅⑪ config 已加/SSE 复用 task.update 无新增 → ✅⑭ 测试随步落（后端 143 pytest 绿）→ ✅⑮ CI（ci.yml backend-stub 改跑 `pytest tests/` + 新增 frontend typecheck/lint job）。
  - **决策已定**：E1=A（edges 唯一真相、input_artifact_ids 持真 Artifact.id 执行器回填）；E2=A（⑥ 机制先行，真执行移⑦）。⑦ 附带修 expire_on_commit=True 全链脆弱点（scheduler._exec_node 重取 / RunHandle.run_id / _save_requirement 缓存 art_id）。
  - **工作模式（2026-06-14 用户授权）**：承重点设计分叉按推荐自定并记录可溯源，不停等确认；继续 agent team（build+对抗审查）。

---

## 四、全局铁律速查（改任一侧必须同步另一侧）

- **SSE 七语义事件**（`core/events.py` 白名单为准）：`message.delta` / `message.end` / `task.update` / `artifact.created` / `hitl.request` / `stage.gate` / `tool.call`。新增 `agentrun.*` / `critic.review` / `rework.*` 必须**显式入白名单 + 更新文档**。
- **HITL 三档 → 4 档自治度**：现网 Auto/Semi/Manual；四档（全手动/低/中/高）复用 pending_change/hitl 通道，**低/中需新增逐动作分级**（G3）。
- **RTM 边方向**：`from=下游/子, to=上游/父, relation=derives`；规则覆盖率门限 **0.85**（与 Critic 评分阈值是两回事，G7）。三件套上游链 `ord → crd → prd`。
- **委派降级铁律**：agent-service/Pi 不可达自动回落 `stub`（保 CI 与本地零依赖）；但 **stub 无法「出代码」**，可复现性止于 P3（G8）。LLM API Key 仅内存，不落盘/不进镜像/不打日志。
- **端口单一源**：根 `ports.env`（后端 8001 / 前端 3001 / agent 9100）。
- **密钥安全**：端点 API Key AES-256-GCM 加密落库，前端只见 `••••末4位` 与 `hasKey`。
- **勿重造既有资产**：`DagScheduler`（dag.py）、`RetryPolicy/EscalateToHitl`（policy.py）、capability 双环（capability.py，≥0.85 + rollback）、delegate 子系统、Artifact/RTM/HITL/events——一律**演进复用**，但复用深度见 G3。
- **agent-service /v1 对外契约 + WS 七语义事件** 是 P0 验收基线，一个都不能改。
- **改动约定**：后端加列在 `db_init.py` 的 `_INCREMENTAL_COLUMNS` 登记幂等 `ALTER` + 改 `models/entities.py`（本地无 alembic）；ORD 接口后端保留、仅前端隐藏。
