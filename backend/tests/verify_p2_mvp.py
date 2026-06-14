"""P2 MVP v1 端到端验收（stub 离线，真实编排，三对照）。

真实走后端编排（POST message → handle → Critic 评审/返工 → 落库），真实查端点。
全程 stub provider 零依赖。stub 对 stub-CRD 必给满分 1.0，故用配置驱动三对照：
  A critic_enabled=False        → 零 CriticReview（P1 零回归）
  B critic_enabled=True 阈值0.7  → 评审通过、落 CriticReview、黑板有消息
  C 阈值 1.01（满分 1.0 也够不到）→ 真实触发返工耗尽 → 强制 pending 升级（非改码）

运行：cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m tests.verify_p2_mvp
"""
import os

_DB = "/tmp/verify_p2_mvp.db"
if os.path.exists(_DB):
    os.remove(_DB)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB}"
os.environ["DB_NULL_POOL"] = "true"
os.environ["EVENT_BACKEND"] = "memory"

import asyncio  # noqa: E402

from httpx import AsyncClient, ASGITransport  # noqa: E402

H = {"Authorization": "Bearer dev-single-workspace-token"}
MATERIAL = (
    "目标：本地软件工厂聊天系统。用户：C 端开发者。"
    "流程：注册→登录→发消息→接收。验收：消息必达、端到端延迟<1s。"
)


async def _gen_crd(client, settings, *, critic, rework, pass_score, name):
    settings.critic_enabled = critic
    settings.rework_enabled = rework
    settings.critic_pass_score = pass_score
    settings.max_rework_rounds = 2
    pid = (await client.post("/api/v1/projects", headers=H, json={"name": name})).json()["data"]["id"]
    sid = (
        await client.post(
            f"/api/v1/projects/{pid}/sessions", headers=H, json={"stage": "material", "hitlMode": "Auto"}
        )
    ).json()["data"]["id"]
    await client.post(
        f"/api/v1/projects/{pid}/materials", headers=H, json={"source": MATERIAL, "isText": True}
    )
    await client.post(
        f"/api/v1/sessions/{sid}/messages",
        headers=H,
        json={"role": "user", "content": "生成 CRD", "hitlMode": "Auto"},
    )
    for _ in range(80):
        arts = (await client.get(f"/api/v1/projects/{pid}/artifacts?type=crd", headers=H)).json()["data"]
        if arts:
            return pid, arts
        await asyncio.sleep(0.1)
    return pid, []


async def _reviews(client, pid):
    return (await client.get(f"/api/v1/projects/{pid}/critic-reviews", headers=H)).json()["data"]


async def _blackboard(client, pid):
    return (await client.get(f"/api/v1/projects/{pid}/blackboard", headers=H)).json()["data"]


async def _exhausted_pendings(pid):
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models.entities import PendingChange

    async with SessionLocal() as s:
        rows = (
            await s.execute(select(PendingChange).where(PendingChange.project_id == pid))
        ).scalars().all()
    return [r for r in rows if (r.diff or {}).get("reason") == "critic_rework_exhausted"]


async def main():
    from app.config import settings
    from app.db import engine
    from app.main import app
    from app.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    ok = True
    print("=" * 66)
    print("P2 MVP v1 端到端验收（stub 离线 · 真实后端编排）")
    print("=" * 66)

    async with AsyncClient(transport=transport, base_url="http://t", timeout=30.0) as client:
        # —— A：零回归（critic 关）——
        pidA, artA = await _gen_crd(client, settings, critic=False, rework=False, pass_score=0.7, name="A")
        revA = await _reviews(client, pidA)
        a_ok = bool(artA) and len(revA) == 0
        ok &= a_ok
        print("\n[A 零回归] critic_enabled=False")
        print(f"  CRD 生成：{'✓' if artA else '✗'}（{len(artA)} 工件）")
        print(f"  CriticReview：{len(revA)} 条（应 0）{'✓' if len(revA) == 0 else '✗'}")

        # —— B：Critic 通过 ——
        pidB, _ = await _gen_crd(client, settings, critic=True, rework=True, pass_score=0.7, name="B")
        revB = await _reviews(client, pidB)
        bbB = await _blackboard(client, pidB)
        b_ok = len(revB) == 1 and revB[0]["passed"] and len(bbB) >= 1
        ok &= b_ok
        print("\n[B Critic 通过] critic_enabled=True 阈值=0.7")
        sc = revB[0]["score"] if revB else "?"
        ps = revB[0]["passed"] if revB else "?"
        print(f"  CriticReview：{len(revB)} 条 passed={ps} score={sc}（应 1 条 passed）{'✓' if b_ok else '✗'}")
        print(f"  黑板消息：{len(bbB)} 条 topic={bbB[0]['topic'] if bbB else '?'}{'✓' if bbB else '✗'}")

        # —— C：返工耗尽升级 ——
        pidC, _ = await _gen_crd(client, settings, critic=True, rework=True, pass_score=1.01, name="C")
        pcC = []
        for _ in range(30):
            pcC = await _exhausted_pendings(pidC)
            if pcC:
                break
            await asyncio.sleep(0.1)
        revC = await _reviews(client, pidC)
        c_ok = len(revC) == 3 and len(pcC) == 1
        ok &= c_ok
        print("\n[C 返工耗尽升级] critic_enabled=True rework=True 阈值=1.01（stub 满分 1.0 够不到）")
        print(f"  CriticReview：{len(revC)} 条（应 3=max_rework_rounds+1，即评审 3 轮）{'✓' if len(revC) == 3 else '✗'}")
        print(f"  耗尽升级 pending：{len(pcC)} 条 reason=critic_rework_exhausted{'✓' if pcC else '✗'}")

    await engine.dispose()  # 优雅关闭连接池，消除事件循环收尾的 aiosqlite 清理噪声
    print("\n" + "=" * 66)
    print("✅ P2 MVP v1 验收通过：零回归 / Critic 评审 / 返工耗尽升级 全链路真实跑通" if ok
          else "❌ 验收异常，请检查上方 ✗ 项")
    print("=" * 66)
    return ok


if __name__ == "__main__":
    import sys

    sys.exit(0 if asyncio.run(main()) else 1)
