# P1b·Planner + 任务图 + 4 档自治度（细化 v1 · 已评审定稿）

> 本文是 P1b 的**开工前细化**（项目铁律：先细化、评审通过再编码）。
> 来源：P1 冻结基线拆分（见 [P1-Planner与观测台.md](./P1-Planner与观测台.md) 文末「P1a/P1b 拆分说明」+ R1-1/R1-2/R1-3）。
> 本细化由 7 维度 agent team 源码调研产出，落点均以 `重构后/` 实际源码 **file:行** 为依据（禁猜 API）。
> **评审通过前不开工编码。**

## 状态
- [x] 细化评审通过（2026-06-14 用户拍板：**D1~D6 全部采纳推荐**，详见文末「评审结论」）
- [x] **✅ 实现完成并验证（2026-06-14）**：WBS ①~⑮ 全部完成；**后端全量 pytest 143 绿**（含 13 集成回归）+ 前端 typecheck/lint 绿；`planner_enabled` 默认关 → core 默认路径全程零回归。每步 build+对抗审查 agent team，承重点（⑥执行器/⑦接线/⑧判定点）的 review 发现均已修复（详见各 WBS 行）。
- [x] **本 Phase 整体完成**
- 前置依赖：P0（✅）、P1a AgentRun 观测（✅）
- 阻塞下游：P2（Critic 评审 + 返工环 + 黑板 A2A）

> **实现期承重决策（评审结论 D1~D6 之外，按用户 2026-06-14「按推荐自定+记录可溯源」授权追加）**：
> - **E1**：节点依赖唯一真相 = edges；`input_artifact_ids` 持真 Artifact.id（plan 时空、执行器⑦回填）。
> - **E2**：⑥ 先做可恢复执行器机制 + stub runner，真 per-node 执行移 ⑦。
> - **F1/F2/F3**：⑦ `run_planned_stage` + handle `planner_enabled` 守卫分支（默认关）+ 真 requirement runner（复用 `_build_generation_upstream`/`_save_requirement`/`record_agent_run`）。
> - **TaskGraphNode 无 output_artifact_id 列**：节点产出经 `agent_run_id` 软引用 `AgentRun.output_artifact_id`。
> - **⑧ gates 门禁判定推迟**（属 P2 Critic 邻域，无清晰零回归映射）；**stage_gates.py 收口推迟**（避免 current_stage 存 7 段违背 D3）。
> - 对抗审查修复的隐患：⑥ resume 门控/pause 不覆盖终态；⑦ expire_on_commit=True 全链（scheduler 重取/RunHandle.run_id/_save_requirement 缓存 art_id）；⑧ H1（resolve_level default=None 防不匹配 policy 误落 medium）。

---

## 0. 核心设计决策（评审重点）

> 调研发现 7 个维度高度一致，但有 6 处需用户拍板。每条按「现状（带 file:行）→ 选项 → 推荐」给出。

### D1. 可恢复执行器：改 `dag.py` 还是新建一层包住 `_toposort`？（承接 R1-1）
- **现状**：`DagScheduler` 仅 64 行（dag.py:12-64），`run(pid,deps)` 是「一把跑完整图」——`_toposort` 分层后逐层 `await asyncio.gather`（dag.py:48-51），**无 checkpoint、无挂起、无单步、无 HITL 暂停点**；且**全仓库零调用方**（grep `DagScheduler(` 实例化为空，唯一定义在 dag.py:12），是从未上线的脚手架、零测试覆盖。唯一有复用价值的净资产是 `_toposort` 纯拓扑算法（dag.py:17-40，含环检测 raise ValueError）。
- **选项 A**：直接改 `dag.py` 的 `run/_exec` 为可暂停循环——但等于推倒重写，且把「纯调度算法」与「可恢复驱动」耦在一个文件。
- **选项 B**：新建 `orchestrator/scheduler.py`（ResumableScheduler），只 `import dag._toposort`，`dag.py` 一字不改；新写「逐层取就绪节点 → 查 AutonomyPolicy → 放行/挂起」的驱动循环。
- **推荐 B**。理由：①「勿重造执行器」铁律的本意 = 勿重造拓扑+并发算法，复用 `_toposort` 即满足；② `run/_exec` 的 gather 模型与「单步/暂停/改输入重跑」根本对立，硬改即重写；③ 零调用方意味着无向后兼容包袱，新建文件隔离复杂度、`dag.py` 保持单一职责。**checkpoint 不另建表**——TaskGraphNode.status 落库本身即 checkpoint，跨进程恢复按 status 重建未完成集合。

### D2. TaskGraphNode 是新建独立表，还是复用/扩展现有 Task 表？（承接关键事实更正①）
- **现状**：`DagScheduler.run` 硬依赖 `Task` 表——`select(Task).where(project_id==pid)` 后 `by_code = {t.code: t}`（dag.py:44-46），按 `Task.code` 拓扑调度。但现有 Task 实体（entities.py:106-118）**无任何依赖/父子列**，且已被「需求生成 5 步 UI 进度条」语义占用：`_auto_decompose_tasks` 硬编码建 5 条 `{kind}-STEP-{i}` Task（state_machine.py:318-356，无 deps）、`_advance_task` 顺序推进（:358-376）、`_clear_step_tasks` 用完即删（:378-410）。`deps` 是 `run()` 运行期入参，从不持久化。
- **选项 A**：新建 TaskGraphNode/Edge 独立表（清晰建模，但若要喂现有 DagScheduler 还需把节点映射成 Task 行，多一层）。
- **选项 B**：扩展 Task 表加 `node_type/deps` 列（最省，但污染 Task 的进度条语义，且需走 `_INCREMENTAL_COLUMNS` ALTER）。
- **推荐 A**：TaskGraphNode/Edge 为全新独立表（走 `create_all` 自动建，零迁移）。`node_key` 充当拓扑 code，TaskGraphEdge 落库后转 `deps: dict[node_key→[上游 node_key]]`。**配套 D1**：因选 B 新建 ResumableScheduler，调度直接读 TaskGraphNode（不再经 Task 表），故**无需把节点映射成 Task 行**，彻底与进度条 Task 解耦。（注：若评审改选 D1-A 复用现有 DagScheduler，则必须让 TaskGraphNode 同步建 Task 行对齐 code 契约，多一层映射——这是 D1 与 D2 的强耦合点。）

### D3. 实体 stage 统一存哪套键？13-stage / 细粒度业务名 / 7 段 STAGE_FLOW？（承接关键事实更正⑤）
- **现状**：后端存在**三套并存**的阶段键，且全仓无映射表（grep `STAGE_MAP/stage_alias` 零命中）：① 门禁 `STAGE_FLOW`（gates.py:9）实为 7 段（含 S0），严格邻接 `j==i+1`（gates.py:16-17）；② 前端 `STAGES`（stages.ts:30-44）13 项；③ 实体 stage 字段裸 String 无枚举约束，实际写入细粒度业务名（`Artifact.stage` 写 material/requirement/agent_config/capability，state_machine.py:415,555 / prompt_seed.py:84 / capability.py:76）。三套**仅 material/requirement 重合**。冻结基线（P1-Planner:78,127）要求「AgentRun.stage 存 13-stage、门禁用 STAGE_FLOW、P1 建映射表」，但 P1a 实测（P1a:31）借「material/requirement 恰好同名」**零映射绕过**，未建表 —— 文档与实现已分叉。
- **选项 A**：TaskGraphNode/AgentRun/Planner 产出统一存 13-stage key，门禁入口翻成 7 段（符合冻结基线，前端零翻译，P1a 已存值是 13-stage 子集无需迁移）。
- **选项 B**：维持细粒度并补「细粒度→7 段」映射（贴合 P1a 现状，但前端展示需反查、细粒度集开放无边界）。
- **推荐 A**：统一存 13-stage key。新建 `orchestrator/stage_map.py`（与 gates.py 同目录），定义 `STAGE_13`（逐字对齐 stages.ts）+ `STAGE_13_TO_FLOW` + `to_flow(stage_13)->str`（未登记 key 抛 422）。门禁 `try_advance`（gates.py:13-17）入口 + `stage_gates.py` pass/check 端点（:44-62）调 `to_flow` 归一后再校验。`Artifact.stage` 维持现状细粒度名（工件归属语义，与阶段编排正交，映射域显式排除 agent_config/capability）。**S0 不在 13-stage 内**（项目初始态，current_stage 默认值，不参与正向映射，to_flow 须特判）。**P1b 只硬化 material/requirement/design 三项映射**，其余 8 段占位条目预登记但标注「待 P3-P5 真 Agent 化确认」（避免投机冻结，符合 Simplicity First）。

### D4. AutonomyPolicy 四档逐动作分级规则 + 与现网 HITL 三档的兼容策略（承接 R1-2）
- **现状**：现网 HITL 是「三档枚举 + 二值闸门」，**`services/autonomy.py` 完全不存在**（ls 报 No such file）。档位 `Hitl=Literal["Auto","Semi","Manual"]`（schemas/__init__.py:5），持久化在 Project.hitl_mode（entities.py:27 默认 Semi）/Session.hitl_mode（:42）/PendingChange.hitl_mode（:134）。**全后端只有两个判定点**：判定 A 需求工件路径 `if hitl in ("Semi","Manual")`（state_machine.py:573）—— **Semi 与 Manual 行为完全相同且不阻断**（工件已在 :563 先落库，pending 仅审计语义，pending_changes.py:12 注释）；判定 B 委派 `delegate/service.py:22/39` —— **全后端唯一 Manual 真阻断点**（提前 return pending_approval）。「低/中都落在 Semi 上无法区分」属实，连 Manual 在工件路径都不阻断。`policy.py` 仅 RetryPolicy/EscalateToHitl（重试/超时，30 行无 hitl 概念），与自治度正交——R1-2「勿并入 policy.py」有据。
- **逐动作分级定义**（文档子页 C.md:39-44 权威）：
  - **全手动 manual**：每步 hitl。语义 = 先建 pending → 阻断 → 待批准才执行（推广 delegate/service.py:39 范式到 TaskGraph 每节点）。
  - **低 low**：阶段内自治，仅两类审批 ——（1）阶段跳转（挂 gates.py:12 try_advance 前置）；（2）敏感工具（delegate / skill_change，需新建敏感动作清单）。
  - **中 medium**：护栏内自治，仅两类介入 ——（1）门禁不绿（gates.py:19 allGreen=False 分支按档发 hitl 而非硬阻断）；（2）Critic 报警（**P2 才有，P1b 留扩展位恒不触发**）。
  - **高 high**：等价现网 Auto，跳过一切 pending。
- **选项 A（取代）**：四档取代三档，旧 hitl_mode 迁移（Auto→high/Semi→medium/Manual→manual）。
- **选项 B（并存翻译）**：保留 Project/Session.hitl_mode 不动，autonomy.resolve_level 内做三档→四档翻译，AutonomyPolicy 新表只在用户显式设置时覆盖。
- **推荐 B 并存翻译**：避免动现网三处 hitl_mode 字段 + 跨栈 HITL 三档硬契约（CLAUDE.md 列明，改则前端联动）。核心 API：`AutonomyLevel=Literal["manual","low","medium","high"]` + `ActionKind`（stage_advance/sensitive_tool/gate_check/critic_alert/normal_write）+ `needs_approval(level,action)->bool` 纯函数查表（判定 A/B 改调它）+ `resolve_level(db,pid,stage,agent)->AutonomyLevel`。

### D5. AutonomyPolicy.level 命名 + scope 三级继承优先级（承接 D4 数据基础）
- **现状**：`AgentRun.autonomy_level` 已存在并默认 `"semi"`（entities.py:226，P1a 遗留观测字段）。`Setting` 实体（entities.py:254-267）是 scope 分层 + 唯一约束的现成范式（uq_setting + idx_settings_lookup）。SQLite 唯一约束中 NULL 视为相异。
- **命名**：推荐 `manual/low/medium/high`（贴合四档语义），由 services/autonomy.py 提供四档→三档映射函数；`AgentRun.autonomy_level` 改记四档值。
- **scope 继承**：选项 1 就近覆盖（agent > stage > project > 系统默认），对齐现网「Session 覆盖 Project」直觉（state_machine.py:168 `hitl_mode or sess_hitl`）；选项 2 取最严 min（任一级 manual 则整体 manual）。**推荐选项 1 就近覆盖**——选项 2 会导致「用户设 agent=high 仍被 project=manual 卡住」的困惑。**缺省档需拍板**：现网默认 Semi，四档下 Semi≈medium，倾向缺省 medium（保持「默认要人看门禁」安全姿态）。唯一约束的 stage/agent_role 用空串 `''` 占位而非 NULL（保证 uq 生效）。

### D6. 极简 Critic 前移（PlanValidator）是否纳入 P1b 末尾？（承接 R1-3 后半）
- **现状**：全仓 grep `[Cc]ritic|评审|rework|返工` 后端零命中。`DagScheduler._toposort` 仅检测环（dag.py:38-39），`run` 对缺失节点静默跳过（dag.py:50 `if c in by_code`），**无任何业务级合法性校验**。文档子页 C.md:8 说 Planner「决定推进/返工/并行」却未规定谁校验 Planner 自身产出的合法性 —— 真实兜底缺口：Planner（LLM 产出）极易吐非法图（引用不存在阶段键/孤儿节点/超出线性+单层并行/输入工件 id 不存在），不前移校验则到执行期才暴露、污染 AgentRun。
- **选项 A**：纳入 P1b（约 50-80 行纯规则校验，拒绝非法图落库）。
- **选项 B**：不做，留 P2 随 Critic 一起。
- **选项 C**：完全不做，依赖 DagScheduler 执行期报错。
- **推荐 A**，但**严格限定为纯结构规则校验器（PlanValidator），不是 LLM Critic**：①无 LLM、②无 0-1 评分、③无返工环。校验项 = ①每节点 stage 是 13-stage 合法键；②每条边 from/to 节点存在（不孤儿）；③无环（复用 `_toposort` 环检测）；④满足「线性或单层并行」约束；⑤inputArtifactIds 引用工件存在。校验失败 → 拒绝落库 + 报错前端。命名 **PlanValidator 而非 Critic**（防与 P2 LLM Critic 混淆），作为 planner.py 内纯函数（单用途，不单独建文件、不抽象）。与 P2 完整 Critic 对象（工件质量）+ 机制（LLM 评分返工）完全正交。

---

## 1. 范围与不做项
- **做**：
  - ① 新增 `TaskGraphNode` / `TaskGraphEdge` / `AutonomyPolicy` 三实体（独立表，走 create_all）；
  - ② `PlannerService`（agents/orchestrator/planner.py）：阶段目标 → 动态 TaskGraph（线性 + 单层并行）；落库转 deps；
  - ③ `orchestrator/scheduler.py`（ResumableScheduler，承接 R1-1）：复用 `dag._toposort`，新增 checkpoint/挂起-恢复/单步/改输入重跑；
  - ④ `services/autonomy.py`（承接 R1-2）：四档逐动作分级 `needs_approval` + scope 继承 `resolve_level`；
  - ⑤ `orchestrator/stage_map.py`（承接关键事实更正⑤）：13-stage ↔ 7 段 STAGE_FLOW 映射；
  - ⑥ PlanValidator 纯结构校验（承接 R1-3 后半，纳入 P1b 末尾）；
  - ⑦ AgentRun 两字段真实收集：tool_calls / prompt_snapshot（P1a 降级项填充）；
  - ⑧ Planner 旁路开关（默认关，回滚 P0 顺序执行）；
  - ⑨ 前端：暂停/改输入/重跑写按钮 + 四档自治度选择器 + TaskGraph 最小可视化（内嵌 /runs）；
  - ⑩ 联网 CI 编译 + 端到端冒烟。
- **不做（留 P2/P3/P6）**：
  - Critic LLM 评审 + 返工环 + 黑板 A2A（P2）；
  - 中观层级委派、微观黑板消息（P2，文档 A.md:50-53「黑板发散 Phase 2+」）；
  - 真 Agent 化阶段 3+「设计/开发」（P3+）；material 分支接 Planner（单节点无图意义，P1b 暂只对 requirement 开图）；
  - pi-WS 旁路（messages.py:319-364）接 Planner（避免双路径分叉，P1b 文档化「pi-WS 暂不接 Planner」）；
  - 前端 SSE 实时消费 + 五区栅格看板化（P6，沿用 P1a D1 决策 REST 轮询）；
  - 会话级/项目级细粒度自治度 override 走 _inject（P2；P1b 旁路开关用全局 config 即可）；
  - 8 个占位 13-stage 映射条目硬化（待 P3-P5 真 Agent 化确认）。

## 2. 任务分解（WBS · 可勾选）
- [x] ① 后端三实体 `TaskGraphNode`/`TaskGraphEdge`/`AutonomyPolicy`（entities.py，仿 AgentRun:206-229 / RtmEdge:162-173 / Setting:254-267）+ `models/__init__.py` 登记 — **✅ create_all 建表冒烟 + 13 测试零回归（commit 6ccf081）**
- [x] ② `orchestrator/stage_map.py`：STAGE_13 + STAGE_13_TO_FLOW + to_flow()；gates.py 入口收口 — **✅ 27 单测 + 13 回归全绿（commit 97f02f9）**。⚠️ **stage_gates.py 收口推迟**：套 to_flow 会把 design 存成 7 段 'S2_design' 违背 D3 并致前端 findStage 返 null；裁定 current_stage 维持存 13-stage、仅门禁比对域归一。
- [x] ③ `services/autonomy.py`：AutonomyLevel/ActionKind + needs_approval() 纯函数 + resolve_level() scope 就近覆盖 + 三档↔四档翻译 — **✅ 42 单测全绿（commit 407b969）**；接线判定点留 ⑧。
- [x] ④ `orchestrator/planner.py`：PlannerService（阶段目标→调 LLM→解析→落 TaskGraphNode/Edge）+ PlanValidator 纯函数（D6） — **✅ 11 单测全绿（commit 5bb2232）**。⚠️ **待 ⑥⑦ 定**：`input_artifact_ids` stub 填上游 node_key（非真 Artifact.id），与边依赖冗余；现按「图内自洽」校验，真 Artifact 存在性 + edges/ids 取舍留执行器落实时定。
- [x] ⑤ `core/llm.py`：新增 `plan_taskgraph(stage,goal,context)->dict` + `_stub_plan`（四级回落，stub 产确定性线性图）— **✅ 7 单测全绿（commit ba571b4）**；Planner 提示走 inline 默认，DB 槽位(⑩)后补。
- [x] ⑥ `orchestrator/scheduler.py`：ResumableScheduler（复用 dag._toposort + checkpoint/挂起/单步/改输入重跑 + autonomy.needs_approval 门控 + 可插拔 runner/stub_runner）— **✅ 16 单测 + 全套 115 绿（commit 442f685）**。E2=A：本步仅 stub runner；**节点执行体包 record_agent_run + 真 per-node runner 移 ⑦**。对抗审查修 2 high（resume 门控 / pause 不覆盖终态）+ med3（404）。
- [x] ⑦ `state_machine.py` 接 Planner（run_planned_stage + 真 per-node runner）+ `planner_enabled` 旁路开关（默认关，handle "gen" 守卫分支）— **✅ 5 用例 + 全套 120 绿（commit 4a397f6）**。对抗审查照出 expire_on_commit=True 脆弱点，修 scheduler._exec_node 重取新鲜节点 / RunHandle.run_id / _save_requirement 缓存 art_id（既有潜在 bug）。设计：节点产出经 agent_run_id→AgentRun.output_artifact_id；level 回落 from_hitl_mode。
- [x] ⑧ 既有 HITL 判定点接四档：`autonomy.effective_approval` 桥接（无匹配 policy 字节级等价三档=零回归，有匹配走四档）；接工件 pending(normal_write)+delegate Manual(sensitive_tool) — **✅ 全套 126 绿（commit 464c64b）**。对抗审查修 H1（`resolve_level` 加 default=None，门控以「有匹配」非「全表非空」，防不匹配 policy 误落 medium）。gates 门禁判定推迟（属 P2 Critic 邻域，无清晰零回归映射）。
- [x] ⑨ AgentRun tool_calls/prompt_snapshot 真实收集（`core/run_collect.py` contextvar 通道，record_agent_run 起止激活、llm.py anthropic/openai 推入点）— **✅ 全套 134 绿（commit 1b512f1）**。stub 仍空（P1a 降级语义不变=零回归）；对抗审查 APPROVE。
- [x] ⑩ `services/prompt_seed.py` 新增 `orchestrator.planner` 槽位 — **✅（commit 0e230f9，与 ⑫ 合批）**，key 与 ⑦ get_active_prompt 读取点一致。
- [x] ⑪ `config.planner_enabled`（默认 False，⑦ 已加 commit 4a397f6）；**SSE 复用 `task.update` + REST 轮询**（D1），无新增白名单事件，故无需扩 events.py。
- [x] ⑫ 后端端点：node pause/resume/rerun + GET|PUT autonomy-policy + GET taskgraph — **✅ 9 端点测试（commit 0e230f9）**。设计：以 TaskGraphNode 为操作单元（非 /agent-runs/{id}）；对抗审查修 2 low（resume 返该节点图快照 / autonomy PUT 校验 scope 字段）。
- [x] ⑬ 前端：lib/api.ts(6 方法+DTO) + lib/autonomy.ts + TaskGraphView(节点写操作) + AutonomyPolicyPanel + /runs 集成 — **✅ typecheck+lint 双绿（commit be9d46d）**。**不动五区 layout**；写操作挂 TaskGraphView 节点；RunDetailDrawer 维持 P1a 只读。
- [x] ⑭ 测试：各步随实现落单测（plan_taskgraph/planner/PlanValidator/scheduler 暂停重跑/autonomy 四档/stage_map 一致性/wire/run_collect/端点）— **✅ 后端全量 pytest 143 绿 + 前端 typecheck/lint 绿**。
- [x] ⑮ CI：`ci.yml` backend-stub 改跑 `pytest tests/`（覆盖全部 P1b 单测）+ 新增 frontend job（typecheck+lint）— **✅（本批）**；pi 真实路径冒烟沿用 workflow_dispatch。

## 3. 涉及代码模块 / 文件清单

### 后端新增
- `agents/orchestrator/planner.py`（PlannerService + PlanValidator）
- `agents/orchestrator/scheduler.py`（ResumableScheduler，复用 dag._toposort）
- `agents/orchestrator/stage_map.py`（STAGE_13 + to_flow）
- `services/autonomy.py`（AutonomyLevel/ActionKind/needs_approval/resolve_level；**勿并入 policy.py**）
- `api/v1/`：autonomy-policy 路由 + taskgraph 路由 + run pause/resume/rerun 路由

### 后端修改
- `models/entities.py`（新增 3 实体，仿 AgentRun:206-229 软引用 String(36)+JSON / RtmEdge:162-173 Edge 范式 / Setting:254-267 scope 唯一约束）
- `models/__init__.py`（import + __all__ 登记新实体，否则 create_all 扫不到）
- `agents/orchestrator/state_machine.py`（handle requirement 分支:224-271 插 Planner + 旁路开关；判定 A :573 改 needs_approval）
- `agents/orchestrator/gates.py`（try_advance:13-17 入口 to_flow 归一 + allGreen=False:19 按 gate_check 档位决定阻断/放行；不改 STAGE_FLOW 本身）
- `delegate/service.py`（判定 B :22/39 改 needs_approval(level,'sensitive_tool')，manual 保留 pending_approval 阻断）
- `api/v1/stage_gates.py`（pass/check :44-62 写入前经 to_flow 归一 current_stage）
- `core/llm.py`（新增 plan_taskgraph+_stub_plan，仿 generate_requirement 四级回落:612-642 + anthropic tool emit:243-251；tool.call 收集点:224/258/305/329 + prompt 拼接点:242/323/617/652 打通 contextvar 回写）
- `services/agent_run.py`（收尾段填充 tool_calls/prompt_snapshot；Planner 执行包进 record_agent_run，autonomy_level 灌 resolve_level 结果）
- `services/prompt_seed.py`（SLOTS:18-24 + SYSTEM_DEFAULTS:32-38 加 orchestrator.planner 槽位）
- `config.py`（planner_enabled 开关，默认 False）
- `core/events.py`（若 Planner/TaskGraph 需独立 SSE 事件，显式入 EVENTS 白名单:19-29 + 文档；否则复用 task.update）

### 前端新增
- `components/run/AutonomyPolicyPanel.tsx`（四档分段按钮，仿 HitlSwitch；项目/逐阶段(用 stages.ts STAGES)/逐 Agent 三维度）
- `components/run/TaskGraphView.tsx`（线性+单层并行最小可视化，节点状态色复用 stages.ts STATUS_COLOR，2s 轮询）
- `lib/autonomy.ts`（AutonomyLevel 枚举 + 中文标签，仿 lib/hitl.ts；canon 值以后端 services/autonomy.py 为准）

### 前端修改
- `lib/api.ts`（新增 pauseRun/resumeRun/rerunRun + autonomyPolicy/setAutonomyPolicy + taskGraph，仿:625-637 AgentRun 段 + 新 DTO）
- `components/run/RunDetailDrawer.tsx`（头部:47-66 加 pause/resume/rerun 按钮组 + useMutation + invalidateQueries；重跑按钮展开内嵌改输入小表单）
- `app/p/[pid]/runs/page.tsx`（标题区:45 加 Tab/折叠面板承载自治度 + TaskGraph；保持 refetchInterval 2s）

### 参照不改
- `agents/orchestrator/dag.py`（只复用 `_toposort`:17-40；run/_exec:42-64 零调用方不动）
- `agents/orchestrator/policy.py`（对照证据：仅重试/超时，与自治度正交，**不并入**）
- `services/triple_check.py`（R1-3 极简校验可参照 triple_check.py:71 allGreen，但 PlanValidator 是结构校验非质量校验）
- `frontend/src/lib/stages.ts`（13-stage 标准键唯一权威，stage_map.STAGE_13 须逐字对齐）
- `frontend/src/lib/hitl.ts`（分段按钮视觉范本；三档 vs 四档语义不同不可复用 store）
- `frontend/src/app/p/[pid]/layout.tsx`（五区栅格 **P1b 不得改**，写按钮/选择器/图全落 /runs 子路由，看板化留 P6）
- `重构文档/.../Phase细化工作簿-P0-P6.md`（冻结基线只追加：补 PlanValidator 项 + 中档 Critic 介入 P2 标注 + 修正「七类事件」为九类）

## 4. 接口契约变更
- **新增 REST**：
  - `POST /agent-runs/{id}/pause`、`POST /agent-runs/{id}/resume`、`POST /agent-runs/{id}/rerun`（body 可含 inputArtifactIds 用于改输入重跑）；
  - `GET|PUT /projects/{pid}/autonomy-policy`（body 含 scope=project|stage|agent + stage(13-key) + agent_role + level）；
  - `GET /projects/{pid}/taskgraph`（TaskGraph 节点+边，供前端可视化 2s 轮询）。
- **新增 SSE（待 D 决策）**：若需暂停/恢复独立事件，须显式加入 `core/events.py:19-29` EVENTS 白名单 + 同步前端 useSseStream + 更新 CLAUDE.md「九事件」计数。**推荐复用既有 `task.update`**（dag.py:59,63 范式）表达节点状态变更，避免扩白名单。写操作沿用 P1a REST 轮询（写后 invalidateQueries），SSE 实时反馈留 P6。
- **写操作复用 HITL 通道**：rerun/pause 在 Semi/Manual（medium/manual）下走既有 pending_change/hitl.request 待定区审批（沿用 chat/PendingActions），不另起通道。
- **文档同步**：CLAUDE.md 若加事件则更新计数；Phase 工作簿追加 PlanValidator + 修正七类→九类事件（铁律：只追加不改冻结基线）；P1a:31「零映射」结论追加说明升级为「13-stage 显式标准键 + 门禁 to_flow」。

## 5. 数据模型变更

> 三张新表均走 `create_all`（db_init.py:28 自动建），**不登记 `_INCREMENTAL_COLUMNS`**（那只给旧表加列）；**必须在 `models/__init__.py` import+__all__ 登记**才被 metadata 发现。AgentRun 的 tool_calls/prompt_snapshot 列已存在（entities.py:222-223），P1b 是填充逻辑而非加列，不需 ALTER。

### 新表 `task_graph_node`（仿 AgentRun:206-229）
| 列 | 类型 | 可空 | 默认 | 参照 |
|---|---|---|---|---|
| id | String(36) PK | 否 | new_uuid | PK() base.py:23 |
| project_id | String(36) FK→project.id | 否 | — | AgentRun:218 |
| graph_id | String(36) 软引用 | 否 | — | output_artifact_id 软引用范式:224（同图归组，见 D2 备注） |
| stage | String | 是 | — | 存 13-stage key（D3）; AgentRun.stage:219 |
| node_key | String | 否 | — | 图内唯一逻辑标识，充当拓扑 code（对应 dag.py:18 t.code） |
| agent_role | String | 否 | — | AgentRun:220 |
| title | String | 否 | — | Task.title:111 |
| input_artifact_ids | JSON | 是 | list | AgentRun:221 |
| status | String | 否 | "pending" | pending\|running\|paused\|succeeded\|failed\|cancelled; AgentRun:225 |
| input_snapshot | JSON | 是 | None | 承载「改输入重跑」可编辑输入 |
| attempt | Integer | 否 | 0 | 重跑代次 |
| agent_run_id | String(36) 软引用 | 是 | None | 回填本节点执行的 AgentRun（挂钩 P1a 观测）; 软引用范式:224 |
| created_at/updated_at | — | — | created()/updated() | AgentRun:228-229 |
- 约束：`UniqueConstraint("graph_id","node_key", name="uq_taskgraph_node")` + `Index("idx_taskgraph_node_proj","project_id","graph_id")`（仿 uq_rtm_node_code:152 / idx_agent_run_proj:216）

### 新表 `task_graph_edge`（仿 RtmEdge:162-173）
| 列 | 类型 | 可空 | 默认 | 参照 |
|---|---|---|---|---|
| id | String(36) PK | 否 | new_uuid | PK() |
| project_id | String(36) FK→project.id | 否 | — | RtmEdge |
| graph_id | String(36) | 否 | — | 同图归组 |
| from_node_id | String(36) FK→task_graph_node.id | 否 | — | RtmEdge.from_node_id:170 |
| to_node_id | String(36) FK→task_graph_node.id | 否 | — | RtmEdge.to_node_id:171 |
| relation | String | 否 | "depends_on" | 约定 from 依赖 to；转 deps 时 deps[from.node_key]=[to.node_key] |
| created_at | — | — | created() | — |
- 约束：`UniqueConstraint("from_node_id","to_node_id", name="uq_taskgraph_edge")`（仿 uq_rtm_edge:164-165）

### 新表 `autonomy_policy`（仿 Setting:254-267）
| 列 | 类型 | 可空 | 默认 | 参照 |
|---|---|---|---|---|
| id | String(36) PK | 否 | new_uuid | PK() |
| project_id | String(36) FK→project.id | 否 | — | 逐项目 |
| scope | String | 否 | — | project\|stage\|agent; Setting.scope:261 |
| stage | String | 否 | "" 占位 | scope=stage/agent 时填 13-key；NULL 致 uq 失效故用空串 |
| agent_role | String | 否 | "" 占位 | scope=agent 时填 |
| level | String | 否 | "medium" | manual\|low\|medium\|high（D5） |
| created_at/updated_at | — | — | created()/updated() | — |
- 约束：`UniqueConstraint("project_id","scope","stage","agent_role", name="uq_autonomy_policy")` + `Index("idx_autonomy_lookup","project_id","scope")`（仿 uq_setting + idx_settings_lookup:256-258）
- 解析：按特异性 agent > stage > project 就近回退（D5 选项 1）

### AgentRun（P1a 已存表，仅填充逻辑）
- `tool_calls`：经 contextvar 从 llm.py tool.call 发布点（:224/258/305/329）收集，收尾段写回。stub/pi 路径无 tool.call，仍为空属预期降级。
- `prompt_snapshot`：从 llm.py system 拼接点（:242 material / :323 requirement / :617/652 OpenAI）经同一 contextvar 回写。stub 路径无真 system 仍为 None 属预期。

## 6. 验收标准 / DoD（可勾选）
- [x] 给定阶段目标，Planner 产出可执行 TaskGraph 落库（线性+单层并行），经 ResumableScheduler 执行（④⑤⑥⑦）
- [x] PlanValidator 拒绝非法图（非法阶段键/孤儿节点/有环/超约束）落库（④；E1 后工件存在性移执行期）
- [x] 四档自治度逐 Agent 生效：高=全自动；中=门禁不绿介入；低=阶段跳转+敏感工具审批；全手动=每步等确认（**节点边界生效**）（③⑥⑦⑧）
- [x] 暂停 / 改输入重跑（脏传播回置下游 pending）/ 重跑可用，状态全落 TaskGraphNode（可跨进程恢复）（⑥，expire=True 冷启动恢复用例）
- [x] AgentRun tool_calls/prompt_snapshot 在 anthropic/openai 真实路径可见真实值（stub 仍空属预期）（⑨）
- [x] stage_map.to_flow 单测：13-stage 入参域、7 段门禁内部域不互窜；material/requirement/design 三项硬化（②）
- [x] Planner 旁路开关=False 时 handle 走现顺序流，core 默认路径零回归（⑦，test_default_path_no_planner + 13 集成回归）
- [x] 前端：写按钮（按 status 推导）+ 四档选择器 + TaskGraph 最小可视化；五区 layout 零改动（⑬，typecheck/lint 绿）
- [x] core/coding/stub 端到端可复现；`npm run typecheck`+`lint` 绿；后端现有测试零回归（全程 13 集成回归绿）

## 7. 测试与验证方法（可勾选）
- [x] PlannerService 拆图单测 + _stub_plan 确定性（双跑结构一致）（test_plan_taskgraph 7 / test_planner 10）
- [x] PlanValidator 校验单测（非法用例 + 合法用例）（test_planner）
- [x] autonomy needs_approval 四档 × ActionKind 查表 + resolve_level scope 继承（test_autonomy 42）
- [x] ResumableScheduler 暂停/恢复/单步/改输入重跑（含脏传播）+ checkpoint 冷启动恢复（test_scheduler 16）
- [x] stage_map 一致性（STAGE_13 逐字对齐 stages.ts）（test_stage_map 27）
- [x] AgentRun tool_calls/prompt_snapshot 收集 + 并发 contextvar 隔离（test_run_collect 8）
- [x] 端点契约：pause/resume/rerun + autonomy-policy GET|PUT + taskgraph GET（test_taskgraph_api 9）+ 接线 test_wire_planner 5 + test_autonomy_wire 7
- [x] 前端观测台写操作 + 自治度选择器 + TaskGraph + typecheck/lint（⑬ 对抗审查亲验绿）
- [x] 回归：后端全量 pytest 143 绿（含 test_integration 13）；Planner 关闭时 P0 顺序流不变

## 8. 风险与回滚方案
- **R1-1 复用面误判**：DagScheduler 零调用方零测试，`_toposort` 之外的 run/_exec 不可信任，复用面**务必限定 `_toposort`**，不可假设「喂 deps 就能跑」。
- **Task 表语义污染**：Task 已被「5 步进度条」占用（state_machine.py:318-410），TaskGraphNode **必须独立表**，否则与进度条 Task 在 list 接口/task.update 事件流混淆。
- **改输入重跑竞态**：脏传播回置下游 pending 期间下游可能已在跑；须以「单一驱动循环 + 节点状态机」串行化状态变更，不在多处直改 TaskGraphNode.status。
- **expire_on_commit 坑**（agent_run.py:9-13 已踩过）：可恢复执行器频繁 commit 后读节点字段触发同步 IO 报错；须仿 P1a 用局部变量缓存读、commit 后只写不读 ORM 属性。
- **pause 节点边界生效**：运行中节点无法强杀协程，只能协作式取消（置 paused 标记）；DoD/文档须明确「pause 是节点边界生效」而非「立即中断」。
- **contextvar 并发隔离**：tool_calls/prompt_snapshot 跨 llm.py↔agent_run.py 回写，在 gather 同层并发下隔离需验证，否则并发节点的 tool.call 串到错误 run。
- **manual 档落库时序**：现网工件路径不阻断（state_machine.py:573 工件已先落库），若 manual 要求「先批准才落库」须改 _save_requirement 事务结构，**超出「纯加判定」范围**，须评估或限定 manual 仅作用于 TaskGraph 节点而非现有工件路径。
- **敏感工具清单不全**：当前只能枚举 delegate/skill_change 两类，遗漏 finalize force 等会致低档漏审批；须在编码前明确敏感动作全集。
- **跨栈 HITL 三档契约**：四档若取代三档触发前端联动；推荐 D4-B 并存翻译隔离契约风险，但前端自治度选择器需新增四档 UI 与后端对齐。
- **阶段键混用**：13-stage 是入参域、7 段是门禁内部域；若 Planner 误把 7 段 key 写进 TaskGraphNode.stage，前端 stages.ts findStage 返 null 致展示异常。
- **stub 确定性**：plan_taskgraph 的 stub 必须确定性（双跑 sha256/结构一致），否则破坏 CI 零依赖铁律。
- **双路径分叉**：pi-WS 旁路（messages.py:319-364）不接 Planner，须文档化「pi-WS 暂不接」避免误以为全覆盖。
- **DagScheduler.runner 回调易超工**（若评审改选 D1-A 复用现有执行器）：把 node→Agent 动作分派拆得过细会偏离「最小代码」，须控制在线性+单层并行。
- **回滚**：Planner 旁路开关默认 False（config.planner_enabled），handle 维持现状 state_machine.py:224-271 顺序流；新代码全程不触碰 core 默认路径。整体可摘除不影响 P0/P1a。

## 9. 依赖
- P0（✅）+ P1a AgentRun 观测（✅，提供 record_agent_run 上下文 + autonomy_level 形参 + 观测台 /runs 路由基建）。
- 后端 FastAPI/SQLAlchemy/Pydantic；前端 Next.js/Zustand/TanStack Query。
- pi-coding-agent 仅作单 Agent 执行内核（node_modules 内核**无任何 planner/todo/任务图能力**，仅 bash/edit/find/grep/ls/read/write 七工具）——Planner 的「阶段目标→拆解」必须在 sf-mini 编排层自建（与文档总纲:24「编排层自建、不引通用框架」一致）。
- 前端编码依赖后端契约先冻结（端点路径 + body + 四档枚举值 + DTO 字段），评审即冻结。
- **跨维度强耦合**：D1（执行器）↔ D2（实体表）、D4（autonomy）↔ D5（命名/继承）、D3（stage_map）被 Planner/门禁/观测三方消费——三组须同批冻结契约。

## 10. 预估工作量
- **大**（后端 5 个新模块 + 3 实体 + 可恢复执行器 + 四档分级 + 前端写操作/选择器/图并行推进）。
- 高风险/易超工点：①可恢复执行器驱动循环（R1-1 显式新增，非「喂 deps」）；②DagScheduler.runner 回调（若复用现有执行器）；③manual 档落库时序（可能触及事务结构）；④contextvar 跨模块回写 + 并发隔离。
- 低风险点：三实体 ORM（有现成范式）、stage_map（唯一新增 50-80 行）、PlanValidator（50-80 行纯规则）、前端（Query-only 无新 store、不动 layout）。

---

## 评审结论（2026-06-14 已拍板定案 · 全部采纳推荐）

- [x] **D1 = B**：新建 `orchestrator/scheduler.py`（ResumableScheduler），只复用 `dag._toposort`，`dag.py` 一字不改；checkpoint = TaskGraphNode.status 落库，不另建表。
- [x] **D2 = A**：`TaskGraphNode`/`TaskGraphEdge` 独立新表（走 create_all），与已被「5 步进度条」占用的 `Task` 表彻底解耦。
- [x] **D3 = A**：实体/Planner/AgentRun 统一存 13-stage key，新建 `orchestrator/stage_map.py`（`STAGE_13` + `to_flow()`），门禁入口归一到 7 段 STAGE_FLOW；P1b 只硬化 material/requirement/design 三项。
- [x] **D4 = B**：四档与现网 HITL 三档**并存翻译**——不动 `Project/Session.hitl_mode`，`services/autonomy.py` 内翻译三档→四档，`AutonomyPolicy` 新表仅用户显式设置时覆盖。
- [x] **D5**：level 命名 `manual/low/medium/high`；scope 三级**就近覆盖**（agent > stage > project > 默认）；**缺省档 = medium**；stage/agent_role 用空串占位避免 SQLite NULL 致唯一约束失效。
- [x] **D6 = A**：纳入极简 `PlanValidator`（纯结构规则校验：合法阶段键 / 边节点存在 / 无环 / 线性+单层并行 / 工件存在），**非 LLM Critic**，作 `planner.py` 内纯函数；与 P2 完整 Critic 正交。

→ 细化定稿，转开工。**实现顺序**（依赖排序）：① 三实体 + models 登记 → ② stage_map → ③ autonomy → ④ planner+PlanValidator → ⑤ llm.plan_taskgraph(+stub) → ⑥ scheduler 可恢复执行器 → ⑦ state_machine 接 Planner+旁路开关 → ⑧ 判定点改 needs_approval → ⑨ AgentRun 两字段真实收集 → ⑩~⑮ 端点/前端/测试/CI。每步一个 commit，承重点（⑥ 执行器、⑧ 判定点）落库前停下复核。
