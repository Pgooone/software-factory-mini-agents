"""WBS④ 单测：orchestrator.planner（PlannerService + PlanValidator）。

分两块：
- PlanValidator 纯函数：5 项校验各一个非法用例 + 一个合法用例（不需 DB）。
- PlannerService 落库：用**内存 DB 引擎自建**（不污染 _pytest.db），覆盖
  ①requirement 用 stub 产合法图并落库（查行数 + 字段）；
  ②graph_id 归组、edge 的 from/to_node_id 正确解析自 node_key；
  ③空图（非 requirement）不落库。

自检环境：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_planner.py -q
"""
import pytest
import pytest_asyncio
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.errors import AppError
from app.models.base import Base
from app.models.entities import Project, TaskGraphNode, TaskGraphEdge
from app.agents.orchestrator.planner import PlanValidator, PlannerService


# ---------------------------------------------------------------------------
# 合法图工厂（requirement 三件套线性链）：各非法用例在其上做最小破坏
# ---------------------------------------------------------------------------
def _valid_graph() -> dict:
    return {
        "nodes": [
            {"node_key": "req-ord", "stage": "requirement", "agent_role": "agent:requirement",
             "title": "生成 ORD", "input_artifact_ids": []},
            {"node_key": "req-crd", "stage": "requirement", "agent_role": "agent:requirement",
             "title": "生成 CRD", "input_artifact_ids": ["req-ord"]},
            {"node_key": "req-prd", "stage": "requirement", "agent_role": "agent:requirement",
             "title": "生成 PRD", "input_artifact_ids": ["req-crd"]},
        ],
        "edges": [
            {"from": "req-crd", "to": "req-ord", "relation": "depends_on"},
            {"from": "req-prd", "to": "req-crd", "relation": "depends_on"},
        ],
    }


# ===========================================================================
# PlanValidator：纯函数（合法 + 5 项非法）
# ===========================================================================
def test_validator_accepts_valid_graph():
    """合法线性图：校验通过（不抛）。"""
    PlanValidator.validate(_valid_graph())


def test_validator_accepts_empty_graph():
    """空图（非 requirement 占位）：合法。"""
    PlanValidator.validate({"nodes": [], "edges": []})


def test_validator_accepts_single_layer_parallel():
    """单层并行（全图仅一层、无依赖边）：合法。"""
    g = {
        "nodes": [
            {"node_key": "a", "stage": "requirement", "agent_role": "r", "title": "t", "input_artifact_ids": []},
            {"node_key": "b", "stage": "requirement", "agent_role": "r", "title": "t", "input_artifact_ids": []},
        ],
        "edges": [],
    }
    PlanValidator.validate(g)


def test_validator_rejects_illegal_stage():
    """校验①：非法阶段键（7 段键 / 未知键）被拒。"""
    g = _valid_graph()
    g["nodes"][0]["stage"] = "S2_design"  # 7 段门禁键，非 13-stage
    with pytest.raises(AppError) as ei:
        PlanValidator.validate(g)
    assert ei.value.status == 422


def test_validator_rejects_orphan_edge():
    """校验②：边引用不存在节点（孤儿边）被拒。"""
    g = _valid_graph()
    g["edges"].append({"from": "req-prd", "to": "ghost", "relation": "depends_on"})
    with pytest.raises(AppError) as ei:
        PlanValidator.validate(g)
    assert ei.value.status == 422


def test_validator_rejects_cycle():
    """校验③：有环被拒（复用 dag._toposort 环检测）。"""
    g = _valid_graph()
    # 再加一条 ord 依赖 prd 的边 → 形成 ord→crd→prd→ord 环
    g["edges"].append({"from": "req-ord", "to": "req-prd", "relation": "depends_on"})
    with pytest.raises(AppError) as ei:
        PlanValidator.validate(g)
    assert ei.value.status == 422


def test_validator_rejects_over_constraint():
    """校验④：超出「线性或单层并行」（中间层 > 1）被拒。

    构造 a→{b,c}→d：第 1 层 [a]、第 2 层 [b,c]（宽）、第 3 层 [d] → 非法。
    """
    g = {
        "nodes": [
            {"node_key": k, "stage": "requirement", "agent_role": "r", "title": "t", "input_artifact_ids": []}
            for k in ("a", "b", "c", "d")
        ],
        "edges": [
            {"from": "b", "to": "a", "relation": "depends_on"},
            {"from": "c", "to": "a", "relation": "depends_on"},
            {"from": "d", "to": "b", "relation": "depends_on"},
            {"from": "d", "to": "c", "relation": "depends_on"},
        ],
    }
    with pytest.raises(AppError) as ei:
        PlanValidator.validate(g)
    assert ei.value.status == 422


def test_validator_rejects_missing_input_artifact():
    """校验⑤：input_artifact_ids 引用图内不存在的 node_key 被拒。"""
    g = _valid_graph()
    g["nodes"][1]["input_artifact_ids"] = ["ghost-node"]
    with pytest.raises(AppError) as ei:
        PlanValidator.validate(g)
    assert ei.value.status == 422


# ===========================================================================
# PlannerService：内存 DB 落库
# ===========================================================================
@pytest_asyncio.fixture
async def session() -> AsyncSession:
    """自建内存 SQLite 引擎 + 建表（不碰 conftest 的 _pytest.db）。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


async def _make_project(s: AsyncSession) -> str:
    p = Project(name="planner-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    await s.commit()
    return pid


@pytest.mark.asyncio
async def test_planner_persists_requirement_graph(session: AsyncSession):
    """requirement 阶段：stub 产合法图并落库（行数 + 字段断言）。"""
    pid = await _make_project(session)
    result = await PlannerService(session).plan(pid, "requirement", "生成三件套")

    # 返回结构
    assert result["graph_id"]
    assert len(result["nodes"]) == 3
    assert len(result["edges"]) == 2

    # 落库行数（独立查询，避免读 commit 后 expire 的对象）
    node_cnt = (await session.execute(
        select(func.count()).select_from(TaskGraphNode).where(TaskGraphNode.project_id == pid)
    )).scalar_one()
    edge_cnt = (await session.execute(
        select(func.count()).select_from(TaskGraphEdge).where(TaskGraphEdge.project_id == pid)
    )).scalar_one()
    assert node_cnt == 3
    assert edge_cnt == 2

    # 节点字段：stage 是 13-stage、node_key 串、agent_role 真实角色
    rows = (await session.execute(
        select(TaskGraphNode).where(TaskGraphNode.project_id == pid)
    )).scalars().all()
    by_key = {r.node_key: r for r in rows}
    assert set(by_key) == {"req-ord", "req-crd", "req-prd"}
    assert all(r.stage == "requirement" for r in rows)
    assert all(r.agent_role == "agent:requirement" for r in rows)
    assert by_key["req-ord"].title == "生成 ORD"


@pytest.mark.asyncio
async def test_planner_graph_id_grouping_and_edge_resolution(session: AsyncSession):
    """graph_id 同图归组 + edge 的 from/to_node_id 正确解析自 node_key。"""
    pid = await _make_project(session)
    result = await PlannerService(session).plan(pid, "requirement", "g")
    graph_id = result["graph_id"]

    nodes = (await session.execute(
        select(TaskGraphNode).where(TaskGraphNode.graph_id == graph_id)
    )).scalars().all()
    edges = (await session.execute(
        select(TaskGraphEdge).where(TaskGraphEdge.graph_id == graph_id)
    )).scalars().all()

    # 同图归组：节点/边的 graph_id 全一致
    assert all(n.graph_id == graph_id for n in nodes)
    assert all(e.graph_id == graph_id for e in edges)

    # 边端点 = 对应 node 的真实 id（from=下游依赖者、to=上游被依赖）
    id_by_key = {n.node_key: n.id for n in nodes}
    pairs = {(e.from_node_id, e.to_node_id) for e in edges}
    assert (id_by_key["req-crd"], id_by_key["req-ord"]) in pairs
    assert (id_by_key["req-prd"], id_by_key["req-crd"]) in pairs


@pytest.mark.asyncio
async def test_planner_empty_graph_persists_nothing(session: AsyncSession):
    """非 requirement 阶段：stub 产空图 → 不落任何行，返回空 graph_id。"""
    pid = await _make_project(session)
    result = await PlannerService(session).plan(pid, "material", "解析资料")
    assert result == {"graph_id": "", "nodes": [], "edges": []}

    node_cnt = (await session.execute(
        select(func.count()).select_from(TaskGraphNode).where(TaskGraphNode.project_id == pid)
    )).scalar_one()
    assert node_cnt == 0
