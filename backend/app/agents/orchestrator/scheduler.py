"""可恢复执行器 ResumableScheduler（P1b·WBS⑥ · 承重件 R1-1）。

按 ``graph_id`` 驱动一张 TaskGraph 的节点执行，支持挂起 / 单步 / 改输入重跑 /
四档自治度放行，且每次状态变更即落库（checkpoint），故可崩溃恢复：换一个新实例
reload 同 graph_id 即可据落库 status 续跑。

**本步只做执行器机制 + 可插拔 runner + stub runner**（细化 ⑥ 方案 E2=A）：
- 不接 state_machine（接线留 ⑦）；
- 不调真 Agent（runner 仅 stub，恒返回 "succeeded"，不产真工件——真执行留 ⑦）；
- 不发 SSE 事件（状态落库、前端轮询，沿用 P1a D1）；
- input_artifact_ids 执行期回填（E1）属 ⑦ 真 runner，本步不做。

节点状态机（取值见 entities.py:259）::

    pending ──run/step──► running ──runner──► succeeded | failed
    pending ──autonomy 持有──► paused
    paused  ──resume──► running
    任意    ──rerun──► pending

复用铁律（D1）：依赖拓扑沿用 ``dag.py`` 约定（from 依赖 to）；本类的就绪判定是
增量式（按 status 而非一次性分层），与 ``DagScheduler`` 一次性 toposort+gather
互补——前者支撑暂停/续跑/重跑，后者用于一次跑完。两者不冲突，不重造拓扑算法。

注意 expire_on_commit 坑（agent_run.py:7-9 / planner.py:138）：commit 后不读 ORM
属性。本类在每次 commit 前把所需的 id/node_key/status 缓存到局部变量。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.errors import AppError
from ...models.entities import TaskGraphNode, TaskGraphEdge
from ...services.autonomy import DEFAULT_LEVEL, needs_approval


# runner 终态契约：执行单节点，返回 "succeeded" 或 "failed"
from typing import Awaitable, Callable

Runner = Callable[[TaskGraphNode], Awaitable[str]]


async def stub_runner(node: TaskGraphNode) -> str:
    """占位 runner：不产真工件，恒返回成功终态（真执行留 ⑦）。"""
    return "succeeded"


class ResumableScheduler:
    """按 graph_id 驱动 TaskGraph 的可恢复执行器。

    用法::

        sched = ResumableScheduler(db, level="high")
        snapshot = await sched.run(graph_id)      # 自治跑到推不动为止
        # 或单步 / 续跑 / 改输入重跑
        await sched.step(graph_id)
        await sched.resume(node_id)
        await sched.rerun(node_id, input_snapshot={...})

    - ``runner``：可插拔单节点执行器（默认 ``stub_runner``）。
    - ``level``：四档自治度（仅 ``run`` 受其 needs_approval("normal_write") 门控；
      manual 档会逐节点 paused，其余档自治执行）。
    """

    def __init__(self, db: AsyncSession, runner: Runner = stub_runner, level: str = DEFAULT_LEVEL):
        self.db = db
        self.runner = runner
        self.level = level

    # ------------------------------------------------------------------
    # 载图：按 graph_id 查 nodes/edges，建索引（每次调用重查，反映落库最新态）
    # ------------------------------------------------------------------
    async def _load(self, graph_id: str):
        """返回 (nodes, by_key, deps, downstream)。

        - ``by_key``：node_key → TaskGraphNode
        - ``deps``：node_key → [上游 node_key...]（edge from 依赖 to，故 deps[from]+=[to]）
        - ``downstream``：node_key → [下游 node_key...]（to 的下游是 from，供 rerun 脏传播）
        """
        nodes = (await self.db.execute(
            select(TaskGraphNode).where(TaskGraphNode.graph_id == graph_id)
        )).scalars().all()
        edges = (await self.db.execute(
            select(TaskGraphEdge).where(TaskGraphEdge.graph_id == graph_id)
        )).scalars().all()

        by_key: dict[str, TaskGraphNode] = {n.node_key: n for n in nodes}
        id_to_key: dict[str, str] = {n.id: n.node_key for n in nodes}
        deps: dict[str, list[str]] = {n.node_key: [] for n in nodes}
        downstream: dict[str, list[str]] = {n.node_key: [] for n in nodes}
        for e in edges:
            frm = id_to_key.get(e.from_node_id)
            to = id_to_key.get(e.to_node_id)
            if frm is None or to is None:
                continue  # 跨图/孤儿边防御（正常落库不会出现）
            deps[frm].append(to)      # from 依赖 to
            downstream[to].append(frm)  # to 的下游是 from（脏传播沿此闭包）
        return nodes, by_key, deps, downstream

    def _ready(self, by_key: dict[str, TaskGraphNode], deps: dict[str, list[str]]) -> list[TaskGraphNode]:
        """就绪节点：status=="pending" 且全部上游 succeeded。按 node_key 排序（确定性）。"""
        ready: list[TaskGraphNode] = []
        for key in sorted(by_key):
            node = by_key[key]
            if node.status != "pending":
                continue
            if all(by_key[u].status == "succeeded" for u in deps.get(key, []) if u in by_key):
                ready.append(node)
        return ready

    async def _exec_node(self, node: TaskGraphNode) -> str:
        """执行单节点：running→commit（checkpoint）→runner→终态→commit（checkpoint）。

        runner 抛异常视为 failed。返回 status 字符串。

        注意 expire_on_commit 坑：running checkpoint 的 commit 会 expire node 的已加载
        属性；若 runner 随后读 node 属性（如 node_key），在生产默认 expire_on_commit=True
        下会触发同步 lazy-load 报错（MissingGreenlet）。故 commit 后**按 PK 重取一份新鲜
        节点**再交给 runner，使本机制对 expire_on_commit 设置免疫（PK 在 commit 前缓存，
        不读 expired 属性）。
        """
        nid = node.id  # 提交前缓存 PK（提交后属性失效）
        node.status = "running"
        await self.db.commit()  # checkpoint：running 落库
        fresh = await self.db.get(TaskGraphNode, nid)  # 重取新鲜实例，兼容 expire_on_commit=True
        node = fresh if fresh is not None else node
        try:
            status = await self.runner(node)
        except Exception:  # noqa: BLE001 - runner 失败即 failed 终态
            status = "failed"
        node.status = status
        await self.db.commit()  # checkpoint：终态落库
        return status

    # ------------------------------------------------------------------
    # 公开方法
    # ------------------------------------------------------------------
    async def run(self, graph_id: str) -> dict:
        """自治驱动：反复取就绪节点执行，直到推不动为止，返回 {node_key: status} 快照。

        每个就绪节点：若 ``needs_approval(level, "normal_write")``（仅 manual 档为 True）
        则置 paused+commit（autonomy 持有，不执行）；否则 ``_exec_node`` 执行。
        若本轮无任何节点被**执行**（全被 paused / 无可推进）则跳出，防死循环。

        就绪节点**串行**处理（确定性；线性 + 单层并行图串行执行语义正确）。同层 asyncio
        并发是后续性能优化，本步不做。
        """
        while True:
            _, by_key, deps, _ = await self._load(graph_id)
            ready = self._ready(by_key, deps)
            if not ready:
                break
            executed = False
            for node in ready:
                if needs_approval(self.level, "normal_write"):
                    node.status = "paused"
                    await self.db.commit()  # checkpoint：autonomy 持有
                else:
                    await self._exec_node(node)
                    executed = True
            if not executed:
                break  # 全被 paused（manual 档）或无可推进，跳出防死循环
        return await self._snapshot(graph_id)

    async def step(self, graph_id: str) -> dict:
        """单步：取第一个就绪节点（确定序），**绕过审批**（显式单步即批准）执行之。

        返回 {node_key: status} 快照；无就绪节点返回空快照。供「全手动单步推进」。
        """
        _, by_key, deps, _ = await self._load(graph_id)
        ready = self._ready(by_key, deps)
        if not ready:
            return {}
        await self._exec_node(ready[0])  # 显式单步 = 已批准，绕过 needs_approval
        return await self._snapshot(graph_id)

    async def resume(self, node_id: str) -> dict:
        """对一个 paused 节点批准并执行，随后 ``run`` 驱动下游。

        resume = 批准一个被 autonomy 持有的、**本已就绪**的节点，故先校验：
        ①节点存在（否则 404）；②当前为 ``paused``（否则 409——不可 resume 终态/运行中节点，
        否则会重跑已完成节点或越权）；③其全部上游 succeeded（否则 409——不可越过未完成依赖
        执行，否则真 runner ⑦ 会读到未产出的上游输入）。
        通过后 ``_exec_node`` 执行（绕过 needs_approval），再 ``run`` 驱动下游
        （manual 档下下游会再次 paused，等下一次确认）。返回驱动后的 {node_key: status} 快照。
        """
        node = (await self.db.execute(
            select(TaskGraphNode).where(TaskGraphNode.id == node_id)
        )).scalar_one_or_none()
        if node is None:
            raise AppError(404, f"TaskGraphNode {node_id} 不存在")
        if node.status != "paused":
            raise AppError(409, f"节点 {node.node_key} 当前 {node.status}，仅 paused 节点可 resume")
        graph_id, node_key = node.graph_id, node.node_key  # commit 前缓存（expire 坑）
        # 校验上游全部 succeeded（resume 仅批准本已就绪的节点，不得越过未完成依赖）
        _, by_key, deps, _ = await self._load(graph_id)
        if not all(by_key[u].status == "succeeded" for u in deps.get(node_key, []) if u in by_key):
            raise AppError(409, f"节点 {node_key} 上游未全部 succeeded，不可 resume")
        await self._exec_node(by_key[node_key])  # resume = 已批准，绕过审批
        return await self.run(graph_id)  # 驱动下游

    async def pause(self, node_id: str) -> None:
        """把一个 pending（或 running，协作式标记）节点置 paused+commit。

        **仅对 status ∈ {pending, running} 生效**；对 succeeded/failed/cancelled/已 paused
        一律 **no-op**——绝不覆盖终态（否则丢失执行结果，且被改成 paused 的上游会让下游因
        「上游非 succeeded」永久不就绪）。运行中无法强杀（stub 瞬时完成）——暂停在**节点
        边界**生效：下一轮就绪判定会把 paused 节点排除，run 不会执行它。
        """
        node = (await self.db.execute(
            select(TaskGraphNode).where(TaskGraphNode.id == node_id)
        )).scalar_one_or_none()
        if node is None:
            raise AppError(404, f"TaskGraphNode {node_id} 不存在")
        if node.status not in ("pending", "running"):
            return  # 终态 / 已 paused：no-op，不覆盖结果
        node.status = "paused"
        await self.db.commit()  # checkpoint

    async def rerun(self, node_id: str, input_snapshot: dict | None = None) -> dict:
        """改输入重跑：目标节点回 pending、attempt+1、写 input_snapshot，并脏传播下游。

        脏传播：沿 downstream 邻接闭包把目标节点的**全部传递下游**也置 pending（它们的
        输入将随上游重算而失效）。一次 commit 落库。返回重置信息::

            {"reset": [node_key...], "attempt": <目标节点 attempt>}

        **不自动驱动**（调用方随后 run/resume 重跑；单一职责）。
        """
        node = (await self.db.execute(
            select(TaskGraphNode).where(TaskGraphNode.id == node_id)
        )).scalar_one_or_none()
        if node is None:
            raise AppError(404, f"TaskGraphNode {node_id} 不存在")
        graph_id = node.graph_id
        target_key = node.node_key

        _, by_key, _, downstream = await self._load(graph_id)

        # 目标节点：回 pending、attempt+1、写 input_snapshot（仅传入非 None 时）
        target = by_key[target_key]
        target.status = "pending"
        target.attempt = target.attempt + 1
        if input_snapshot is not None:
            target.input_snapshot = input_snapshot

        # 脏传播：BFS 闭包，目标的全部传递下游回 pending
        reset = [target_key]
        seen = {target_key}
        queue = list(downstream.get(target_key, []))
        while queue:
            key = queue.pop(0)
            if key in seen or key not in by_key:
                continue
            seen.add(key)
            by_key[key].status = "pending"
            reset.append(key)
            queue.extend(downstream.get(key, []))

        attempt = target.attempt  # commit 前缓存（expire 坑）
        await self.db.commit()
        return {"reset": reset, "attempt": attempt}

    async def _snapshot(self, graph_id: str) -> dict:
        """重查得最新 {node_key: status} 快照（commit 后不读旧 ORM 属性，独立查询）。"""
        nodes = (await self.db.execute(
            select(TaskGraphNode).where(TaskGraphNode.graph_id == graph_id)
        )).scalars().all()
        return {n.node_key: n.status for n in nodes}
