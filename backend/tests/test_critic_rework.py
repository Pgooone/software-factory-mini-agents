"""返工编排单测（P2·步骤4）：fail→rework→pass / 耗尽升级 / 首轮通过 / rework 关 / 黑板闭环。

控制流测试用 monkeypatch 注入确定性评分序列（不依赖 stub critique 自然产生 fail→pass），
直接驱动 Orchestrator 的 _critic_rework / _escalate_rework_exhausted / _augment_with_blackboard。
"""
import pytest
import pytest_asyncio
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.models.base import Base
from app.models.entities import Project, CriticReview, PendingChange
from app.config import settings
from app.agents.orchestrator import state_machine as sm
from app.agents.critic import agent as critic_agent
from app.services.blackboard import post_message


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
    p = Project(name="rework-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    await s.commit()
    return pid


def _seq_review(scores):
    """按调用次序吐 scores 里的分数（passed 由 critic_pass_score 判定）。"""
    state = {"i": 0}

    async def fake(kind, content, upstream=""):
        i = state["i"]
        state["i"] += 1
        sc = scores[min(i, len(scores) - 1)]
        return {
            "score": sc,
            "passed": sc >= settings.critic_pass_score,
            "issues": [{"severity": "high", "message": "缺验收标准"}],
            "suggestions": ["补充可测验收标准"],
        }

    return fake


async def _count(session, model) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar()


@pytest.mark.asyncio
async def test_rework_fail_then_pass(session, monkeypatch):
    monkeypatch.setattr(settings, "critic_pass_score", 0.7)
    monkeypatch.setattr(settings, "max_rework_rounds", 2)
    monkeypatch.setattr(settings, "rework_enabled", True)
    monkeypatch.setattr(critic_agent, "review", _seq_review([0.5, 0.9]))  # 第1轮fail、第2轮pass

    regen = {"i": 0}

    async def fake_generate(kind, upstream, session_id=None):
        regen["i"] += 1
        return {"kind": kind, "markdown": f"重做版{regen['i']}", "edges": []}

    monkeypatch.setattr(sm, "generate", fake_generate)

    pid = await _make_project(session)
    orch = sm.Orchestrator(session)
    doc, exhausted, last = await orch._critic_rework(
        pid, "crd", {"kind": "crd", "markdown": "初版", "edges": []}, "上游", "sess", "Auto", None
    )

    assert exhausted is False
    assert doc["markdown"] == "重做版1"  # 重做一次后通过
    assert await _count(session, CriticReview) == 2  # 两轮评审各落一条


@pytest.mark.asyncio
async def test_rework_exhausted_then_escalate(session, monkeypatch):
    monkeypatch.setattr(settings, "critic_pass_score", 0.7)
    monkeypatch.setattr(settings, "max_rework_rounds", 2)
    monkeypatch.setattr(settings, "rework_enabled", True)
    monkeypatch.setattr(critic_agent, "review", _seq_review([0.3, 0.4, 0.5]))  # 全 fail

    async def fake_generate(kind, upstream, session_id=None):
        return {"kind": kind, "markdown": "又一版", "edges": []}

    monkeypatch.setattr(sm, "generate", fake_generate)

    pid = await _make_project(session)
    orch = sm.Orchestrator(session)
    doc, exhausted, last = await orch._critic_rework(
        pid, "crd", {"kind": "crd", "markdown": "v0", "edges": []}, "上游", "sess", "Auto", None
    )

    assert exhausted is True
    assert await _count(session, CriticReview) == 3  # max_rounds=2 → 评审 rnd 0/1/2 共 3 次

    # 耗尽升级：强制建 pending（不经 effective_approval，Auto 档也升级）
    await orch._escalate_rework_exhausted(pid, "crd", "fake-art-id", last, "sess", "Auto")
    pc = (await session.execute(select(PendingChange))).scalars().first()
    assert pc is not None
    assert pc.diff.get("reason") == "critic_rework_exhausted"
    assert pc.target_id == "fake-art-id"


@pytest.mark.asyncio
async def test_first_round_pass_no_rework(session, monkeypatch):
    monkeypatch.setattr(settings, "critic_pass_score", 0.7)
    monkeypatch.setattr(settings, "rework_enabled", True)
    monkeypatch.setattr(critic_agent, "review", _seq_review([0.95]))  # 首轮通过

    called = {"n": 0}

    async def fake_generate(kind, upstream, session_id=None):
        called["n"] += 1
        return {"kind": kind, "markdown": "不该被调用", "edges": []}

    monkeypatch.setattr(sm, "generate", fake_generate)

    pid = await _make_project(session)
    orch = sm.Orchestrator(session)
    doc, exhausted, last = await orch._critic_rework(
        pid, "crd", {"kind": "crd", "markdown": "好文档", "edges": []}, "上游", "sess", "Auto", None
    )

    assert exhausted is False
    assert doc["markdown"] == "好文档"  # 未重做，原样返回
    assert called["n"] == 0  # generate 未被调
    assert await _count(session, CriticReview) == 1


@pytest.mark.asyncio
async def test_rework_disabled_escalates_on_first_fail(session, monkeypatch):
    """rework_enabled=False：评审不过即 exhausted（不重做）。"""
    monkeypatch.setattr(settings, "critic_pass_score", 0.7)
    monkeypatch.setattr(settings, "rework_enabled", False)
    monkeypatch.setattr(critic_agent, "review", _seq_review([0.4]))

    called = {"n": 0}

    async def fake_generate(kind, upstream, session_id=None):
        called["n"] += 1
        return {"kind": kind, "markdown": "x", "edges": []}

    monkeypatch.setattr(sm, "generate", fake_generate)

    pid = await _make_project(session)
    orch = sm.Orchestrator(session)
    doc, exhausted, last = await orch._critic_rework(
        pid, "crd", {"kind": "crd", "markdown": "v0", "edges": []}, "上游", "sess", "Auto", None
    )
    assert exhausted is True
    assert called["n"] == 0  # rework 关，不重做
    assert await _count(session, CriticReview) == 1


@pytest.mark.asyncio
async def test_blackboard_consume_augments_upstream(session):
    """黑板闭环：post 上游 Critic 结论后，_augment_with_blackboard 拼进下游上游（DoD 第4）。"""
    pid = await _make_project(session)
    await post_message(
        session, pid, from_role="agent:critic", topic="critic:review",
        payload={"kind": "crd", "score": 0.6, "issues": [{"severity": "high", "message": "缺验收标准"}]},
        stage="requirement",
    )
    orch = sm.Orchestrator(session)
    augmented = await orch._augment_with_blackboard(pid, "原上游内容")
    assert "原上游内容" in augmented
    assert "缺验收标准" in augmented  # 上游评审问题被带入
    assert "黑板" in augmented
