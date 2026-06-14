"""黑板 A2A API（P2）：项目内读取黑板消息 + 内部投递。"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ...deps import require_auth
from ...db import get_db
from ...services.blackboard import post_message, read_messages
from ._common import ok, paged

router = APIRouter(tags=["blackboard"])


def _dto(m) -> dict:
    return {
        "id": str(m.id),
        "projectId": str(m.project_id),
        "stage": m.stage,
        "fromRole": m.from_role,
        "toRole": m.to_role,
        "topic": m.topic,
        "payload": m.payload,
        "createdAt": m.created_at.isoformat() if m.created_at else None,
    }


@router.get("/projects/{pid}/blackboard")
async def lst(
    pid: str,
    stage: str | None = None,
    topic: str | None = None,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    msgs = await read_messages(db, pid, stage=stage, topic=topic)
    return paged([_dto(m) for m in msgs])


@router.post("/internal/blackboard")
async def post(body: dict, db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    """内部投递一条黑板消息。body: {projectId, fromRole, topic, payload, stage?, toRole?}"""
    mid = await post_message(
        db,
        body["projectId"],
        from_role=body["fromRole"],
        topic=body["topic"],
        payload=body.get("payload") or {},
        stage=body.get("stage"),
        to_role=body.get("toRole"),
    )
    return ok({"id": mid})
