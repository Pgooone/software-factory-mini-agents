"""四档自治度逐动作分级（P1b·WBS③ · 细化 D4=B / D5）。

与现网 HITL 三档**并存翻译**（D4=B）：不动 ``Project/Session.hitl_mode`` 跨栈硬契约，
本模块在三档之上提供四档语义。``AutonomyPolicy`` 新表仅用户**显式设置**时覆盖默认。

本模块是**纯逻辑 + 枚举**：不 import app 启动链、不接线 state_machine/delegate（接线是
后续 WBS⑧）。仅交付可被纯单测验证的查表函数。

四档逐动作分级规则（细化 D4 权威，文档子页 C.md:39-44）：
- ``manual``  全手动：每步都要批准（推广 delegate/service.py:39 范式到每个动作）。
- ``low``     低：阶段内自治，仅两类审批 —— 阶段跳转 + 敏感工具。
- ``medium``  中：护栏内自治，仅两类介入 —— 门禁不绿 + Critic 报警（Critic 是 P2 留位）。
- ``high``    高：等价现网 Auto，跳过一切审批。

缺省档 = ``medium``（细化 D5：保持"默认要人看门禁"的安全姿态，对齐现网默认 Semi）。
"""
from __future__ import annotations

from typing import Literal

# ---------------------------------------------------------------------------
# 四档自治度（细化 D5 命名）。与现网 HITL 三档并存，不取代（D4=B）。
# ---------------------------------------------------------------------------
AutonomyLevel = Literal["manual", "low", "medium", "high"]

# 缺省档：无任何 AutonomyPolicy 命中时回退此档（细化 D5：缺省 medium）。
DEFAULT_LEVEL: AutonomyLevel = "medium"


# ---------------------------------------------------------------------------
# 动作类型（敏感动作全集，来源逐条取证；细化 D4:47 五值命名权威）。
#   stage_advance  阶段跳转    —— gates.py:12 try_advance（低档需审批）
#   sensitive_tool 敏感工具    —— delegate/service.py:22,39（唯一 Manual 阻断点）
#                                 + finalize.py:17 force 覆盖门禁 + skill_change（C.md:42）
#   gate_check     门禁校验    —— gates.py:19 allGreen=False 分支（中档介入）
#   critic_alert   Critic 报警 —— P2 才有，P1b 留扩展位恒不触发（D4:43 中档第 2 类）
#   normal_write   普通写动作  —— state_machine.py:563/571 工件落库（普通动作，永不需审批）
# ---------------------------------------------------------------------------
ActionKind = Literal[
    "stage_advance",
    "sensitive_tool",
    "gate_check",
    "critic_alert",
    "normal_write",
]


# ---------------------------------------------------------------------------
# 真值表：needs_approval[level][action] -> bool（细化 D4 第 41-44 行权威）。
#   manual = 所有 action 都要批准
#   low    = 仅 stage_advance + sensitive_tool
#   medium = 仅 gate_check + critic_alert（门禁不绿 / Critic 报警）
#   high   = 全 False（等价 Auto）
# ---------------------------------------------------------------------------
_APPROVAL_TABLE: dict[AutonomyLevel, dict[ActionKind, bool]] = {
    "manual": {
        "stage_advance": True,
        "sensitive_tool": True,
        "gate_check": True,
        "critic_alert": True,
        "normal_write": True,
    },
    "low": {
        "stage_advance": True,
        "sensitive_tool": True,
        "gate_check": False,
        "critic_alert": False,
        "normal_write": False,
    },
    "medium": {
        "stage_advance": False,
        "sensitive_tool": False,
        "gate_check": True,
        "critic_alert": True,
        "normal_write": False,
    },
    "high": {
        "stage_advance": False,
        "sensitive_tool": False,
        "gate_check": False,
        "critic_alert": False,
        "normal_write": False,
    },
}


def needs_approval(level: AutonomyLevel, action: ActionKind) -> bool:
    """给定自治档位与动作类型，判定该动作是否需要人工批准（纯函数查表）。

    未登记的 level/action 抛 ValueError（防 typo 静默放行的安全姿态）。
    """
    try:
        return _APPROVAL_TABLE[level][action]
    except KeyError as e:  # noqa: BLE001 - 转成显式错误便于排查
        raise ValueError(f"未知自治度档位或动作类型: level={level!r} action={action!r}") from e


# ---------------------------------------------------------------------------
# 三档 ↔ 四档并存翻译（细化 D4=B）。仅提供翻译，**不改动任何现网 hitl_mode 字段/调用**。
#   Auto -> high、Semi -> medium、Manual -> manual
# ---------------------------------------------------------------------------
_HITL_TO_LEVEL: dict[str, AutonomyLevel] = {
    "Auto": "high",
    "Semi": "medium",
    "Manual": "manual",
}
# 反向：四档 -> 三档（low 无对应三档，归并到 Semi —— 阶段内自治仍属"半自动"语义）。
_LEVEL_TO_HITL: dict[AutonomyLevel, str] = {
    "high": "Auto",
    "medium": "Semi",
    "low": "Semi",
    "manual": "Manual",
}


def from_hitl_mode(hitl_mode: str | None) -> AutonomyLevel:
    """现网 HITL 三档 -> 四档自治度（Auto→high / Semi→medium / Manual→manual）。

    None 或未知值回退缺省档 medium（对齐现网 hitl 缺省 Semi≈medium）。
    """
    if not hitl_mode:
        return DEFAULT_LEVEL
    return _HITL_TO_LEVEL.get(hitl_mode, DEFAULT_LEVEL)


def to_hitl_mode(level: AutonomyLevel) -> str:
    """四档自治度 -> 现网 HITL 三档（high→Auto / medium·low→Semi / manual→Manual）。

    low 无对应三档，归并到 Semi。未知 level 回退 Semi。
    """
    return _LEVEL_TO_HITL.get(level, "Semi")


# ---------------------------------------------------------------------------
# scope 就近覆盖解析（细化 D5 选项 1：agent > stage > project > 默认 medium）。
# **不取最严 min**（D5 已否决选项 2）。
#
# policies 入参形态：list[AutonomyPolicy 实体或等价 dict]，每项需含
# ``scope`` (project|stage|agent) / ``stage`` (13-key 或空串) / ``agent_role``
# (角色或空串) / ``level`` (manual|low|medium|high) 四个字段（对齐 entities.py
# AutonomyPolicy:299-302）。dict 与 ORM 实体均可（用 _attr 兼容取值）。
# ---------------------------------------------------------------------------
def _attr(policy: object, name: str) -> str | None:
    """从 ORM 实体或 dict 统一取字段值（兼容两种入参形态）。"""
    if isinstance(policy, dict):
        return policy.get(name)
    return getattr(policy, name, None)


# ---------------------------------------------------------------------------
# 既有 HITL 判定点桥接（P1b·WBS⑧）。把四档自治接进既有 HITL 判定点，
# **零回归优先**：无任何 AutonomyPolicy 行时，与改动前的三档判定字节级等价。
#
# 设计依据（细化 D4=B 并存翻译 + 零回归铁律）：
#   - 有 AutonomyPolicy 行 → 走四档：resolve_level + needs_approval（policy 显式
#     设置时才覆盖现网默认行为）。
#   - 无 AutonomyPolicy 行 → **不走四档翻译**，直接按 action 复刻既有三档 if 条件，
#     保证字节级等价（严禁 Semi→medium 后再 needs_approval，否则 Semi 的工件
#     pending 会被 medium 丢掉 → 回归）。
# ---------------------------------------------------------------------------
async def effective_approval(
    db,
    pid: str,
    action: ActionKind,
    hitl_mode: str | None,
    *,
    stage: str | None = None,
    agent_role: str | None = None,
) -> bool:
    """判定既有 HITL 判定点是否需要人工批准（四档桥接，零回归回落三档）。

    - 查该 pid 的 ``AutonomyPolicy`` 行。
      - **有行**：level = resolve_level(rows, agent_role, stage)，return
        needs_approval(level, action)（四档生效，覆盖现网默认）。
      - **无行**：回落既有三档语义（字节级等价现网），按 action 映射：
        - ``normal_write``   → hitl_mode in ("Semi","Manual")  # 同 _save_requirement 现行 if
        - ``sensitive_tool`` → hitl_mode == "Manual"            # 同 delegate Manual 阻断
        - 其它 action（本步未接）→ 保守 False。

    纯桥接：不改动任何现网 ``hitl_mode`` 字段。async + db 查询（policies 入库为空是常态）。
    """
    # 延迟 import：避免与 entities 形成顶层循环依赖，且默认无 policy 时此查询仍需执行。
    from sqlalchemy import select
    from ..models.entities import AutonomyPolicy

    policies = (
        await db.execute(select(AutonomyPolicy).where(AutonomyPolicy.project_id == pid))
    ).scalars().all()

    # 门控以「该语境**有匹配 policy**」为准（非「全表非空」）——传 default=None，
    # 区分「无匹配」与「显式 medium」，修复 H1：存在不匹配 scope=stage/agent policy 时
    # 不应误落 medium 而丢掉 Semi 的工件 pending / Manual 的 delegate 阻断（回归）。
    level = resolve_level(policies, agent_role=agent_role, stage=stage, default=None)
    if level is not None:
        return needs_approval(level, action)

    # 无匹配 policy（含全表为空）：字节级等价现网三档（零回归铁律）。
    if action == "normal_write":
        return hitl_mode in ("Semi", "Manual")
    if action == "sensitive_tool":
        return hitl_mode == "Manual"
    return False


def resolve_level(
    policies: list,
    *,
    agent_role: str | None = None,
    stage: str | None = None,
    default: "AutonomyLevel | None" = DEFAULT_LEVEL,
) -> "AutonomyLevel | None":
    """从 AutonomyPolicy 列表按特异性就近覆盖解析出生效档位。

    优先级（就近覆盖，更具体者胜）：
      1) scope=agent 且 agent_role 命中
      2) scope=stage 且 stage 命中
      3) scope=project（项目级兜底）
      4) 都无匹配 -> ``default``（缺省 DEFAULT_LEVEL=medium）

    匹配以传入的 ``agent_role`` / ``stage`` 为准；policies 中 stage/agent_role
    用空串占位（D5），故只在传参非空时才尝试对应 scope。

    传 ``default=None`` 可区分「无任何匹配」与「显式命中 medium」——调用方据返回
    None 回落到别的语义（如 effective_approval 回落三档、run_planned_stage 回落
    from_hitl_mode），避免「存在不匹配 policy 时误落 medium」的回归（P1b⑧ H1）。
    """
    agent_hit: AutonomyLevel | None = None
    stage_hit: AutonomyLevel | None = None
    project_hit: AutonomyLevel | None = None

    for p in policies:
        scope = _attr(p, "scope")
        level = _attr(p, "level")
        if not level:
            continue
        if scope == "agent" and agent_role and _attr(p, "agent_role") == agent_role:
            agent_hit = level  # type: ignore[assignment]
        elif scope == "stage" and stage and _attr(p, "stage") == stage:
            stage_hit = level  # type: ignore[assignment]
        elif scope == "project":
            project_hit = level  # type: ignore[assignment]

    return agent_hit or stage_hit or project_hit or default
