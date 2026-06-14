"""P2 集成测试：Critic 评审 API + 黑板 API（ASGITransport，仿 test_taskgraph_api）。

覆盖：按项目/按 run 查 CriticReview（含 score 可 JSON 序列化）、黑板 POST→GET 回环、鉴权 401。
"""
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

H = {"Authorization": "Bearer dev-single-workspace-token"}


@pytest_asyncio.fixture
async def client():
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


async def _new_project(c, name="critic-api-test") -> str:
    r = await c.post("/api/v1/projects", headers=H, json={"name": name})
    return r.json()["data"]["id"]


@pytest.mark.asyncio
async def test_critic_reviews_by_project_and_run(client):
    pid = await _new_project(client)
    from app.db import SessionLocal
    from app.models.entities import CriticReview

    async with SessionLocal() as s:
        s.add(CriticReview(project_id=pid, agent_run_id="run-1", score=0.5, passed=False,
                           issues=[{"severity": "high", "message": "缺验收标准"}],
                           suggestions=["补充验收"], round_no=1))
        s.add(CriticReview(project_id=pid, agent_run_id="run-1", score=0.9, passed=True,
                           issues=[], suggestions=[], round_no=2))
        await s.commit()

    # 按项目查
    r = await client.get(f"/api/v1/projects/{pid}/critic-reviews", headers=H)
    assert r.status_code == 200
    data = r.json()["data"]
    assert len(data) == 2
    # score 正确返回且可 JSON 序列化（若残留 Decimal 会 500，到不了这）
    assert sorted(x["score"] for x in data) == [0.5, 0.9]

    # 按 run 查：round_no 升序
    r2 = await client.get("/api/v1/agent-runs/run-1/reviews", headers=H)
    assert r2.status_code == 200
    assert [x["round"] for x in r2.json()["data"]] == [1, 2]


@pytest.mark.asyncio
async def test_blackboard_post_and_get(client):
    pid = await _new_project(client)
    r = await client.post("/api/v1/internal/blackboard", headers=H, json={
        "projectId": pid, "fromRole": "agent:critic", "topic": "critic:review",
        "payload": {"kind": "crd", "score": 0.6}, "stage": "requirement",
    })
    assert r.status_code == 200
    assert r.json()["data"]["id"]

    r2 = await client.get(f"/api/v1/projects/{pid}/blackboard?topic=critic:review", headers=H)
    assert r2.status_code == 200
    msgs = r2.json()["data"]
    assert len(msgs) == 1
    assert msgs[0]["fromRole"] == "agent:critic"
    assert msgs[0]["payload"]["kind"] == "crd"


@pytest.mark.asyncio
async def test_auth_required(client):
    r = await client.get("/api/v1/projects/whatever/critic-reviews")
    assert r.status_code == 401
