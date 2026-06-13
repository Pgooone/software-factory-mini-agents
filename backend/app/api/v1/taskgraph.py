"""TaskGraph 任务图 API（P1b⑫ · 暴露 Planner 产物 + 节点级 pause/resume/rerun）。

设计依据（主控定案）：pause/resume/rerun 以 **TaskGraphNode** 为单元（scheduler 的操作
单元）。AgentRun 是观测记录、TaskGraphNode 是执行单元，前端经 node.agent_run_id 关联
二者，故不另设 /agent-runs/{id}/* 别名。resume/rerun 用 session_id=None（无实时 SSE，
REST 轮询消费，沿用 P1a D1）。本路由纯增量，不改任何现有路由行为（零回归）。
"""
from fastapi import APIRouter, Depends, Body
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...deps import require_auth
from ...db import get_db
from ...models.entities import TaskGraphNode, TaskGraphEdge
from ...agents.orchestrator.scheduler import ResumableScheduler
from ...agents.orchestrator.state_machine import Orchestrator
from ._common import ok
from ...core.errors import AppError

router = APIRouter(tags=["taskgraph"])


def _node_dto(n: TaskGraphNode) -> dict:
    return {
        "id": str(n.id),
        "graphId": n.graph_id,
        "nodeKey": n.node_key,
        "stage": n.stage,
        "agentRole": n.agent_role,
        "title": n.title,
        "status": n.status,
        "attempt": n.attempt,
        "inputArtifactIds": n.input_artifact_ids or [],
        "inputSnapshot": n.input_snapshot,
        "agentRunId": n.agent_run_id,
    }


def _edge_dto(e: TaskGraphEdge) -> dict:
    return {
        "id": str(e.id),
        "from": str(e.from_node_id),
        "to": str(e.to_node_id),
        "relation": e.relation,
    }


async def _latest_graph_id(db: AsyncSession, pid: str) -> str | None:
    """取该 pid 最新一张图的 graph_id：按节点 created_at desc 取首个节点所属图。

    无独立 graph 表（graph_id 是软引用归组），故经节点 created_at 倒序定位最新图。
    无任何图返回 None。
    """
    row = (
        await db.execute(
            select(TaskGraphNode.graph_id)
            .where(TaskGraphNode.project_id == pid)
            .order_by(TaskGraphNode.created_at.desc())
            .limit(1)
        )
    ).first()
    return row[0] if row else None


async def _graph_snapshot(db: AsyncSession, graph_id: str) -> dict:
    """按 graph_id 查 nodes/edges，返回 {graphId, nodes:[...], edges:[...]} 快照。"""
    nodes = (
        await db.execute(
            select(TaskGraphNode)
            .where(TaskGraphNode.graph_id == graph_id)
            .order_by(TaskGraphNode.node_key)
        )
    ).scalars().all()
    edges = (
        await db.execute(
            select(TaskGraphEdge).where(TaskGraphEdge.graph_id == graph_id)
        )
    ).scalars().all()
    return {
        "graphId": graph_id,
        "nodes": [_node_dto(n) for n in nodes],
        "edges": [_edge_dto(e) for e in edges],
    }


@router.get("/projects/{pid}/taskgraph")
async def get_taskgraph(
    pid: str,
    graph_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    """取一张任务图：不传 graph_id 取该 pid 最新一张；无图返回空。"""
    gid = graph_id or await _latest_graph_id(db, pid)
    if not gid:
        return ok({"graphId": "", "nodes": [], "edges": []})
    return ok(await _graph_snapshot(db, gid))


@router.post("/projects/{pid}/taskgraph/nodes/{node_id}/pause")
async def pause_node(
    pid: str,
    node_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    """暂停一个 pending/running 节点（终态/已 paused 为 no-op）。

    pause 只置状态、不调 runner，故直接用默认 stub_runner 的 ResumableScheduler 即可。
    返回该节点所在图的最新快照。"""
    sched = ResumableScheduler(db)
    await sched.pause(node_id)  # node 不存在抛 AppError 404（透传）
    node = await db.get(TaskGraphNode, node_id)
    return ok(await _graph_snapshot(db, node.graph_id))


@router.post("/projects/{pid}/taskgraph/nodes/{node_id}/resume")
async def resume_node(
    pid: str,
    node_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    """续跑一个 paused 节点并驱动下游（经 Orchestrator 解析 hitl/level/runner）。

    node 不存在/非 paused/上游未就绪由 ResumableScheduler.resume 抛 AppError(404/409)。
    返回**该节点所在图**的快照（与 pause/rerun 对齐，避免多图时误返最新图）。"""
    await Orchestrator(db).resume_node(node_id)
    node = await db.get(TaskGraphNode, node_id)
    if node is None:  # 防御：resume_node 已对不存在抛 404，此处不应触发
        raise AppError(404, f"TaskGraphNode {node_id} 不存在")
    return ok(await _graph_snapshot(db, node.graph_id))


@router.post("/projects/{pid}/taskgraph/nodes/{node_id}/rerun")
async def rerun_node(
    pid: str,
    node_id: str,
    body: dict = Body(default=None),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    """改输入重跑一个节点（重置目标+脏传播下游 → 驱动重跑）。

    body 可含 {"inputSnapshot": {...}}（编辑后的输入快照，原样写入 node.input_snapshot）。
    node 不存在由 Orchestrator.rerun_node 抛 AppError 404。返回重跑后的图快照。"""
    input_snapshot = (body or {}).get("inputSnapshot")
    await Orchestrator(db).rerun_node(node_id, input_snapshot)
    node = await db.get(TaskGraphNode, node_id)
    if node is None:  # 防御：rerun_node 已对不存在抛 404，此处不应触发
        raise AppError(404, f"TaskGraphNode {node_id} 不存在")
    return ok(await _graph_snapshot(db, node.graph_id))
