"""13-stage ↔ 7 段 STAGE_FLOW 映射（P1b·WBS② / D3）。

后端历史上并存三套阶段键且无映射表（详见 P1b 细化 D3）：
- 门禁 ``gates.STAGE_FLOW`` 实为 7 段（含 S0），严格邻接推进；
- 前端 ``frontend/src/lib/stages.ts`` 的 ``STAGES`` 为 13 项（标准键唯一权威）；
- 实体 ``Artifact.stage`` 写细粒度业务名（material/requirement/agent_config/capability）。

D3 定案：实体 / Planner / AgentRun 统一存 13-stage key，门禁入口经 ``to_flow``
归一到 7 段后再比对 ``STAGE_FLOW``。本模块即该归一层。

P1b 只硬化 material / requirement / design 三项映射；其余 8 个占位 13-stage
预登记但映射留空（None），待 P3-P5 真 Agent 化时确认（避免投机误冻结）。
"""
from ...core.errors import AppError
from .gates import STAGE_FLOW

# 13-stage 标准键（逐字对齐 frontend/src/lib/stages.ts:31-43 的 key，顺序一致）。
# 这是 13-stage 标准键的唯一权威镜像；任一侧改动须同步另一侧。
STAGE_13: tuple[str, ...] = (
    "material",     # 1 资料
    "requirement",  # 2 需求
    "design",       # 3 设计
    "develop",      # 4 开发
    "review",       # 5 审查
    "unit-test",    # 6 单测
    "integration",  # 7 集测
    "deploy",       # 8 部署
    "system-test",  # 9 系测
    "converge",     # 10 收敛
    "release",      # 11 发布
    "operate",      # 12 运维
    "feedback",     # 13 反馈
)

# 13-stage → 7 段 STAGE_FLOW 映射。
# 值为 None 表示「占位、待 P3-P5 确认」——禁止误冻结，遇到时由 to_flow 抛 422。
# 已硬化三项依据：
# - material → material        （selfcheck.py:12 / gates.STAGE_FLOW 同名）
# - requirement → requirement  （selfcheck.py:13 / gates.STAGE_FLOW 同名）
# - design → S2_design         （finalize.py:39 requirement→S2_design 为基准）
STAGE_13_TO_FLOW: dict[str, str | None] = {
    "material": "material",
    "requirement": "requirement",
    "design": "S2_design",
    "develop": None,
    "review": None,
    "unit-test": None,
    "integration": None,
    "deploy": None,
    "system-test": None,
    "converge": None,
    "release": None,
    "operate": None,
    "feedback": None,
}


def to_flow(stage: str) -> str:
    """把任意阶段键归一为 7 段 STAGE_FLOW 键（幂等）。

    - 传入已是 7 段 STAGE_FLOW 键（如 "S0"/"requirement"/"S2_design"）：原样返回
      （幂等——这是门禁收口不破坏现有行为的前提，当前到达门禁的都是 7 段键）。
    - 传入 13-stage 键且已硬化：返回对应 7 段键。
    - 传入 13-stage 占位键（映射为 None，待 P3-P5 确认）：抛 422（禁止误冻结）。
    - 传入未知键：抛 422（对齐 gates.py:14 既有「unknown stage」422 行为）。
    """
    # 幂等：7 段键原样返回（material/requirement 落在两套交集，由本分支接管，返回值不变）
    if stage in STAGE_FLOW:
        return stage
    mapped = STAGE_13_TO_FLOW.get(stage)
    if mapped is not None:
        return mapped
    if stage in STAGE_13_TO_FLOW:
        # 占位条目：登记在册但 7 段映射待 P3-P5 确认
        raise AppError(
            422, f"stage {stage!r} 的 7 段映射待 P3-P5 确认", "GATE_BLOCKED"
        )
    raise AppError(422, f"unknown stage {stage!r}", "GATE_BLOCKED")
