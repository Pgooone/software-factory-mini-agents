"""Critic Agent（P2）：评审产物质量，产出标准化评审结论 + 阈值判定。

业务层薄封装（对称 orchestrator/planner.py 调 llm.plan_taskgraph）：调 core.llm.critique
取 LLM 评分，按 settings.critic_pass_score 判 passed。该阈值与 RTM 覆盖率 0.85 规则门
**独立**（R2-2），绝不复用同一数字。返工编排（state_machine）据此决定是否重做。
"""
from ...config import settings
from ...core.llm import critique


async def review(kind: str, content: str, upstream: str = "") -> dict:
    """评审一份产物，返回 ``{score, passed, issues, suggestions}``。

    passed 以 ``settings.critic_pass_score`` 为准（覆盖 LLM 自评的 passed）——LLM 评分门限
    独立校准，与 RTM 覆盖率 0.85 不复用（R2-2）。score 非法/缺失时按 0.0 处理（保守不通过）。
    """
    verdict = await critique(kind, content, upstream)
    raw_score = verdict.get("score")
    try:
        score = float(raw_score) if raw_score is not None else 0.0
    except (TypeError, ValueError):
        score = 0.0
    return {
        "score": score,
        "passed": score >= settings.critic_pass_score,
        "issues": verdict.get("issues") or [],
        "suggestions": verdict.get("suggestions") or [],
    }
