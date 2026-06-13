"""AgentRun 观测 API（P1a · 只读：列表 + 详情 · 见 tasks/P1a-AgentRun观测.md）。

P1a 只读：暂停/改输入/重跑属 P1b，本路由不提供写端点。
"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...deps import require_auth
from ...db import get_db
from ...models.entities import AgentRun
from ._common import ok, paged
from ...core.errors import AppError

router = APIRouter(tags=["agent_runs"])


def _dto(r: AgentRun) -> dict:
    return {
        "id": str(r.id),
        "projectId": str(r.project_id),
        "stage": r.stage,
        "agentRole": r.agent_role,
        "inputArtifactIds": r.input_artifact_ids or [],
        "promptSnapshot": r.prompt_snapshot,
        "toolCalls": r.tool_calls or [],
        "outputArtifactId": r.output_artifact_id,
        "status": r.status,
        "autonomyLevel": r.autonomy_level,
        "timing": r.timing,
        "createdAt": r.created_at.isoformat() if r.created_at else None,
        "updatedAt": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.get("/projects/{pid}/agent-runs")
async def lst(
    pid: str,
    status: str | None = None,
    stage: str | None = None,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    q = select(AgentRun).where(AgentRun.project_id == pid).order_by(AgentRun.created_at.desc())
    if status:
        q = q.where(AgentRun.status == status)
    if stage:
        q = q.where(AgentRun.stage == stage)
    return paged([_dto(r) for r in (await db.execute(q)).scalars().all()])


@router.get("/agent-runs/{run_id}")
async def get_one(run_id: str, db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    r = await db.get(AgentRun, run_id)
    if not r:
        raise AppError(404, "agent run not found")
    return ok(_dto(r))
