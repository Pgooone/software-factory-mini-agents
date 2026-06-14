"""黑板服务（P2·A2A）：同项目 Agent 异步留言板。

纯函数式（对齐 services/rtm.py）：``post_message`` 写一条 AgentMessage，
``read_messages`` 按 stage/topic/to_role 过滤读取。供编排层（state_machine）写、
API 层（观测台）读。

expire 坑（同 services/agent_run.py:7-9）：AsyncSession 默认 expire_on_commit=True，
commit 后读 ORM 属性会触发同步 IO 报错。故 post_message 在 commit 前缓存 id 返回。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.entities import AgentMessage


async def post_message(
    db: AsyncSession,
    pid: str,
    *,
    from_role: str,
    topic: str,
    payload: dict,
    stage: str | None = None,
    to_role: str | None = None,
    commit: bool = True,
) -> str:
    """投递一条黑板消息，返回 message id。

    ``commit=False`` 供编排层与本节点其它写操作合并为一次 commit（对齐 rtm.add_edges）。
    ``to_role`` 为空＝广播给同项目全体；指定＝定向。
    """
    msg = AgentMessage(
        project_id=pid,
        stage=stage,
        from_role=from_role,
        to_role=to_role,
        topic=topic,
        payload=payload,
    )
    db.add(msg)
    await db.flush()  # 生成 PK；flush 不 expire，可安全取 id
    mid = str(msg.id)  # commit 前缓存（expire 坑）
    if commit:
        await db.commit()
    return mid


async def read_messages(
    db: AsyncSession,
    pid: str,
    *,
    stage: str | None = None,
    topic: str | None = None,
    to_role: str | None = None,
    include_broadcast: bool = True,
    limit: int = 50,
) -> list[AgentMessage]:
    """读黑板消息（按 project + 可选 stage/topic/to_role 过滤），created_at 倒序。

    ``to_role`` 过滤语义：指定时命中「定向给该角色」∪「广播(to_role IS NULL)」
    （include_broadcast=True 时）——订阅者应同时收到点对点与广播消息。
    """
    q = select(AgentMessage).where(AgentMessage.project_id == pid)
    if stage is not None:
        q = q.where(AgentMessage.stage == stage)
    if topic is not None:
        q = q.where(AgentMessage.topic == topic)
    if to_role is not None:
        if include_broadcast:
            q = q.where((AgentMessage.to_role == to_role) | (AgentMessage.to_role.is_(None)))
        else:
            q = q.where(AgentMessage.to_role == to_role)
    q = q.order_by(AgentMessage.created_at.desc()).limit(limit)
    return list((await db.execute(q)).scalars().all())
