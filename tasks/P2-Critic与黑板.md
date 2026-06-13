# P2·Critic 评审 + 返工环 + 黑板 A2A

> 本文件忠实复刻《Phase 细化工作簿》P2 定稿 v1 + 进度字段；文末「⚠️ 评审发现与修正」为本轮源码核对后**追加**内容，不改写冻结基线。
> 冻结基线出处：《子页 E·分期重构路线图》Phase 2。
> 细化状态：✅ 已定稿 v1 · 2026-06-11（评审通过，待 P1 完成后开工）。

## 状态
- [ ] **本 Phase 整体完成**
- 当前状态：未开始
- 前置依赖：P1 完成（AgentRun / 观测台 / 自治度）
- 阻塞下游：P3–P5 依赖 P2（Critic 评审 / 返工 / 黑板）

---

## 1. 范围与不做项
- **做项**：
  - ① 新增 Critic Agent（LLM 评审产物质量，输出结构化评分 0–1 + 问题清单 + 修改建议），与既有规则型 stage gate（selfcheck/RTM≥0.85）**互补而非替代**；
  - ② 返工环：Critic 不通过即自动回退产出 Agent 重做，复用 `policy.py` 的 RetryPolicy/EscalateToHitl（超预算升级人工）；
  - ③ 黑板/A2A：新增 `AgentMessage` 作为共享黑板，Agent 间异步交换中间结论而非直连。
- **不做项**：不改阶段集、不做 P3+ 阶段真 Agent 化、不动既有能力进化双环（capability.py 已实现 ≥0.85 + 回滚）。

## 2. 任务分解（WBS · 可勾选）
- [ ] ① Critic Agent（prompt + 评分 schema：score / issues / suggestions / passed）
- [ ] ② CriticReview 落库并与 AgentRun 关联
- [ ] ③ 返工编排：在 state_machine 产物生成后插入 Critic 关卡，failed → 重跑（`max_rework_rounds` 默认 2），超限 → EscalateToHitl
- [ ] ④ 黑板 AgentMessage + 读写 API
- [ ] ⑤ SSE 增 `critic.review` / `rework.*` 事件（入白名单）
- [ ] ⑥ 前端观测台展示评分与返工轨迹、黑板消息流

## 3. 涉及代码模块 / 文件清单
- 后端：`app/agents/critic/`（新增 agent.py + prompt）、`orchestrator/state_machine.py`（插入 Critic 关卡 + 返工）、`orchestrator/policy.py`（复用 RetryPolicy/EscalateToHitl）、`models/entities.py`（CriticReview/AgentMessage）、`app/services/blackboard.py`（新增）、`app/api/v1/`（review/blackboard 路由）、`app/core/events.py`（事件白名单）。
- 前端：观测台组件 + stores。

## 4. 接口契约变更
- 新增 `GET /api/v1/agent-runs/{id}/reviews`、`GET /api/v1/projects/{pid}/blackboard`（按 stage/topic 过滤）、`POST /internal/blackboard`。
- SSE 新增 `critic.review.created` / `rework.started` / `rework.exhausted`（显式扩展七类白名单 + 更新文档）。

## 5. 数据模型变更
- `CriticReview`（id/agentRunId/artifactId/score/issues/suggestions/passed/round/createdAt）。
- `AgentMessage`（id/projectId/stage/fromRole/toRole?/topic/payload/createdAt）。
- 复用 AgentRun（P1）/Artifact/HitlDecision/StageGate。

## 6. 验收标准 / DoD（可勾选）
- [ ] 受控产物经 Critic 产出可见评分 + 问题清单
- [ ] 不达标自动触发返工且观测台可见轨迹
- [ ] 超最大轮次升级 HITL
- [ ] 黑板消息可被同项目其它 Agent 读取并影响后续产出
- [ ] 既有规则型 stage gate（RTM≥0.85）独立仍有效，Critic 为附加层不破坏既有门禁

## 7. 测试与验证方法（可勾选）
- [ ] 评分 schema 校验单测
- [ ] 返工轮次/升级分支单测（含 EscalateToHitl）
- [ ] 黑板读写并发单测
- [ ] SSE 新事件契约测试
- [ ] 观测台前端冒烟

## 8. 风险与回滚方案
- Critic 抖动/误杀 → 评分阈值 + 人工兜底 + 返工硬上限。
- 黑板膨胀 → 按 project+stage 分区 + 分页 + 仅存引用。
- 新事件破坏七类约束 → 显式扩展白名单。
- 回滚开关：`critic.enabled` / `rework.enabled` 默认可关，关闭即回退 P1 行为。

## 9. 依赖
- P1 完成（AgentRun/观测台/自治度）；policy.py（已存在重试升级）；LLM 端点（DeepSeek/OpenAI 兼容）；FastAPI/SQLAlchemy/Pydantic。

## 10. 预估工作量
- **大**（Critic + 返工编排 + 黑板 + 前端轨迹）。

---

## ⚠️ 评审发现与修正（2026-06-13 源码核对追加 · 不属冻结基线）

> 已核实 `policy.py:19-30`（`run_with_policy` 原样重试同一 `coro_factory` + `EscalateToHitl`）。

### R2-1【严重】policy.py 的「重试」≠ 返工，复用要分清
- **问题**：`run_with_policy` 是**原样重试同一个 `coro_factory`**（带退避，超预算抛 `EscalateToHitl`）。而返工需要**带 Critic 反馈改输入后重跑**，二者机制不同。
- **修正**：[ ] 明确「复用」只取**预算上限 + `EscalateToHitl` 升级**两个概念；返工的「反馈注入 + 重新构造输入」是**新增逻辑**，不要套 `run_with_policy` 的原样重试。

### R2-2【中】「0.85」语义被偷换，Critic 阈值必须独立校准
- **问题**：现网 0.85 是**规则型 RTM 覆盖率**（确定、可复现，见 `services/rtm.py` / `selfcheck.py`）。本 Phase 把「0.85」复用为 **LLM Critic 评分**门限——LLM 的 0.85 未经校准、不可复现、与覆盖率语义无关。复用同一数字会误导。
- **修正**：
  - [ ] Critic 通过阈值**单独命名、单独校准**（如 `critic_pass_score`），文档显式区别于 RTM 0.85；
  - [ ] 规则门（RTM≥0.85）与 Critic 评分门**并存且独立**，任一不过都拦截，不互相顶替。

### R2-3【参考】极简 Critic 可前移（见 P1 R1-3）
- 若 P1 已前移极简校验给 Planner 兜底，本 Phase 的 Critic 为其**完整化**；注意避免重复实现，复用同一评分 schema 与事件。
