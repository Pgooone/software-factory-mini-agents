"""WBS⑥ 单测：orchestrator.scheduler（ResumableScheduler + stub runner）。

内存 DB（仿 test_planner.py fixture）+ PlannerService 造 requirement 线性图
（ord→crd→prd）。覆盖 8 类：high 自治跑 / manual 续跑 / 单步 / 暂停 / 改输入重跑+脏传播 /
checkpoint 恢复 / failed 节点不误跑下游 / 空图边界。

自检环境：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_scheduler.py -q
"""
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.core.errors import AppError
from app.models.base import Base
from app.models.entities import Project, TaskGraphNode
from app.agents.orchestrator.planner import PlannerService
from app.agents.orchestrator.scheduler import ResumableScheduler, stub_runner


# ---------------------------------------------------------------------------
# fixture：内存 SQLite（不碰 conftest 的 _pytest.db），expire_on_commit=False
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


async def _make_project(s: AsyncSession) -> str:
    p = Project(name="scheduler-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    await s.commit()
    return pid


async def _make_linear_graph(s: AsyncSession) -> tuple[str, str]:
    """造 requirement 线性图 ord→crd→prd，返回 (pid, graph_id)。"""
    pid = await _make_project(s)
    result = await PlannerService(s).plan(pid, "requirement", "生成三件套")
    return pid, result["graph_id"]


async def _node_id(s: AsyncSession, graph_id: str, node_key: str) -> str:
    n = (await s.execute(
        select(TaskGraphNode).where(
            TaskGraphNode.graph_id == graph_id, TaskGraphNode.node_key == node_key
        )
    )).scalar_one()
    return n.id


async def _attempt(s: AsyncSession, graph_id: str, node_key: str) -> int:
    n = (await s.execute(
        select(TaskGraphNode).where(
            TaskGraphNode.graph_id == graph_id, TaskGraphNode.node_key == node_key
        )
    )).scalar_one()
    return n.attempt


async def _snapshot_field(s: AsyncSession, graph_id: str, node_key: str, field: str):
    n = (await s.execute(
        select(TaskGraphNode).where(
            TaskGraphNode.graph_id == graph_id, TaskGraphNode.node_key == node_key
        )
    )).scalar_one()
    return getattr(n, field)


# ===========================================================================
# 1. high 档 run：全节点 succeeded（线性按序）
# ===========================================================================
@pytest.mark.asyncio
async def test_high_run_all_succeeded(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="high")
    snap = await sched.run(gid)
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}


# ===========================================================================
# 2. manual 档 run + resume 逐节点续跑
# ===========================================================================
@pytest.mark.asyncio
async def test_manual_run_then_resume_each(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="manual")

    # run：ord 被 autonomy 持有 → paused；crd/prd 被上游阻塞仍 pending
    snap = await sched.run(gid)
    assert snap == {"req-ord": "paused", "req-crd": "pending", "req-prd": "pending"}

    # resume(ord)：ord 批准执行 → succeeded；下游 crd 解锁后又被 manual 持有 → paused
    ord_id = await _node_id(session, gid, "req-ord")
    snap = await sched.resume(ord_id)
    assert snap == {"req-ord": "succeeded", "req-crd": "paused", "req-prd": "pending"}

    # resume(crd) → crd succeeded、prd paused
    crd_id = await _node_id(session, gid, "req-crd")
    snap = await sched.resume(crd_id)
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "paused"}

    # resume(prd) → prd succeeded（全完成）
    prd_id = await _node_id(session, gid, "req-prd")
    snap = await sched.resume(prd_id)
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}


# ===========================================================================
# 3. step：manual 档单步绕审批执行 ord，crd 仍 pending
# ===========================================================================
@pytest.mark.asyncio
async def test_step_bypasses_approval(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="manual")
    snap = await sched.step(gid)
    assert snap["req-ord"] == "succeeded"  # 绕过审批直接执行
    assert snap["req-crd"] == "pending"
    assert snap["req-prd"] == "pending"


# ===========================================================================
# 4. pause：pending 节点被 pause→paused；high run 跳过它、不执行
# ===========================================================================
@pytest.mark.asyncio
async def test_pause_excludes_from_run(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="high")

    # 暂停根节点 ord
    ord_id = await _node_id(session, gid, "req-ord")
    await sched.pause(ord_id)
    assert await _snapshot_field(session, gid, "req-ord", "status") == "paused"

    # high run：ord 是 paused 不就绪 → 不执行；crd/prd 被上游阻塞 → 不推进
    snap = await sched.run(gid)
    assert snap == {"req-ord": "paused", "req-crd": "pending", "req-prd": "pending"}


# ===========================================================================
# 5. rerun + 脏传播：全 succeeded 后 rerun(crd)→crd/prd 回 pending、ord 不变
# ===========================================================================
@pytest.mark.asyncio
async def test_rerun_dirty_propagation(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="high")
    await sched.run(gid)  # 全 succeeded

    crd_id = await _node_id(session, gid, "req-crd")
    info = await sched.rerun(crd_id, input_snapshot={"note": "改输入"})

    # 脏传播：crd + 其传递下游 prd 回 pending；ord 不在闭包内仍 succeeded
    assert set(info["reset"]) == {"req-crd", "req-prd"}
    assert info["attempt"] == 1
    assert await _snapshot_field(session, gid, "req-ord", "status") == "succeeded"
    assert await _snapshot_field(session, gid, "req-crd", "status") == "pending"
    assert await _snapshot_field(session, gid, "req-prd", "status") == "pending"

    # input_snapshot 已写、attempt+1
    assert await _snapshot_field(session, gid, "req-crd", "input_snapshot") == {"note": "改输入"}
    assert await _attempt(session, gid, "req-crd") == 1

    # 再 run（high）：crd、prd 重新 succeeded
    snap = await sched.run(gid)
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}


# ===========================================================================
# 6. checkpoint 恢复：manual run 暂停后，新建实例据落库 status 续跑
# ===========================================================================
@pytest.mark.asyncio
async def test_checkpoint_resume_new_instance(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)

    # 第一个实例：manual run → ord paused
    sched1 = ResumableScheduler(session, level="manual")
    snap = await sched1.run(gid)
    assert snap["req-ord"] == "paused"

    # 模拟重启：新建一个 ResumableScheduler 实例（同 DB session，据落库 status 续跑）
    sched2 = ResumableScheduler(session, level="high")  # 换 high 一口气跑完
    ord_id = await _node_id(session, gid, "req-ord")
    snap = await sched2.resume(ord_id)  # resume 批准 ord，high 档驱动下游全跑完
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}


# ===========================================================================
# 7. failed 节点：runner 返回 failed → 该节点 failed，下游不就绪、不误跑
# ===========================================================================
@pytest.mark.asyncio
async def test_failed_node_blocks_downstream(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)

    async def failing_runner(node):
        # 仅 crd 失败，其余成功
        return "failed" if node.node_key == "req-crd" else "succeeded"

    sched = ResumableScheduler(session, runner=failing_runner, level="high")
    snap = await sched.run(gid)

    assert snap["req-ord"] == "succeeded"
    assert snap["req-crd"] == "failed"
    assert snap["req-prd"] == "pending"  # 上游 failed 非 succeeded → 不就绪、不误跑


@pytest.mark.asyncio
async def test_runner_exception_is_failed(session: AsyncSession):
    """runner 抛异常 → 视为 failed 终态（不冒泡阻断）。"""
    pid, gid = await _make_linear_graph(session)

    async def raising_runner(node):
        if node.node_key == "req-ord":
            raise RuntimeError("boom")
        return "succeeded"

    sched = ResumableScheduler(session, runner=raising_runner, level="high")
    snap = await sched.run(gid)
    assert snap["req-ord"] == "failed"
    assert snap["req-crd"] == "pending"  # 上游 failed → 下游不就绪


# ===========================================================================
# 8. 边界：空图 graph_id（无节点）run 返回空、不抛
# ===========================================================================
@pytest.mark.asyncio
async def test_empty_graph_run_returns_empty(session: AsyncSession):
    sched = ResumableScheduler(session, level="high")
    snap = await sched.run("nonexistent-graph-id")
    assert snap == {}
    # step 同样安全
    assert await sched.step("nonexistent-graph-id") == {}


# ===========================================================================
# 9. 默认档 medium：不传 level（DEFAULT_LEVEL）run 应全自治跑完（锁默认路径）
# ===========================================================================
@pytest.mark.asyncio
async def test_default_level_medium_runs_all(session: AsyncSession):
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session)  # 不传 level → DEFAULT_LEVEL=medium
    snap = await sched.run(gid)
    assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}


# ===========================================================================
# 10. resume 门控（修 High1）：仅 paused + 上游 succeeded 可 resume
# ===========================================================================
@pytest.mark.asyncio
async def test_resume_rejects_non_paused(session: AsyncSession):
    """对非 paused 节点 resume → 409（不可重跑已 succeeded 节点）。"""
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="high")
    await sched.run(gid)  # 全 succeeded
    ord_id = await _node_id(session, gid, "req-ord")
    with pytest.raises(AppError) as ei:
        await sched.resume(ord_id)
    assert ei.value.status == 409


@pytest.mark.asyncio
async def test_resume_rejects_upstream_not_succeeded(session: AsyncSession):
    """paused 节点但上游未 succeeded → resume 被拒 409（不得越过未完成依赖）。"""
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="manual")
    await sched.run(gid)  # ord paused、crd pending
    # 直接把 crd painted 成 paused，但其上游 ord 仍 paused（非 succeeded）
    crd = (await session.execute(
        select(TaskGraphNode).where(TaskGraphNode.graph_id == gid, TaskGraphNode.node_key == "req-crd")
    )).scalar_one()
    crd.status = "paused"
    await session.commit()
    crd_id = await _node_id(session, gid, "req-crd")
    with pytest.raises(AppError) as ei:
        await sched.resume(crd_id)
    assert ei.value.status == 409


# ===========================================================================
# 11. pause 不覆盖终态（修 High2）
# ===========================================================================
@pytest.mark.asyncio
async def test_pause_noop_on_terminal(session: AsyncSession):
    """对已 succeeded 节点 pause → no-op，不把终态覆盖成 paused。"""
    pid, gid = await _make_linear_graph(session)
    sched = ResumableScheduler(session, level="high")
    await sched.run(gid)  # 全 succeeded
    ord_id = await _node_id(session, gid, "req-ord")
    await sched.pause(ord_id)  # 应 no-op
    assert await _snapshot_field(session, gid, "req-ord", "status") == "succeeded"


# ===========================================================================
# 12. 非法 node_id → 404（修 med3，不冒泡 NoResultFound）
# ===========================================================================
@pytest.mark.asyncio
async def test_resume_pause_rerun_bad_id_404(session: AsyncSession):
    sched = ResumableScheduler(session, level="high")
    for op in (sched.resume("bad-id"), sched.pause("bad-id"), sched.rerun("bad-id")):
        with pytest.raises(AppError) as ei:
            await op
        assert ei.value.status == 404


# ===========================================================================
# 13. 生产默认 expire_on_commit=True + 真冷启动 session 跨实例恢复（强化 checkpoint）
# ===========================================================================
@pytest.mark.asyncio
async def test_expire_true_and_cold_session_recovery():
    """StaticPool 共享内存库；expire_on_commit=True（生产默认）run+rerun 不报错，
    且第一个 session 关闭后新 session 据落库 status 真冷启动续跑。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=True)  # 生产默认

    # session #1：manual 跑到 ord paused，然后关闭
    async with maker() as s1:
        pid, gid = await _make_linear_graph(s1)
        snap = await ResumableScheduler(s1, level="manual").run(gid)
        assert snap["req-ord"] == "paused"

    # session #2（真冷启动）：据落库 status 续跑（expire=True 下不触发 commit 后读属性报错）
    async with maker() as s2:
        ord_id = await _node_id(s2, gid, "req-ord")
        snap = await ResumableScheduler(s2, level="high").resume(ord_id)
        assert snap == {"req-ord": "succeeded", "req-crd": "succeeded", "req-prd": "succeeded"}
        # rerun + run 在 expire=True 下也无报错
        crd_id = await _node_id(s2, gid, "req-crd")
        await ResumableScheduler(s2, level="high").rerun(crd_id, input_snapshot={"x": 1})
        snap = await ResumableScheduler(s2, level="high").run(gid)
        assert snap["req-crd"] == "succeeded"

    await engine.dispose()


# ===========================================================================
# stub_runner 自身契约
# ===========================================================================
@pytest.mark.asyncio
async def test_stub_runner_returns_succeeded():
    assert await stub_runner(None) == "succeeded"
