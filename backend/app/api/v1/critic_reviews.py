"""Critic 评审观测 API（P2 · 只读：按 run / 按项目查 CriticReview）。"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...deps import require_auth
from ...db import get_db
from ...models.entities import CriticReview
from ._common import paged

router = APIRouter(tags=["critic_reviews"])


def _dto(r: CriticReview) -> dict:
    return {
        "id": str(r.id),
        "projectId": str(r.project_id),
        "agentRunId": r.agent_run_id,
        "artifactId": r.artifact_id,
        # Numeric 读回 Decimal，显式转 float 防 JSON 序列化 TypeError（对抗审查发现）
        "score": float(r.score) if r.score is not None else None,
        "passed": r.passed,
        "issues": r.issues or [],
        "suggestions": r.suggestions or [],
        "round": r.round_no,
        "createdAt": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/agent-runs/{run_id}/reviews")
async def list_by_run(run_id: str, db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    q = (
        select(CriticReview)
        .where(CriticReview.agent_run_id == run_id)
        .order_by(CriticReview.round_no.asc())
    )
    return paged([_dto(r) for r in (await db.execute(q)).scalars().all()])


@router.get("/projects/{pid}/critic-reviews")
async def list_by_project(pid: str, db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    q = (
        select(CriticReview)
        .where(CriticReview.project_id == pid)
        .order_by(CriticReview.created_at.desc())
    )
    return paged([_dto(r) for r in (await db.execute(q)).scalars().all()])
