"""Planner：阶段目标 → 动态 TaskGraph 落库（P1b·WBS④ / 细化 D6=A）。

全线第一个「LLM 动态生成 DAG」的增熵组件，故先经 ``PlanValidator`` 纯结构校验，
不合法即拒绝落库（不污染下游执行）。

两部分：
- ``PlanValidator``：纯函数结构校验器（**非 LLM Critic**，D6 定案）。校验 4 项：
  ①每节点 stage ∈ 13-stage 合法键；②每条边 from/to 引用的 node_key 都存在（不孤儿）；
  ③无环（复用 ``dag._toposort`` 环检测）；④线性或单层并行约束。任一项失败抛
  ``AppError(422, ...)``。（E1 决策：依赖唯一真相是 edges；input_artifact_ids 持真
  Artifact.id、plan 时留空、执行器回填，其存在性校验属执行期 ⑦，不在本纯结构校验器内。）
- ``PlannerService``：调 ``llm.plan_taskgraph`` 取图 → ``PlanValidator`` 校验 →
  生成 graph_id → 落 TaskGraphNode/Edge（node_key→id 解析填边的 from/to_node_id）→
  返回落库结果。本批只「生成 + 校验 + 落库」，不执行（执行是后续 ⑥⑦）。

铁律：以 ``重构后/`` 实际源码为准；stub 路径确定性（无随机/外网）。
"""
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.errors import AppError
from ...core.llm import plan_taskgraph
from ...models.base import new_uuid
from ...models.entities import TaskGraphNode, TaskGraphEdge
from .dag import DagScheduler
from .stage_map import STAGE_13


# ---------------------------------------------------------------------------
# PlanValidator：纯结构校验（D6=A，非 LLM Critic）
# ---------------------------------------------------------------------------
class PlanValidator:
    """TaskGraph 纯结构合法性校验器。

    无状态、不碰 DB、不调 LLM。失败一律抛 ``AppError(422, code="VALIDATION_ERROR")``，
    由上层 PlannerService 透传给 FastAPI 全局 handler 返回前端。
    """

    @staticmethod
    def validate(graph: dict) -> None:
        """校验 TaskGraph dict（``{"nodes":[...], "edges":[...]}``）合法性。

        合法返回 None；任一项不通过抛 ``AppError``。空图（nodes=[]/edges=[]）视为合法
        （非 requirement 阶段占位，由调用方决定跳过落库）。
        """
        nodes = graph.get("nodes")
        edges = graph.get("edges")
        if not isinstance(nodes, list) or not isinstance(edges, list):
            raise AppError(422, "TaskGraph 缺少 nodes/edges 列表", "VALIDATION_ERROR")

        # node_key → 集合（顺便校验唯一性，重复 key 会破坏拓扑 code 契约）
        keys: set[str] = set()
        for n in nodes:
            key = n.get("node_key")
            if not key:
                raise AppError(422, "节点缺少 node_key", "VALIDATION_ERROR")
            if key in keys:
                raise AppError(422, f"node_key 重复：{key!r}", "VALIDATION_ERROR")
            keys.add(key)
            # 校验①：stage ∈ 13-stage 合法键（防 LLM 误吐 7 段键/未知键，风险表 line 234）
            if n.get("stage") not in STAGE_13:
                raise AppError(
                    422, f"节点 {key!r} 的 stage {n.get('stage')!r} 不是合法 13-stage 键",
                    "VALIDATION_ERROR",
                )

        # 校验②：每条边 from/to 都引用图内已有节点（不孤儿）
        for e in edges:
            frm, to = e.get("from"), e.get("to")
            if frm not in keys:
                raise AppError(422, f"边 from={frm!r} 引用了不存在的节点", "VALIDATION_ERROR")
            if to not in keys:
                raise AppError(422, f"边 to={to!r} 引用了不存在的节点", "VALIDATION_ERROR")

        # 校验③：无环（复用 dag._toposort 环检测，捕获其 ValueError）
        layers = PlanValidator._toposort_layers(nodes, edges)

        # 校验④：线性或单层并行约束 —— 每一拓扑层至多一个节点（线性），
        # 或全图仅一层（单层并行）。即除「单层并行」外，禁止任何中间层 > 1。
        wide = [i for i, layer in enumerate(layers) if len(layer) > 1]
        if wide and len(layers) > 1:
            raise AppError(
                422,
                f"TaskGraph 超出「线性或单层并行」约束：第 {wide} 层存在并行分支",
                "VALIDATION_ERROR",
            )

    @staticmethod
    def _toposort_layers(nodes: list[dict], edges: list[dict]) -> list[list[str]]:
        """转 deps 后复用 ``DagScheduler._toposort`` 做拓扑分层（有环 → AppError）。

        deps[from]=[to]（from 依赖 to），与契约一致。借 ``_toposort`` 既得环检测又得分层
        （供校验④判断每层宽度），不重造算法（D1 复用面铁律）。
        """
        class _N:  # _toposort 只读 ``.code``，用轻量占位对象即可
            def __init__(self, code: str):
                self.code = code

        tasks = [_N(n["node_key"]) for n in nodes]
        deps: dict[str, list[str]] = {}
        for e in edges:
            deps.setdefault(e["from"], []).append(e["to"])
        sched = DagScheduler(db=None, runner=None)
        try:
            return sched._toposort(tasks, deps)
        except ValueError as ex:  # _toposort 环检测：raise ValueError("DAG has a cycle")
            raise AppError(422, f"TaskGraph 存在环：{ex}", "VALIDATION_ERROR")


# ---------------------------------------------------------------------------
# PlannerService：生成 + 校验 + 落库
# ---------------------------------------------------------------------------
class PlannerService:
    """阶段目标 → TaskGraph 落库（不执行）。

    用法::

        result = await PlannerService(db).plan(pid, "requirement", "生成三件套")
        # result = {"graph_id": ..., "nodes": [TaskGraphNode...], "edges": [TaskGraphEdge...]}
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def plan(
        self,
        project_id: str,
        stage: str,
        goal: str,
        context: dict | None = None,
    ) -> dict:
        """生成并落库一张 TaskGraph，返回 ``{graph_id, nodes, edges}``。

        - 调 ``llm.plan_taskgraph`` 取图（stub 路径确定性）；
        - ``PlanValidator`` 校验，不过抛 AppError（不落库）；
        - 空图（非 requirement 阶段占位）：不落任何行，返回空 graph_id 占位结果；
        - 合法非空图：生成 graph_id，落 TaskGraphNode/Edge，node_key→id 解析填边端点。

        注意 expire_on_commit 坑（agent_run.py:7-9 已踩过）：commit 后不读 ORM 属性，
        故全部 add 后**一次 commit**，并把返回所需的 graph_id/对象引用在 commit 前缓存。
        """
        graph = await plan_taskgraph(stage, goal, context)
        PlanValidator.validate(graph)

        nodes_spec = graph["nodes"]
        edges_spec = graph["edges"]
        if not nodes_spec:
            # 空图（占位）：无图可落，返回空结果（调用方按业务跳过）
            return {"graph_id": "", "nodes": [], "edges": []}

        graph_id = new_uuid()

        # 落节点：node_key → TaskGraphNode（暂存以解析边端点）
        node_by_key: dict[str, TaskGraphNode] = {}
        for spec in nodes_spec:
            node = TaskGraphNode(
                project_id=project_id,
                graph_id=graph_id,
                stage=spec["stage"],
                node_key=spec["node_key"],
                agent_role=spec["agent_role"],
                title=spec["title"],
                input_artifact_ids=list(spec.get("input_artifact_ids") or []),
            )
            self.db.add(node)
            node_by_key[spec["node_key"]] = node
        await self.db.flush()  # 生成节点 PK；flush 不 expire，可安全取 .id 解析边

        # 落边：node_key → node.id 解析填 from/to_node_id
        edge_objs: list[TaskGraphEdge] = []
        for spec in edges_spec:
            edge = TaskGraphEdge(
                project_id=project_id,
                graph_id=graph_id,
                from_node_id=node_by_key[spec["from"]].id,
                to_node_id=node_by_key[spec["to"]].id,
                relation=spec.get("relation", "depends_on"),
            )
            self.db.add(edge)
            edge_objs.append(edge)

        await self.db.commit()
        # commit 后不再读 ORM 属性（expire 坑）；返回 commit 前已建好引用的对象列表
        return {
            "graph_id": graph_id,
            "nodes": list(node_by_key.values()),
            "edges": edge_objs,
        }


# ---------------------------------------------------------------------------
# 关于 input_artifact_ids（E1 决策：edges 为依赖唯一真相）
# ---------------------------------------------------------------------------
# E1 拍板：节点间依赖唯一真相是 edges（from→to 喂 _toposort）。input_artifact_ids
# 持真 Artifact.id，plan 时留空（_stub_plan 产 [] ），由执行器(⑦)在执行期从上游节点
# output_artifact_id 回填。故 PlanValidator（纯函数、不碰 DB）不再校验 input_artifact_ids
# 「图内自洽」；真 Artifact 行存在性校验属执行期 ⑦，不在本纯结构校验器范围。
