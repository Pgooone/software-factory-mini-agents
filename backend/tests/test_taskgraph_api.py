"""P1b⑫ 集成测试：TaskGraph 路由 + AutonomyPolicy 路由（ASGITransport，仿 test_integration）。

覆盖：
- planner_enabled=True 跑一次 run_planned_stage 造图 → GET taskgraph 返 3 节点 2 边；
- PUT autonomy-policy（project=high）→ GET 返回该行；
- POST node pause → 该节点 paused；
- rerun（带 inputSnapshot）→ 节点重置后 high 档自治重跑 succeeded；
- 鉴权：缺 Bearer → 401。

造图经 SessionLocal()（与 ASGI app 同绑 conftest 的文件 SQLite），调 Orchestrator.run_planned_stage
落库，再经 ASGI 客户端 GET/POST 验证路由。

自检：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_taskgraph_api.py -q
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


async def _new_project(c, name="taskgraph-test"):
    r = await c.post("/api/v1/projects", headers=H, json={"name": name})
    return r.json()["data"]["id"]


async def _plan_graph(pid: str, hitl="Auto") -> str:
    """经 SessionLocal()（与 ASGI app 同 DB）造一张 requirement 任务图，返回 graph_id。"""
    from app import config
    from app.db import SessionLocal
    from app.agents.orchestrator.state_machine import Orchestrator

    # planner_enabled 仅 handle() 的 "gen" 守卫读，run_planned_stage 直接调不受其门控；
    # 这里直接调 run_planned_stage 造图（无需置 planner_enabled），与 handle 旁路解耦。
    async with SessionLocal() as s:
        # 给会话一个 session_id=None：run_planned_stage 内 _make_requirement_runner 接受 None。
        result = await Orchestrator(s).run_planned_stage(
            pid, "requirement", "生成三件套", None, hitl
        )
    return result["graph_id"]


# ===========================================================================
# 1. GET /taskgraph：造图后返 3 节点 2 边
# ===========================================================================
@pytest.mark.asyncio
async def test_get_taskgraph_returns_3_nodes_2_edges(client):
    pid = await _new_project(client)
    gid = await _plan_graph(pid)
    assert gid

    r = await client.get(f"/api/v1/projects/{pid}/taskgraph", headers=H)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["graphId"] == gid
    assert len(data["nodes"]) == 3
    assert len(data["edges"]) == 2
    keys = sorted(n["nodeKey"] for n in data["nodes"])
    assert keys == ["req-crd", "req-ord", "req-prd"]
    # high 档（Auto）自治跑完 → 全 succeeded，且节点挂 agentRunId
    assert all(n["status"] == "succeeded" for n in data["nodes"])
    assert all(n["agentRunId"] for n in data["nodes"])


@pytest.mark.asyncio
async def test_get_taskgraph_empty_when_no_graph(client):
    pid = await _new_project(client)
    r = await client.get(f"/api/v1/projects/{pid}/taskgraph", headers=H)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["graphId"] == ""
    assert data["nodes"] == [] and data["edges"] == []


# ===========================================================================
# 2. PUT/GET autonomy-policy：project=high upsert + 列出
# ===========================================================================
@pytest.mark.asyncio
async def test_autonomy_policy_upsert_and_list(client):
    pid = await _new_project(client)

    r = await client.put(
        f"/api/v1/projects/{pid}/autonomy-policy",
        headers=H,
        json={"scope": "project", "level": "high"},
    )
    assert r.status_code == 200
    row = r.json()["data"]
    assert row["scope"] == "project" and row["level"] == "high"

    # 再 PUT 同 scope → upsert 改 level（不新增行）
    r2 = await client.put(
        f"/api/v1/projects/{pid}/autonomy-policy",
        headers=H,
        json={"scope": "project", "level": "low"},
    )
    assert r2.json()["data"]["level"] == "low"

    lst = (await client.get(f"/api/v1/projects/{pid}/autonomy-policy", headers=H)).json()["data"]
    assert len(lst) == 1
    assert lst[0]["scope"] == "project" and lst[0]["level"] == "low"


@pytest.mark.asyncio
async def test_autonomy_policy_rejects_bad_values(client):
    pid = await _new_project(client)
    bad_scope = await client.put(
        f"/api/v1/projects/{pid}/autonomy-policy",
        headers=H,
        json={"scope": "nope", "level": "high"},
    )
    assert bad_scope.status_code == 422
    bad_level = await client.put(
        f"/api/v1/projects/{pid}/autonomy-policy",
        headers=H,
        json={"scope": "project", "level": "turbo"},
    )
    assert bad_level.status_code == 422


# ===========================================================================
# 3. POST node pause：节点置 paused
# ===========================================================================
@pytest.mark.asyncio
async def test_pause_node(client):
    pid = await _new_project(client)
    # manual 档造图：节点会被 autonomy 持有为 paused（first node），便于验证 pause 之外的态。
    # 这里用 Auto 造图（全 succeeded），再对一个新 pending 节点验证 pause。
    # 改用 manual 造图：首节点 paused、其余 pending（下游因上游未 succeeded 不就绪仍 pending）。
    gid = await _plan_graph(pid, hitl="Manual")
    r = await client.get(f"/api/v1/projects/{pid}/taskgraph?graph_id={gid}", headers=H)
    nodes = r.json()["data"]["nodes"]
    # manual 档：req-ord 被 paused，req-crd/req-prd 仍 pending
    pending = [n for n in nodes if n["status"] == "pending"]
    assert pending, "manual 档应有 pending 下游节点可暂停"
    target = pending[0]

    pr = await client.post(
        f"/api/v1/projects/{pid}/taskgraph/nodes/{target['id']}/pause", headers=H
    )
    assert pr.status_code == 200
    snap = pr.json()["data"]
    paused = next(n for n in snap["nodes"] if n["id"] == target["id"])
    assert paused["status"] == "paused"


# ===========================================================================
# 3b. POST node resume：manual 档 paused 首节点续跑并驱动下游
# ===========================================================================
@pytest.mark.asyncio
async def test_resume_node(client):
    pid = await _new_project(client)
    # 先 manual 档造图（无 policy → from_hitl_mode(Manual)=manual）：req-ord 被持有为 paused。
    gid = await _plan_graph(pid, hitl="Manual")
    r = await client.get(f"/api/v1/projects/{pid}/taskgraph?graph_id={gid}", headers=H)
    nodes = {n["nodeKey"]: n for n in r.json()["data"]["nodes"]}
    assert nodes["req-ord"]["status"] == "paused"

    # 造图后再写 project=high 策略：resume_node 解析 level 时命中该 policy → high，
    # 续跑 req-ord 后驱动下游也自治跑完（验证 resume 走 Orchestrator 的 level 解析）。
    await client.put(
        f"/api/v1/projects/{pid}/autonomy-policy",
        headers=H,
        json={"scope": "project", "level": "high"},
    )

    # resume 经 Orchestrator 解析 level（此时有 project=high policy）→ 续跑 + 驱动下游全 succeeded
    rr = await client.post(
        f"/api/v1/projects/{pid}/taskgraph/nodes/{nodes['req-ord']['id']}/resume", headers=H
    )
    assert rr.status_code == 200
    snap = {n["nodeKey"]: n for n in rr.json()["data"]["nodes"]}
    assert all(n["status"] == "succeeded" for n in snap.values())


# ===========================================================================
# 4. rerun（带 inputSnapshot）：重置后 high 档自治重跑 succeeded
# ===========================================================================
@pytest.mark.asyncio
async def test_rerun_node_with_input_snapshot(client):
    pid = await _new_project(client)
    gid = await _plan_graph(pid, hitl="Auto")  # 全 succeeded
    r = await client.get(f"/api/v1/projects/{pid}/taskgraph?graph_id={gid}", headers=H)
    nodes = {n["nodeKey"]: n for n in r.json()["data"]["nodes"]}
    ord_node = nodes["req-ord"]
    assert ord_node["status"] == "succeeded"

    rr = await client.post(
        f"/api/v1/projects/{pid}/taskgraph/nodes/{ord_node['id']}/rerun",
        headers=H,
        json={"inputSnapshot": {"note": "edited"}},
    )
    assert rr.status_code == 200
    snap = {n["nodeKey"]: n for n in rr.json()["data"]["nodes"]}
    # high 档自治：rerun 重置 req-ord+脏传播下游 → run 全部重跑回 succeeded
    assert snap["req-ord"]["status"] == "succeeded"
    assert snap["req-ord"]["attempt"] == 1  # rerun attempt+1
    assert snap["req-ord"]["inputSnapshot"] == {"note": "edited"}
    assert all(n["status"] == "succeeded" for n in snap.values())


@pytest.mark.asyncio
async def test_rerun_node_not_found(client):
    pid = await _new_project(client)
    rr = await client.post(
        f"/api/v1/projects/{pid}/taskgraph/nodes/nonexistent-id/rerun", headers=H
    )
    assert rr.status_code == 404


# ===========================================================================
# 5. 鉴权：缺 Bearer → 401
# ===========================================================================
@pytest.mark.asyncio
async def test_auth_required(client):
    pid = await _new_project(client)
    r = await client.get(f"/api/v1/projects/{pid}/taskgraph")  # 无 Bearer
    assert r.status_code == 401
    r2 = await client.get(f"/api/v1/projects/{pid}/autonomy-policy")
    assert r2.status_code == 401
