"""黑板服务单测（P2·步骤3）：读写 / to_role 广播语义 / stage·topic 过滤 / limit。

注：不测「并发」——AsyncSession 非并发安全、:memory: 多连接相互隔离，强测并发是伪命题；
黑板实际用法是编排层单 session 顺序读写。
"""
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.models.base import Base
from app.models.entities import Project
from app.services.blackboard import post_message, read_messages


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
    p = Project(name="blackboard-test")
    s.add(p)
    await s.flush()
    pid = str(p.id)
    await s.commit()
    return pid


@pytest.mark.asyncio
async def test_post_and_read_roundtrip(session: AsyncSession):
    pid = await _make_project(session)
    mid = await post_message(
        session, pid,
        from_role="agent:critic", topic="rework",
        payload={"score": 0.5, "round": 1}, stage="requirement",
    )
    assert mid
    msgs = await read_messages(session, pid)
    assert len(msgs) == 1
    assert msgs[0].from_role == "agent:critic"
    assert msgs[0].topic == "rework"
    assert msgs[0].payload == {"score": 0.5, "round": 1}
    assert msgs[0].stage == "requirement"
    assert msgs[0].to_role is None  # 默认广播


@pytest.mark.asyncio
async def test_to_role_broadcast_union(session: AsyncSession):
    """指定 to_role 读取应命中「定向给该角色 ∪ 广播(to_role=None)」，不含定向给他人。"""
    pid = await _make_project(session)
    await post_message(session, pid, from_role="a", topic="t", payload={}, to_role=None)          # 广播
    await post_message(session, pid, from_role="a", topic="t", payload={}, to_role="agent:prd")   # 定向 prd
    await post_message(session, pid, from_role="a", topic="t", payload={}, to_role="agent:crd")   # 定向 crd

    prd_view = await read_messages(session, pid, to_role="agent:prd")
    roles = sorted((m.to_role or "<broadcast>") for m in prd_view)
    assert roles == ["<broadcast>", "agent:prd"]  # 广播 + 定向prd，不含 crd

    prd_only = await read_messages(session, pid, to_role="agent:prd", include_broadcast=False)
    assert [m.to_role for m in prd_only] == ["agent:prd"]


@pytest.mark.asyncio
async def test_stage_topic_filter(session: AsyncSession):
    pid = await _make_project(session)
    await post_message(session, pid, from_role="a", topic="rework", payload={}, stage="requirement")
    await post_message(session, pid, from_role="a", topic="critic", payload={}, stage="requirement")
    await post_message(session, pid, from_role="a", topic="rework", payload={}, stage="design")

    assert len(await read_messages(session, pid, topic="rework")) == 2
    assert len(await read_messages(session, pid, stage="requirement", topic="rework")) == 1


@pytest.mark.asyncio
async def test_limit(session: AsyncSession):
    pid = await _make_project(session)
    for i in range(5):
        await post_message(session, pid, from_role="a", topic="t", payload={"i": i})
    assert len(await read_messages(session, pid)) == 5
    assert len(await read_messages(session, pid, limit=3)) == 3
