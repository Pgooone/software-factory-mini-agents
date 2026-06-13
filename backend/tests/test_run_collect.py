"""P1b⑨：run_collect 旁路收集通道 + record_agent_run 集成单元测试。

覆盖：
1. 收集器单元：start_collect / record_tool_call / record_prompt / reset 行为；
   非收集上下文调 record_* 不抛、无副作用。
2. record_agent_run 集成：with 块内调 record_* → 收尾后 AgentRun 字段落库正确。
3. contextvar 隔离：asyncio.gather 并发两次 run 互不串；顺序两次不残留。
4. stub 零回归：不调任何 record_* 的 run → tool_calls=[]、prompt_snapshot=None。

运行：python -m pytest tests/test_run_collect.py -q
"""
import asyncio

import pytest

from app.core import run_collect
from app.core.run_collect import (
    start_collect,
    record_tool_call,
    record_prompt,
    reset,
)
from app.services.agent_run import record_agent_run
from app.models.entities import AgentRun, Project


# ---------------------------------------------------------------------------
# 收集器单元
# ---------------------------------------------------------------------------
def test_collector_basic():
    c, token = start_collect()
    try:
        record_tool_call({"name": "a"})
        record_tool_call({"name": "b"})
        record_prompt("系统提示")
        assert c.tool_calls == [{"name": "a"}, {"name": "b"}]
        assert c.prompt_snapshot == "系统提示"
    finally:
        reset(token)


def test_prompt_latest_wins_and_empty_ignored():
    c, token = start_collect()
    try:
        record_prompt("第一版")
        record_prompt("   ")  # 空白忽略
        record_prompt("")  # 空串忽略
        record_prompt("第二版")
        assert c.prompt_snapshot == "第二版"
    finally:
        reset(token)


def test_no_active_collector_is_silent():
    # 无活跃收集器（模拟 stub 路径）：调 record_* 不抛、无副作用
    assert run_collect._collector.get() is None
    record_tool_call({"name": "x"})  # 不应抛
    record_prompt("y")
    assert run_collect._collector.get() is None


def test_reset_restores_outer():
    assert run_collect._collector.get() is None
    c1, t1 = start_collect()
    c2, t2 = start_collect()
    record_tool_call({"n": 2})
    assert run_collect._collector.get() is c2
    reset(t2)
    assert run_collect._collector.get() is c1
    record_tool_call({"n": 1})
    reset(t1)
    assert run_collect._collector.get() is None
    assert c2.tool_calls == [{"n": 2}]
    assert c1.tool_calls == [{"n": 1}]


# ---------------------------------------------------------------------------
# record_agent_run 集成（DB 由 conftest 的 autouse _reset_db 夹具按测试重建）
# ---------------------------------------------------------------------------
async def _mk_project(db) -> str:
    p = Project(name="t")
    db.add(p)
    await db.flush()
    pid = str(p.id)
    await db.commit()
    return pid


async def _fetch_run(db, run_id: str) -> AgentRun:
    return await db.get(AgentRun, run_id)


@pytest.mark.asyncio
async def test_integration_records_to_db():
    from app.db import SessionLocal

    async with SessionLocal() as db:
        pid = await _mk_project(db)
        async with record_agent_run(db, pid, "requirement", "agent:requirement") as run:
            record_tool_call({"id": "c1", "name": "messages.create · crd", "status": "ok"})
            record_prompt("真实 system 提示")
            run.output_artifact_id = "art-1"
        run_id = run.run_id

    async with SessionLocal() as db:
        got = await _fetch_run(db, run_id)
        assert got is not None
        assert got.tool_calls == [
            {"id": "c1", "name": "messages.create · crd", "status": "ok"}
        ]
        assert got.prompt_snapshot == "真实 system 提示"
        assert got.status == "succeeded"
        assert got.output_artifact_id == "art-1"


@pytest.mark.asyncio
async def test_integration_stub_zero_regression():
    """模拟 stub 路径：不调任何 record_* → tool_calls=[]、prompt_snapshot=None。"""
    from app.db import SessionLocal

    async with SessionLocal() as db:
        pid = await _mk_project(db)
        async with record_agent_run(db, pid, "material", "agent:material") as run:
            pass  # stub：不经真实 provider，无收集
        run_id = run.run_id

    async with SessionLocal() as db:
        got = await _fetch_run(db, run_id)
        assert got.tool_calls == []
        assert got.prompt_snapshot is None


@pytest.mark.asyncio
async def test_integration_sequential_no_leak():
    """逐节点隔离：顺序两次 run，第二次不残留第一次的 tool_calls。"""
    from app.db import SessionLocal

    async with SessionLocal() as db:
        pid = await _mk_project(db)

        async with record_agent_run(db, pid, "requirement", "agent:requirement") as r1:
            record_tool_call({"name": "first"})
        rid1 = r1.run_id

        async with record_agent_run(db, pid, "requirement", "agent:requirement") as r2:
            record_tool_call({"name": "second"})
        rid2 = r2.run_id

    async with SessionLocal() as db:
        g1 = await _fetch_run(db, rid1)
        g2 = await _fetch_run(db, rid2)
        assert g1.tool_calls == [{"name": "first"}]
        assert g2.tool_calls == [{"name": "second"}]


@pytest.mark.asyncio
async def test_integration_concurrent_isolation():
    """contextvar 并发隔离：gather 两个独立 task，各自收集互不串。"""
    from app.db import SessionLocal

    async with SessionLocal() as db:
        pid = await _mk_project(db)

    async def _one(tag: str) -> str:
        # 每个 task 独立 DB session，独立 record_agent_run（独立 contextvar 上下文）
        async with SessionLocal() as db:
            async with record_agent_run(db, pid, "requirement", "agent:requirement") as run:
                # 让出控制权，制造交错调度，验证 contextvar 不串
                await asyncio.sleep(0.01)
                record_tool_call({"name": tag})
                await asyncio.sleep(0.01)
                record_prompt(f"prompt-{tag}")
            return run.run_id

    rid_a, rid_b = await asyncio.gather(_one("A"), _one("B"))

    async with SessionLocal() as db:
        ga = await _fetch_run(db, rid_a)
        gb = await _fetch_run(db, rid_b)
        assert ga.tool_calls == [{"name": "A"}]
        assert ga.prompt_snapshot == "prompt-A"
        assert gb.tool_calls == [{"name": "B"}]
        assert gb.prompt_snapshot == "prompt-B"
