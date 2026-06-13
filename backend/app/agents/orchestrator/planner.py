"""Planner：阶段目标 → 动态 TaskGraph 落库（P1b·WBS④ / 细化 D6=A）。

全线第一个「LLM 动态生成 DAG」的增熵组件，故先经 ``PlanValidator`` 纯结构校验，
不合法即拒绝落库（不污染下游执行）。

两部分：
- ``PlanValidator``：纯函数结构校验器（**非 LLM Critic**，D6 定案）。校验 5 项：
  ①每节点 stage ∈ 13-stage 合法键；②每条边 from/to 引用的 node_key 都存在（不孤儿）；
  ③无环（复用 ``dag._toposort`` 环检测）；④线性或单层并行约束；⑤input_artifact_ids
  引用的均为图内已有 node_key（图内自洽——stub 填的是上游 node_key 而非真 Artifact id，
  见模块尾「关于校验⑤」说明）。任一项失败抛 ``AppError(422, ...)``。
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

        # 校验⑤：input_artifact_ids 均为图内已有 node_key（图内自洽，见模块尾说明）
        for n in nodes:
            for aid in n.get("input_artifact_ids") or []:
                if aid not in keys:
                    raise AppError(
                        422,
                        f"节点 {n['node_key']!r} 的 input_artifact_ids 引用了不存在的节点 {aid!r}",
                        "VALIDATION_ERROR",
                    )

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
# 关于校验⑤（input_artifact_ids 引用存在性）的范围说明
# ---------------------------------------------------------------------------
# ⑤ Agent 报告明确：_stub_plan 在 input_artifact_ids 里填的是**上游 node_key**
# （如 "req-ord"），而非真实 Artifact.id。故 PlanValidator 作为纯函数（D6：不碰 DB），
# 校验⑤的语义定为「图内自洽」——每个 input_artifact_id 必须是图内已有的某个 node_key。
# 这恰好匹配 stub 产出的数据形状，且能拦住真 LLM 路径吐出图内悬空引用。
# 「引用真实 Artifact 行存在」属执行期（runner ⑥/⑦）落实的校验，不在本纯结构校验器范围。
