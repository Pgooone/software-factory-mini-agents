"""WBS⑧ 测试：既有 HITL 判定点接四档自治度（承重 · 零回归优先）。

最高优先级 = 零回归：**无任何 AutonomyPolicy 行时**，effective_approval 与改动前的
三档 if 条件字节级等价（Semi 仍建工件 pending、Manual 仍阻断 delegate）。

覆盖三层：
1) effective_approval 纯桥接（无 policy → 三档语义；有 policy → 四档覆盖）；
2) _save_requirement 集成（planner 关、Semi、无 policy → 仍建 PendingChange；
   有 project=high policy → 不建 PendingChange）。

内存 DB（仿 test_wire_planner.py fixture，expire_on_commit=False）+ stub LLM（默认）。
自检：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_autonomy_wire.py -q
"""
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app import config
from app.models.base import Base
from app.models.entities import Project, Session, PendingChange, AutonomyPolicy
from app.services.autonomy import effective_approval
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


async def _make_project(s: AsyncSession, hitl="Semi") -> tuple[str, str]:
    p = Project(name="autonomy-wire-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    sess = Session(project_id=pid, stage="requirement", hitl_mode=hitl)
    s.add(sess)
    await s.flush()
    sid = str(sess.id)
    await s.commit()
    return pid, sid


# ===========================================================================
# 1. 零回归基线：无 AutonomyPolicy 行 → effective_approval == 三档语义
# ===========================================================================
@pytest.mark.asyncio
async def test_no_policy_equals_three_tier(session: AsyncSession):
    pid, _ = await _make_project(session)

    # normal_write：等价 `hitl in (Semi,Manual)`
    assert await effective_approval(session, pid, "normal_write", "Semi") is True
    assert await effective_approval(session, pid, "normal_write", "Manual") is True
    assert await effective_approval(session, pid, "normal_write", "Auto") is False
    # sensitive_tool：等价 `hitl == Manual`
    assert await effective_approval(session, pid, "sensitive_tool", "Manual") is True
    assert await effective_approval(session, pid, "sensitive_tool", "Semi") is False
    assert await effective_approval(session, pid, "sensitive_tool", "Auto") is False


# ===========================================================================
# 2. 四档生效：显式 policy 覆盖现网三档默认
# ===========================================================================
@pytest.mark.asyncio
async def test_policy_high_overrides_semi(session: AsyncSession):
    """project=high：normal_write 不审批，覆盖 Semi（原本会建 pending）。"""
    pid, _ = await _make_project(session)
    session.add(AutonomyPolicy(project_id=pid, scope="project", level="high"))
    await session.commit()

    # high 不审批：即便 hitl=Semi 也返回 False（四档覆盖三档）
    assert await effective_approval(session, pid, "normal_write", "Semi") is False
    assert await effective_approval(session, pid, "sensitive_tool", "Manual") is False


@pytest.mark.asyncio
async def test_policy_manual_overrides_auto(session: AsyncSession):
    """project=manual：每步审批，覆盖 Auto（原本不审批）。"""
    pid, _ = await _make_project(session)
    session.add(AutonomyPolicy(project_id=pid, scope="project", level="manual"))
    await session.commit()

    # manual 每步审批：即便 hitl=Auto 也返回 True
    assert await effective_approval(session, pid, "normal_write", "Auto") is True
    assert await effective_approval(session, pid, "sensitive_tool", "Auto") is True


# ===========================================================================
# 2b. H1 回归守护：存在「不匹配」的 scope=stage/agent policy 时仍回落三档
#     （门控以「该语境有匹配」为准，非「全表非空」；default=None 修复）
# ===========================================================================
@pytest.mark.asyncio
async def test_nonmatching_policy_still_three_tier(session: AsyncSession):
    """插一条与 requirement/delegate 均不匹配的 policy（scope=stage, stage=design）。
    effective_approval 应仍按三档（Semi 建 pending、Manual 阻断），不因表非空误落 medium。"""
    pid, _ = await _make_project(session)
    session.add(
        AutonomyPolicy(project_id=pid, scope="stage", stage="design", agent_role="", level="low")
    )
    await session.commit()

    # requirement 语境无匹配 → 回落三档（若误落 medium 会变 False，即回归）
    assert await effective_approval(
        session, pid, "normal_write", "Semi", stage="requirement", agent_role="agent:requirement"
    ) is True
    # delegate 无 stage/agent_role → scope=stage policy 不命中 → 回落三档
    assert await effective_approval(session, pid, "sensitive_tool", "Manual") is True


# ===========================================================================
# 3. _save_requirement 集成
# ===========================================================================
@pytest.mark.asyncio
async def test_save_requirement_semi_no_policy_builds_pending(session: AsyncSession):
    """planner 关、hitl=Semi、无 policy → 仍建 PendingChange（零回归）。"""
    assert config.settings.planner_enabled is False
    pid, sid = await _make_project(session, hitl="Semi")

    orch = Orchestrator(session)
    doc = {"markdown": "# CRD\n- 需求一", "edges": []}
    await orch._save_requirement(pid, "crd", doc, sid, "Semi")

    pcs = (await session.execute(
        select(PendingChange).where(
            PendingChange.project_id == pid, PendingChange.target_type == "artifact"
        )
    )).scalars().all()
    assert len(pcs) == 1, "Semi 无 policy 应建 1 条 PendingChange"


@pytest.mark.asyncio
async def test_save_requirement_high_policy_skips_pending(session: AsyncSession):
    """有 project=high policy → normal_write 不审批，不建 PendingChange。"""
    pid, sid = await _make_project(session, hitl="Semi")
    session.add(AutonomyPolicy(project_id=pid, scope="project", level="high"))
    await session.commit()

    orch = Orchestrator(session)
    doc = {"markdown": "# CRD\n- 需求一", "edges": []}
    await orch._save_requirement(pid, "crd", doc, sid, "Semi")

    pcs = (await session.execute(
        select(PendingChange).where(
            PendingChange.project_id == pid, PendingChange.target_type == "artifact"
        )
    )).scalars().all()
    assert pcs == [], "high policy 应覆盖 Semi，不建 PendingChange"
