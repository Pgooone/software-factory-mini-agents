"""WBS⑦ 集成测试：把 Planner+ResumableScheduler 接进 state_machine。

最高优先级 = 默认路径零回归：planner_enabled=False（默认）时，handle() 的 "gen"
意图绝不进 Planner 旁路分支，照走现有 per-kind 顺序生成路径。

planner_enabled=True 时：run_planned_stage 规划 + 执行 requirement 三件套，验证
- 落 3 个 requirement Artifact（ord/crd/prd）；
- 生成 3 条 AgentRun（stage=requirement，succeeded）；
- 3 个 TaskGraphNode status=succeeded 且 output_artifact_id 非空；
- E1：crd/prd 节点 input_artifact_ids 含上游节点 output_artifact_id（真 Artifact.id）；
- level 回落：无 AutonomyPolicy 行时 from_hitl_mode("Auto")→high 全自治跑完。

内存 DB（仿 test_scheduler.py fixture，expire_on_commit=False）+ stub LLM（默认）。
自检：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_wire_planner.py -q
"""
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app import config
from app.models.base import Base
from app.models.entities import (
    Project,
    Session,
    Artifact,
    AgentRun,
    TaskGraphNode,
)
from app.agents.orchestrator.state_machine import Orchestrator


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


async def _make_project_session(s: AsyncSession, hitl="Auto") -> tuple[str, str]:
    p = Project(name="wire-planner-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    sess = Session(project_id=pid, stage="material", hitl_mode=hitl)
    s.add(sess)
    await s.flush()
    sid = str(sess.id)
    await s.commit()
    return pid, sid


# ===========================================================================
# 1. 零回归基线：planner_enabled=False（默认）时 "gen" 不进 Planner 分支
# ===========================================================================
@pytest.mark.asyncio
async def test_default_path_no_planner(session: AsyncSession, monkeypatch):
    """planner_enabled=False（默认）：handle "gen" 走原 per-kind 路径，
    只生成单个工件（回落 crd），不产 TaskGraphNode（Planner 旁路未进）。"""
    assert config.settings.planner_enabled is False  # 锁默认关
    pid, sid = await _make_project_session(session, hitl="Auto")

    orch = Orchestrator(session)
    out = "".join([c async for c in orch.handle(sid, "生成") if isinstance(c, str)])

    # 走原路径：单个 crd 工件落库（回落 crd），无任务图
    arts = (await session.execute(
        select(Artifact).where(Artifact.project_id == pid, Artifact.type == "crd")
    )).scalars().all()
    assert len(arts) == 1
    nodes = (await session.execute(
        select(TaskGraphNode).where(TaskGraphNode.project_id == pid)
    )).scalars().all()
    assert nodes == []  # Planner 旁路未进，无任务图节点
    assert "规划并生成需求三件套" not in out  # 未走 planner 提示语


# ===========================================================================
# 2. planner_enabled=True：run_planned_stage 规划+执行三件套
# ===========================================================================
@pytest.mark.asyncio
async def test_planned_stage_generates_triple(session: AsyncSession, monkeypatch):
    monkeypatch.setattr(config.settings, "planner_enabled", True)
    pid, sid = await _make_project_session(session, hitl="Auto")

    orch = Orchestrator(session)
    result = await orch.run_planned_stage(pid, "requirement", "生成三件套", sid, "Auto")

    # 三节点全 succeeded
    assert result["statuses"] == {
        "req-ord": "succeeded",
        "req-crd": "succeeded",
        "req-prd": "succeeded",
    }

    # 落 3 个 requirement Artifact（ord/crd/prd 各一）
    for kind in ("ord", "crd", "prd"):
        arts = (await session.execute(
            select(Artifact).where(Artifact.project_id == pid, Artifact.type == kind)
        )).scalars().all()
        assert len(arts) == 1, f"{kind} 工件数应为 1"

    # 3 条 AgentRun（stage=requirement，succeeded）
    runs = (await session.execute(
        select(AgentRun).where(AgentRun.project_id == pid)
    )).scalars().all()
    assert len(runs) == 3
    assert all(r.stage == "requirement" and r.status == "succeeded" for r in runs)


# ===========================================================================
# 3. E1：crd/prd 节点 input_artifact_ids 含上游节点 output_artifact_id（真 Artifact.id）
# ===========================================================================
@pytest.mark.asyncio
async def test_e1_input_artifact_ids_are_real_ids(session: AsyncSession, monkeypatch):
    monkeypatch.setattr(config.settings, "planner_enabled", True)
    pid, sid = await _make_project_session(session, hitl="Auto")

    orch = Orchestrator(session)
    result = await orch.run_planned_stage(pid, "requirement", "生成三件套", sid, "Auto")
    gid = result["graph_id"]

    nodes = {
        n.node_key: n
        for n in (await session.execute(
            select(TaskGraphNode).where(TaskGraphNode.graph_id == gid)
        )).scalars().all()
    }

    all_art_ids = {
        str(a.id)
        for a in (await session.execute(
            select(Artifact).where(Artifact.project_id == pid)
        )).scalars().all()
    }

    # 节点产出经 agent_run_id 软引用 AgentRun.output_artifact_id（entities.py:262）
    async def _node_output(key):
        run = await session.get(AgentRun, nodes[key].agent_run_id)
        return run.output_artifact_id

    for key in ("req-ord", "req-crd", "req-prd"):
        assert nodes[key].agent_run_id, f"{key} agent_run_id 应非空"
        oid = await _node_output(key)
        assert oid, f"{key} 产出 output_artifact_id 应非空"
        assert oid in all_art_ids, f"{key} output 应是真 Artifact.id"

    ord_out = await _node_output("req-ord")
    crd_out = await _node_output("req-crd")

    # E1：crd 上游=ord，prd 上游=crd —— input_artifact_ids 含上游节点产出工件 id
    assert nodes["req-ord"].input_artifact_ids == []  # 根节点无上游
    assert nodes["req-crd"].input_artifact_ids == [ord_out]
    assert nodes["req-prd"].input_artifact_ids == [crd_out]
    # input_artifact_ids 是真 Artifact.id（非 node_key）
    assert nodes["req-crd"].input_artifact_ids[0] in all_art_ids


# ===========================================================================
# 4. level 回落：无 AutonomyPolicy 行时 from_hitl_mode("Auto")→high，全自治跑完
# ===========================================================================
@pytest.mark.asyncio
async def test_level_falls_back_to_hitl(session: AsyncSession, monkeypatch):
    """AutonomyPolicy 表为空 → level 回落 from_hitl_mode(hitl)。
    hitl=Auto→high（全自治），三节点一口气跑完无 paused。"""
    monkeypatch.setattr(config.settings, "planner_enabled", True)
    pid, sid = await _make_project_session(session, hitl="Auto")

    orch = Orchestrator(session)
    result = await orch.run_planned_stage(pid, "requirement", "生成三件套", sid, "Auto")

    # high 档全自治：无任何 paused，全 succeeded
    assert set(result["statuses"].values()) == {"succeeded"}


# ===========================================================================
# 5. 生产默认 expire_on_commit=True 下真 runner 不炸（锁 _exec_node 重取新鲜节点修复）
# ===========================================================================
@pytest.mark.asyncio
async def test_planned_stage_under_expire_on_commit_true(monkeypatch):
    """生产 SessionLocal 默认 expire_on_commit=True。真 runner 在 _exec_node 提交 running
    checkpoint 后读 node 属性（node_key/id），若不重取新鲜节点会触发 MissingGreenlet。
    本用例用 expire_on_commit=True + StaticPool 锁住该契约：三件套应全 succeeded。"""
    monkeypatch.setattr(config.settings, "planner_enabled", True)
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=True)  # 生产默认
    async with maker() as s:
        pid, sid = await _make_project_session(s, hitl="Auto")
        result = await Orchestrator(s).run_planned_stage(pid, "requirement", "生成三件套", sid, "Auto")
        assert result["statuses"] == {
            "req-ord": "succeeded",
            "req-crd": "succeeded",
            "req-prd": "succeeded",
        }
    await engine.dispose()
