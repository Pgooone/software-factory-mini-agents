"""services/autonomy.py 纯逻辑单测（P1b·WBS③）。

纯函数断言：不引 app 启动链、不引 conftest 夹具、不碰 DB。
覆盖：①needs_approval 四档 × 五 ActionKind 真值表全枚举；
②resolve_level scope 就近覆盖；③from_hitl_mode/to_hitl_mode 三档↔四档翻译。
"""
import pytest

from app.services.autonomy import (
    DEFAULT_LEVEL,
    needs_approval,
    resolve_level,
    from_hitl_mode,
    to_hitl_mode,
)

ACTIONS = ["stage_advance", "sensitive_tool", "gate_check", "critic_alert", "normal_write"]


# ---------------------------------------------------------------------------
# ① needs_approval 真值表全枚举（四档 × 五动作 = 20 个断言）
# ---------------------------------------------------------------------------
# 预期真值表（细化 D4 第 41-44 行权威）：
#   manual = 全 True；low = stage_advance+sensitive_tool；
#   medium = gate_check+critic_alert；high = 全 False
_EXPECTED = {
    ("manual", "stage_advance"): True,
    ("manual", "sensitive_tool"): True,
    ("manual", "gate_check"): True,
    ("manual", "critic_alert"): True,
    ("manual", "normal_write"): True,
    ("low", "stage_advance"): True,
    ("low", "sensitive_tool"): True,
    ("low", "gate_check"): False,
    ("low", "critic_alert"): False,
    ("low", "normal_write"): False,
    ("medium", "stage_advance"): False,
    ("medium", "sensitive_tool"): False,
    ("medium", "gate_check"): True,
    ("medium", "critic_alert"): True,
    ("medium", "normal_write"): False,
    ("high", "stage_advance"): False,
    ("high", "sensitive_tool"): False,
    ("high", "gate_check"): False,
    ("high", "critic_alert"): False,
    ("high", "normal_write"): False,
}


@pytest.mark.parametrize("key,expected", list(_EXPECTED.items()))
def test_needs_approval_真值表全枚举(key, expected):
    level, action = key
    assert needs_approval(level, action) is expected


def test_manual_全动作都要批准():
    assert all(needs_approval("manual", a) for a in ACTIONS)


def test_high_全动作都不要批准():
    assert not any(needs_approval("high", a) for a in ACTIONS)


def test_low_仅阶段跳转与敏感工具():
    assert needs_approval("low", "stage_advance") is True
    assert needs_approval("low", "sensitive_tool") is True
    assert all(needs_approval("low", a) is False for a in ("gate_check", "critic_alert", "normal_write"))


def test_medium_仅门禁与critic介入():
    assert needs_approval("medium", "gate_check") is True
    assert needs_approval("medium", "critic_alert") is True
    assert all(needs_approval("medium", a) is False for a in ("stage_advance", "sensitive_tool", "normal_write"))


def test_needs_approval_未知档位抛错():
    with pytest.raises(ValueError):
        needs_approval("auto", "stage_advance")  # type: ignore[arg-type]


def test_needs_approval_未知动作抛错():
    with pytest.raises(ValueError):
        needs_approval("manual", "delete_repo")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# ② resolve_level scope 就近覆盖（agent > stage > project > 默认 medium）
# ---------------------------------------------------------------------------
def _policy(scope, level, *, stage="", agent_role=""):
    """构造等价 dict 形态的 AutonomyPolicy（resolve_level 兼容 dict / ORM）。"""
    return {"scope": scope, "stage": stage, "agent_role": agent_role, "level": level}


def test_resolve_空列表回默认medium():
    assert resolve_level([]) == DEFAULT_LEVEL == "medium"


def test_resolve_仅项目级():
    policies = [_policy("project", "high")]
    assert resolve_level(policies, agent_role="agent:requirement", stage="requirement") == "high"


def test_resolve_stage覆盖project():
    policies = [
        _policy("project", "high"),
        _policy("stage", "low", stage="requirement"),
    ]
    assert resolve_level(policies, stage="requirement") == "low"


def test_resolve_agent覆盖stage与project():
    policies = [
        _policy("project", "high"),
        _policy("stage", "low", stage="requirement"),
        _policy("agent", "manual", agent_role="agent:requirement"),
    ]
    got = resolve_level(policies, agent_role="agent:requirement", stage="requirement")
    assert got == "manual"


def test_resolve_stage不匹配则不命中():
    policies = [_policy("stage", "low", stage="design")]
    # 查 requirement 阶段，design 策略不命中 -> 回默认
    assert resolve_level(policies, stage="requirement") == DEFAULT_LEVEL


def test_resolve_agent不匹配回退stage():
    policies = [
        _policy("stage", "low", stage="requirement"),
        _policy("agent", "manual", agent_role="agent:design"),
    ]
    # 查 agent:requirement 不命中 agent 策略 -> 回退 stage 命中 low
    assert resolve_level(policies, agent_role="agent:requirement", stage="requirement") == "low"


def test_resolve_不传stage时stage策略不命中():
    policies = [_policy("stage", "low", stage="requirement")]
    assert resolve_level(policies) == DEFAULT_LEVEL


# ---------------------------------------------------------------------------
# ③ from_hitl_mode / to_hitl_mode 三档 ↔ 四档翻译
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "hitl,level",
    [("Auto", "high"), ("Semi", "medium"), ("Manual", "manual")],
)
def test_from_hitl_mode_三档映射(hitl, level):
    assert from_hitl_mode(hitl) == level


def test_from_hitl_mode_空值回默认():
    assert from_hitl_mode(None) == DEFAULT_LEVEL
    assert from_hitl_mode("") == DEFAULT_LEVEL


def test_from_hitl_mode_未知值回默认():
    assert from_hitl_mode("Bogus") == DEFAULT_LEVEL


@pytest.mark.parametrize(
    "level,hitl",
    [("high", "Auto"), ("medium", "Semi"), ("low", "Semi"), ("manual", "Manual")],
)
def test_to_hitl_mode_四档归并三档(level, hitl):
    assert to_hitl_mode(level) == hitl
