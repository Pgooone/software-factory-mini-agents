"""stage_map 纯单测（P1b·WBS②）：不引 app / 不引 conftest 夹具，纯函数断言。

覆盖：
① STAGE_13 与 frontend/src/lib/stages.ts 逐字一致（硬编码期望列表）；
② to_flow 幂等（7 段 STAGE_FLOW 键原样返回）；
③ material/requirement/design 三项硬化映射正确；
④ 占位键 / 未知键行为（抛 AppError 422）。
"""
import pytest

from app.agents.orchestrator.stage_map import STAGE_13, STAGE_13_TO_FLOW, to_flow
from app.agents.orchestrator.gates import STAGE_FLOW
from app.core.errors import AppError


# ① STAGE_13 逐字对齐 stages.ts:31-43（key + 顺序）
def test_stage_13_逐字对齐_stages_ts():
    期望 = (
        "material",
        "requirement",
        "design",
        "develop",
        "review",
        "unit-test",
        "integration",
        "deploy",
        "system-test",
        "converge",
        "release",
        "operate",
        "feedback",
    )
    assert STAGE_13 == 期望
    assert len(STAGE_13) == 13


# ② to_flow 对 7 段 STAGE_FLOW 键幂等（原样返回）——门禁收口零回归前提
@pytest.mark.parametrize("key", STAGE_FLOW)
def test_to_flow_对7段键幂等(key):
    assert to_flow(key) == key


# ③ material/requirement/design 三项硬化映射正确
def test_to_flow_硬化三项映射():
    assert to_flow("material") == "material"
    assert to_flow("requirement") == "requirement"
    assert to_flow("design") == "S2_design"


# 三项硬化映射在 STAGE_13_TO_FLOW 表中也须正确登记
def test_映射表硬化三项():
    assert STAGE_13_TO_FLOW["material"] == "material"
    assert STAGE_13_TO_FLOW["requirement"] == "requirement"
    assert STAGE_13_TO_FLOW["design"] == "S2_design"


# 硬化映射的目标值必须是合法的 7 段 STAGE_FLOW 成员（域不互窜）
def test_硬化映射目标在7段内():
    for v in ("material", "requirement", "S2_design"):
        assert v in STAGE_FLOW


# ④a 占位 13-stage 键（映射 None，待 P3-P5 确认）→ 抛 422
@pytest.mark.parametrize(
    "key",
    [
        "develop",
        "review",
        "unit-test",
        "integration",
        "deploy",
        "system-test",
        "converge",
        "release",
        "operate",
        "feedback",
    ],
)
def test_to_flow_占位键抛422(key):
    # 占位键确实登记在表中但值为 None
    assert key in STAGE_13_TO_FLOW and STAGE_13_TO_FLOW[key] is None
    with pytest.raises(AppError) as ei:
        to_flow(key)
    assert ei.value.status == 422


# ④b 完全未知键 → 抛 422
@pytest.mark.parametrize("key", ["", "foo", "S9_unknown", "Material", "REQUIREMENT"])
def test_to_flow_未知键抛422(key):
    with pytest.raises(AppError) as ei:
        to_flow(key)
    assert ei.value.status == 422


# 幂等再确认：to_flow(to_flow(x)) == to_flow(x)（对所有可成功归一的键）
def test_to_flow_二次归一不变():
    可归一 = list(STAGE_FLOW) + ["material", "requirement", "design"]
    for k in 可归一:
        once = to_flow(k)
        assert to_flow(once) == once
