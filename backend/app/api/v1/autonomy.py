"""自治度策略 AutonomyPolicy API（P1b⑫ · 暴露四档逐项目/阶段/Agent 配置给前端）。

GET 列出该 pid 全部 AutonomyPolicy 行；PUT 按 uq(project_id,scope,stage,agent_role)
upsert。本路由纯增量，不改任何现有路由行为（零回归）。stage/agent_role 用空串占位
（对齐 entities.py:300-301 D5：避免 SQLite NULL 致唯一约束失效）。
"""
from fastapi import APIRouter, Depends, Body
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...deps import require_auth
from ...db import get_db
from ...models.entities import AutonomyPolicy
from ._common import ok
from ...core.errors import AppError

router = APIRouter(tags=["autonomy"])

# 合法取值（与 services/autonomy.py 四档 + entities scope 一致）
_LEVELS = {"manual", "low", "medium", "high"}
_SCOPES = {"project", "stage", "agent"}


def _dto(p: AutonomyPolicy) -> dict:
    return {
        "id": str(p.id),
        "scope": p.scope,
        "stage": p.stage,
        "agentRole": p.agent_role,
        "level": p.level,
    }


@router.get("/projects/{pid}/autonomy-policy")
async def lst(pid: str, db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    """列出该 pid 全部 AutonomyPolicy 行。"""
    rows = (
        await db.execute(
            select(AutonomyPolicy).where(AutonomyPolicy.project_id == pid)
        )
    ).scalars().all()
    return ok([_dto(p) for p in rows])


@router.put("/projects/{pid}/autonomy-policy")
async def upsert(
    pid: str,
    body: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    """upsert 一条策略：按 uq(project_id,scope,stage,agent_role) 查在则更 level、不在则插。

    body：{scope, stage?, agentRole?, level}。scope ∈ project/stage/agent、level ∈
    manual/low/medium/high，非法抛 AppError(422)。stage/agent_role 缺省空串占位（D5）。
    """
    scope = body.get("scope")
    level = body.get("level")
    if scope not in _SCOPES:
        raise AppError(422, f"非法 scope：{scope!r}（须 project/stage/agent）", "VALIDATION_ERROR")
    if level not in _LEVELS:
        raise AppError(422, f"非法 level：{level!r}（须 manual/low/medium/high）", "VALIDATION_ERROR")
    stage = body.get("stage") or ""
    agent_role = body.get("agentRole") or ""
    # scope=stage/agent 必须带对应非空字段，否则 resolve_level 永远命中不上（死行）。
    if scope == "stage" and not stage:
        raise AppError(422, "scope=stage 须提供非空 stage", "VALIDATION_ERROR")
    if scope == "agent" and not agent_role:
        raise AppError(422, "scope=agent 须提供非空 agentRole", "VALIDATION_ERROR")

    existing = (
        await db.execute(
            select(AutonomyPolicy).where(
                AutonomyPolicy.project_id == pid,
                AutonomyPolicy.scope == scope,
                AutonomyPolicy.stage == stage,
                AutonomyPolicy.agent_role == agent_role,
            )
        )
    ).scalars().first()
    if existing:
        existing.level = level
        await db.commit()
        await db.refresh(existing)
        return ok(_dto(existing))
    row = AutonomyPolicy(
        project_id=pid,
        scope=scope,
        stage=stage,
        agent_role=agent_role,
        level=level,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return ok(_dto(row))
