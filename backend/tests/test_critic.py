"""Critic Agent 单测（P2·步骤2）：stub 确定性 / 解析容错 / review 阈值判定。"""
import pytest

from app.core.llm import critique, _stub_critique, _parse_critique_json
from app.agents.critic.agent import review
from app.config import settings


@pytest.mark.asyncio
async def test_stub_critique_deterministic():
    content = "- CR-001 登录（上溯：R-001）\n" + "详细描述。" * 50
    a = _stub_critique("crd", content)
    b = _stub_critique("crd", content)
    assert a == b  # 双跑一致（铁律#3）
    assert 0.0 <= a["score"] <= 1.0
    assert set(a) >= {"score", "passed", "issues", "suggestions"}


def test_stub_critique_penalizes_missing_traceability():
    good = "- CR-001 登录（上溯：R-001）\n" + "x" * 200
    bad = "一段没有编号也没有上溯的短文本"
    assert _stub_critique("crd", good)["score"] > _stub_critique("crd", bad)["score"]
    assert any(i["severity"] == "high" for i in _stub_critique("crd", bad)["issues"])


def test_parse_critique_json_fenced():
    raw = '前言\n```json\n{"score": 0.9, "issues": [], "suggestions": []}\n```\n后记'
    obj = _parse_critique_json(raw)
    assert obj["score"] == 0.9
    assert obj["passed"] is False  # 缺失字段被补全为 False


def test_parse_critique_json_rejects_missing_score():
    with pytest.raises(ValueError):
        _parse_critique_json('{"foo": 1}')


@pytest.mark.asyncio
async def test_critique_stub_endtoend():
    out = await critique("crd", "- CR-001（上溯：R-001）\n" + "x" * 200)
    assert set(out) >= {"score", "issues", "suggestions"}
    assert 0.0 <= out["score"] <= 1.0


@pytest.mark.asyncio
async def test_review_threshold_independent_of_llm_selfeval(monkeypatch):
    """review 用 critic_pass_score 判 passed，覆盖 LLM 自评的 passed（R2-2）。"""
    from app.agents.critic import agent as critic_agent

    async def fake_critique(kind, content, upstream=""):
        return {"score": 0.72, "passed": True, "issues": [], "suggestions": ["x"]}

    monkeypatch.setattr(critic_agent, "critique", fake_critique)
    monkeypatch.setattr(settings, "critic_pass_score", 0.7)
    r = await review("crd", "x")
    assert r["passed"] is True and r["score"] == 0.72

    monkeypatch.setattr(settings, "critic_pass_score", 0.8)
    r2 = await review("crd", "x")
    assert r2["passed"] is False  # 0.72 < 0.8


def test_p2_events_in_whitelist():
    """P2 三个新 SSE 事件必须在 EVENTS 白名单（跨栈契约 D9，不可绕过）。"""
    from app.core.events import EVENTS

    assert {"critic.review.created", "rework.started", "rework.exhausted"} <= EVENTS
