"""全部 ORM 实体（与 S2 数据库设计 + M-SET 设置域同源，统一可移植类型）。

设计决策（本地可运行版的契约统一）：
- 设置域采用 M-SET 完整模型（scope/project_id/category/key/value/is_secret 等），
  取代 M1 最小 settings 表，避免两份 settings 定义冲突。
- ``artifact`` 增加 ``status``（draft|finalized），供 M3 定稿使用。
- 新增 ``stage_gate`` 表，承载阶段门/定稿审计（M3 finalize 写入）。
- 不在 SQLite 上施加 CHECK 约束，以容纳委派的 target_type='delegate'/op='invoke' 等。
"""
from datetime import datetime

from sqlalchemy import String, Integer, Numeric, Boolean, Text, JSON, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, PK, FK, created, updated, new_uuid


# ---------------------------------------------------------------------------
# 核心域（S2 数据库设计）
# ---------------------------------------------------------------------------
class Project(Base):
    __tablename__ = "project"
    id: Mapped[str] = PK()
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    current_stage: Mapped[str] = mapped_column(String, default="S0")
    hitl_mode: Mapped[str] = mapped_column(String, default="Semi")
    version: Mapped[int] = mapped_column(Integer, default=1)
    archived_at: Mapped[datetime | None]
    created_at = created()
    updated_at = updated()


class Session(Base):
    __tablename__ = "session"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    parent_session_id: Mapped[str | None] = FK("session.id", ondelete="SET NULL", nullable=True)
    title: Mapped[str | None]
    stage: Mapped[str | None]
    agent: Mapped[str | None]
    hitl_mode: Mapped[str | None]
    delegate_ref: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String, default="active")
    archived_at: Mapped[datetime | None]
    created_at = created()
    updated_at = updated()


class Message(Base):
    __tablename__ = "message"
    id: Mapped[str] = PK()
    session_id: Mapped[str] = FK("session.id")
    role: Mapped[str]
    content: Mapped[str | None] = mapped_column(Text)
    attachments: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String, default="completed")
    created_at = created()


class Artifact(Base):
    __tablename__ = "artifact"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    type: Mapped[str]
    title: Mapped[str]
    stage: Mapped[str | None]
    status: Mapped[str] = mapped_column(String, default="draft")  # draft|finalized
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # 扩展字段：存储参考资料关联（references: string[]）等
    extra: Mapped[dict | None] = mapped_column(JSON, default=None, nullable=True)
    archived_at: Mapped[datetime | None]
    created_at = created()
    updated_at = updated()


class UploadedFile(Base):
    """临时上传文件（T-BE-01）：存于 BLOB_DIR/tmp/{pid}/，7 天后自动清理。"""

    __tablename__ = "uploaded_file"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    name: Mapped[str]                                          # 原始文件名
    path: Mapped[str] = mapped_column(Text)                   # 服务器本地绝对路径
    size: Mapped[int] = mapped_column(Integer, default=0)
    mime_type: Mapped[str] = mapped_column(String, default="application/octet-stream")
    # uploaded → parsing → parsed → finalized
    status: Mapped[str] = mapped_column(String, default="uploaded")
    parsed_artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at = created()


class ArtifactVersion(Base):
    __tablename__ = "artifact_version"
    __table_args__ = (UniqueConstraint("artifact_id", "version", name="uq_artifact_version"),)
    id: Mapped[str] = PK()
    artifact_id: Mapped[str] = FK("artifact.id")
    version: Mapped[int]
    content: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str]
    note: Mapped[str | None]
    created_at = created()


class Task(Base):
    __tablename__ = "task"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    code: Mapped[str | None]
    title: Mapped[str]
    stage: Mapped[str | None]
    status: Mapped[str] = mapped_column(String, default="todo")
    assignee: Mapped[str | None]
    estimate: Mapped[float | None] = mapped_column(Numeric)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at = created()
    updated_at = updated()


class PendingChange(Base):
    __tablename__ = "pending_change"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    target_type: Mapped[str]  # artifact|task|rtm|setting|delegate
    target_id: Mapped[str | None] = mapped_column(String(36))
    op: Mapped[str]  # create|update|delete|invoke
    diff: Mapped[dict] = mapped_column(JSON)
    # Diff 逐块确认（M4 P1-A）：[{id, kind:add|del|mod, tag, lines:[], state:pending|confirmed|rejected}]
    # 编排创建 pending 时计算填入；按块 resolve 端点更新该列；
    # 已有库未含此列时 SQLite create_all 不会自动 ALTER，需删 .db 重建或走幂等 ALTER。
    diff_blocks: Mapped[list | None] = mapped_column(JSON, default=None, nullable=True)
    source_actor: Mapped[str]
    hitl_mode: Mapped[str]
    status: Mapped[str] = mapped_column(String, default="pending")
    created_at = created()


class HitlDecision(Base):
    __tablename__ = "hitl_decision"
    id: Mapped[str] = PK()
    pending_change_id: Mapped[str] = FK("pending_change.id")
    decision: Mapped[str]  # approve|reject|edit_approve
    decided_by: Mapped[str]
    reason: Mapped[str | None]
    edited_diff: Mapped[dict | None] = mapped_column(JSON)
    created_at = created()


class RtmNode(Base):
    __tablename__ = "rtm_node"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_rtm_node_code"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    code: Mapped[str]
    layer: Mapped[str]  # ORD|CRD|PRD|DSG|TASK|CODE|TEST
    title: Mapped[str | None]
    status: Mapped[str | None]
    created_at = created()


class RtmEdge(Base):
    __tablename__ = "rtm_edge"
    __table_args__ = (
        UniqueConstraint("from_node_id", "to_node_id", "relation", name="uq_rtm_edge"),
    )
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    # 约定：from = 下游/子节点（更具体），to = 上游/父节点（其来源），relation='derives'
    from_node_id: Mapped[str] = FK("rtm_node.id")
    to_node_id: Mapped[str] = FK("rtm_node.id")
    relation: Mapped[str] = mapped_column(String, default="derives")
    created_at = created()


class DelegateAudit(Base):
    __tablename__ = "delegate_audit"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    session_id: Mapped[str | None] = FK("session.id", ondelete="SET NULL", nullable=True)
    target: Mapped[str]  # pi_subsession|claude_code|generic_http_agent
    request: Mapped[dict] = mapped_column(JSON)
    response: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="pending")
    latency_ms: Mapped[int | None]
    created_at = created()


class StageGate(Base):
    """阶段门 / 定稿决策记录（M3 finalize 写入）。"""

    __tablename__ = "stage_gate"
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    stage: Mapped[str]
    decision: Mapped[str]  # passed|blocked|finalized
    actor: Mapped[str]
    forced: Mapped[bool] = mapped_column(Boolean, default=False)
    report: Mapped[dict | None] = mapped_column(JSON)
    created_at = created()


# ---------------------------------------------------------------------------
# AgentRun 观测（P1a · 单次 Agent 运行记录）
# ---------------------------------------------------------------------------
class AgentRun(Base):
    """单次 Agent 运行的观测记录（P1a：AgentRun 一等实体）。

    在 P0 现有「顺序执行 material/requirement」之上**旁路**记录每次 Agent 执行，
    供观测台只读展示。``tool_calls`` / ``prompt_snapshot`` 在 P1a 为降级字段
    （详见 tasks/P1a-AgentRun观测.md D3），真实收集留 P1b。
    ``output_artifact_id`` 用软引用 String(36)（先落库 running、产出后回填，失败不级联删）。
    """

    __tablename__ = "agent_run"
    __table_args__ = (Index("idx_agent_run_proj", "project_id", "stage", "created_at"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    stage: Mapped[str | None]
    agent_role: Mapped[str]
    input_artifact_ids: Mapped[list] = mapped_column(JSON, default=list)
    prompt_snapshot: Mapped[str | None] = mapped_column(Text)
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    output_artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending|running|succeeded|failed|cancelled
    autonomy_level: Mapped[str] = mapped_column(String, default="semi")
    timing: Mapped[dict | None] = mapped_column(JSON, default=None, nullable=True)
    created_at = created()
    updated_at = updated()


# ---------------------------------------------------------------------------
# P1b · Planner 任务图 + 四档自治度（细化 tasks/P1b-Planner与自治度.md，D1~D6 定案）
# ---------------------------------------------------------------------------
class TaskGraphNode(Base):
    """Planner 产出的任务图节点 —— DagScheduler 的持久化建模层（细化 D2=A）。

    独立于已被「需求生成 5 步进度条」占用的 ``Task`` 表（state_machine.py:318-410）。
    ``status`` 落库本身即 checkpoint（细化 D1=B）：可恢复执行器 ``orchestrator/scheduler.py``
    按 status 重建未完成集合，支撑挂起 / 单步 / 改输入重跑（承接 R1-1）。
    ``stage`` 存 13-stage key（细化 D3）；``node_key`` 充当拓扑 code 喂 ``dag._toposort``。
    ``input_snapshot`` 承载「改输入重跑」的可编辑输入；``agent_run_id`` 软引用本节点执行的
    AgentRun（挂钩 P1a 观测）。
    """

    __tablename__ = "task_graph_node"
    __table_args__ = (
        UniqueConstraint("graph_id", "node_key", name="uq_taskgraph_node"),
        Index("idx_taskgraph_node_proj", "project_id", "graph_id"),
    )
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    graph_id: Mapped[str] = mapped_column(String(36))  # 同图归组（软引用，无独立 graph 表）
    stage: Mapped[str | None]  # 13-stage key（D3）
    node_key: Mapped[str]  # 图内唯一逻辑标识，充当拓扑 code（dag.py:18 t.code）
    agent_role: Mapped[str]
    title: Mapped[str]
    input_artifact_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending|running|paused|succeeded|failed|cancelled
    input_snapshot: Mapped[dict | None] = mapped_column(JSON, default=None, nullable=True)  # 改输入重跑可编辑输入
    attempt: Mapped[int] = mapped_column(Integer, default=0)  # 重跑代次
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # 软引用 AgentRun
    created_at = created()
    updated_at = updated()


class TaskGraphEdge(Base):
    """任务图依赖边（细化 D2）。约定 from 依赖 to；转 deps 时 deps[from.node_key]=[to.node_key]。"""

    __tablename__ = "task_graph_edge"
    __table_args__ = (
        UniqueConstraint("from_node_id", "to_node_id", name="uq_taskgraph_edge"),
    )
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    graph_id: Mapped[str] = mapped_column(String(36))  # 同图归组
    from_node_id: Mapped[str] = FK("task_graph_node.id")
    to_node_id: Mapped[str] = FK("task_graph_node.id")
    relation: Mapped[str] = mapped_column(String, default="depends_on")
    created_at = created()


class AutonomyPolicy(Base):
    """四档自治度策略：逐项目 · 逐阶段 · 逐 Agent（细化 D4=B / D5）。

    与现网 HITL 三档**并存翻译**（D4=B）：不动 ``Project/Session.hitl_mode`` 跨栈硬契约，
    ``services/autonomy.py`` 在三档之上翻译四档，本表仅用户**显式设置**时覆盖默认。
    解析按特异性 agent > stage > project 就近回退（D5 就近覆盖）。
    ``stage``/``agent_role`` 用空串占位 —— 避免 SQLite 中 NULL 致唯一约束失效（D5）。
    """

    __tablename__ = "autonomy_policy"
    __table_args__ = (
        UniqueConstraint("project_id", "scope", "stage", "agent_role", name="uq_autonomy_policy"),
        Index("idx_autonomy_lookup", "project_id", "scope"),
    )
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    scope: Mapped[str]  # project|stage|agent
    stage: Mapped[str] = mapped_column(String, default="")  # scope=stage/agent 时填 13-key；空串占位
    agent_role: Mapped[str] = mapped_column(String, default="")  # scope=agent 时填；空串占位
    level: Mapped[str] = mapped_column(String, default="medium")  # manual|low|medium|high（D5）
    created_at = created()
    updated_at = updated()


# ---------------------------------------------------------------------------
# P2 · Critic 评审 + 返工环 + 黑板 A2A（tasks/P2-Critic与黑板.md，D7/D8 定案）
# ---------------------------------------------------------------------------
class CriticReview(Base):
    """Critic 评审记录（P2·评审 + 返工环，D7）。

    旁路观测：``agent_run_id`` / ``artifact_id`` 用软引用 String(36)（与 AgentRun 同精神，
    不级联删——返工会重跑替换被评审的 run/artifact，评审历史须留存）。
    ``score`` 为 LLM 评分 0~1，通过阈值是独立的 ``critic_pass_score``（config.py），
    **绝不复用** RTM 覆盖率门限 0.85（R2-2）。``round_no`` 是返工代次（列名避 SQL round）。
    """

    __tablename__ = "critic_review"
    __table_args__ = (Index("idx_critic_review_run", "agent_run_id", "round_no"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # 软引用 AgentRun
    artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # 软引用被评审工件
    score: Mapped[float | None] = mapped_column(Numeric, nullable=True)  # LLM 评分 0~1
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    issues: Mapped[list] = mapped_column(JSON, default=list)  # [{severity, message, ...}]
    suggestions: Mapped[list] = mapped_column(JSON, default=list)  # [str | {...}]
    round_no: Mapped[int] = mapped_column(Integer, default=1)  # 返工代次（避 SQL 关键字 round）
    created_at = created()


class AgentMessage(Base):
    """黑板消息（P2·黑板 A2A，D8）：同项目内 Agent 异步留言，供后续 Agent 读取影响产出。

    纯追加表（无 updated_at，对齐 Message/DelegateAudit）。``to_role`` 空＝广播给全体；
    指定＝定向。``payload`` 结构化落 JSON。按 (project_id, stage, topic) 检索。
    ``stage`` 存 13-stage key（与 AgentRun.stage / TaskGraphNode.stage 同源）。
    """

    __tablename__ = "agent_message"
    __table_args__ = (Index("idx_agent_message_lookup", "project_id", "stage", "topic"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    stage: Mapped[str | None]  # 13-stage key
    from_role: Mapped[str]  # 如 agent:critic / agent:requirement
    to_role: Mapped[str | None]  # 空＝广播；指定＝定向
    topic: Mapped[str]  # 主题键，黑板订阅维度
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # 结构化消息体
    created_at = created()


# ---------------------------------------------------------------------------
# 通知中心（M4 P2 5.1）
# ---------------------------------------------------------------------------
class Notification(Base):
    """通知（task / stage / artifact / crosscut / system 五分组）。"""

    __tablename__ = "notification"
    __table_args__ = (Index("idx_notification_proj", "project_id", "read", "created_at"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str] = FK("project.id")
    group: Mapped[str]  # task | stage | artifact | crosscut | system
    severity: Mapped[str] = mapped_column(String, default="info")  # info|success|warning|error
    title: Mapped[str]
    summary: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None]
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at = created()


# ---------------------------------------------------------------------------
# 设置域（M-SET 完整 6 类 + 端点 + 会话覆盖 + 审计）
# ---------------------------------------------------------------------------
class Setting(Base):
    __tablename__ = "settings"
    __table_args__ = (
        UniqueConstraint("scope", "project_id", "category", "key", name="uq_setting"),
        Index("idx_settings_lookup", "scope", "project_id", "category"),
    )
    id: Mapped[str] = PK()
    scope: Mapped[str] = mapped_column(String, default="global")  # global|project
    project_id: Mapped[str | None] = FK("project.id", nullable=True)
    category: Mapped[str]  # model|hitl|kb|sandbox|endpoint|general
    key: Mapped[str]
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at = updated()


class Endpoint(Base):
    __tablename__ = "endpoints"
    __table_args__ = (Index("idx_endpoints_proj", "project_id", "kind"),)
    id: Mapped[str] = PK()
    project_id: Mapped[str | None] = FK("project.id", nullable=True)
    kind: Mapped[str]  # llm|delegate|kb
    name: Mapped[str]
    base_url: Mapped[str | None]
    model: Mapped[str | None]
    api_key_cipher: Mapped[str | None] = mapped_column(Text)  # AES-256-GCM base64
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at = created()


class SessionSettingOverride(Base):
    __tablename__ = "session_setting_override"
    __table_args__ = (
        UniqueConstraint("session_id", "category", "key", name="uq_session_override"),
    )
    id: Mapped[str] = PK()
    session_id: Mapped[str] = FK("session.id")
    category: Mapped[str]
    key: Mapped[str]
    value: Mapped[dict] = mapped_column(JSON)
    created_at = created()


class SettingAudit(Base):
    __tablename__ = "setting_audit"
    __table_args__ = (Index("idx_setting_audit_proj", "project_id", "created_at"),)
    id: Mapped[str] = PK()
    scope: Mapped[str | None]
    project_id: Mapped[str | None] = mapped_column(String(36))
    session_id: Mapped[str | None] = mapped_column(String(36))
    category: Mapped[str | None]
    key: Mapped[str | None]
    old_value: Mapped[dict | None] = mapped_column(JSON)
    new_value: Mapped[dict | None] = mapped_column(JSON)
    actor: Mapped[str]
    created_at = created()


# ---------------------------------------------------------------------------
# 各阶段 Agent Prompt 配置（复用 Artifact(type=agent_prompt)+ArtifactVersion 存多版本）
# ---------------------------------------------------------------------------
class AgentPromptBinding(Base):
    """各阶段 Agent 子槽位的「当前 Prompt 版本」绑定。

    - 多版本 = 该 Artifact 的多条 ArtifactVersion；version=1/author=system 为系统默认（只读）。
    - current_version 指针指向「当前生效」版本（与 Artifact.current_version=最高版号 区分）。
    - 全局共享：project_id 指向自动创建的容器项目（见 services/prompt_seed）。
    - 新表，create_all 自动建；复用 ArtifactVersion.note 存版本名，无新列、无需 ALTER。
    """

    __tablename__ = "agent_prompt_binding"
    __table_args__ = (
        UniqueConstraint("project_id", "agent_slot", name="uq_agent_prompt_binding"),
    )
    id: Mapped[str] = PK()
    project_id: Mapped[str | None] = FK("project.id", nullable=True)
    # material.file_parse | material.content_parse | requirement.{crd,prd,rtm}
    agent_slot: Mapped[str]
    artifact_id: Mapped[str] = FK("artifact.id")
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at = created()
    updated_at = updated()
