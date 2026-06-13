"""WBS⑤ 单测：core.llm.plan_taskgraph + _stub_plan（纯逻辑，不需 DB）。

覆盖：
- stub 确定性（双跑结构完全一致，含 sha256 指纹相等）；
- 返回 dict 满足契约形状（nodes/edges 字段齐全、stage 是合法 13-stage、
  edges 引用的 node_key 均存在）；
- stub 图无环（复用 dag._toposort 的环检测）。
自检环境：
  cd 重构后/backend && PYTHONPATH=/tmp/p1a-libs python3 -m pytest tests/test_plan_taskgraph.py -q
"""
import asyncio
import hashlib
import json

from app.core.llm import plan_taskgraph, _stub_plan, _parse_plan_json
from app.agents.orchestrator.stage_map import STAGE_13
from app.agents.orchestrator.dag import DagScheduler

# 契约规定的节点 / 边必备字段
_NODE_KEYS = {"node_key", "stage", "agent_role", "title", "input_artifact_ids"}
_EDGE_KEYS = {"from", "to", "relation"}


def _fingerprint(graph: dict) -> str:
    """对图做结构指纹（键序无关），用于「双跑完全一致」断言。"""
    return hashlib.sha256(
        json.dumps(graph, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _assert_contract(graph: dict) -> None:
    """断言图满足 TaskGraph 契约形状。"""
    assert isinstance(graph, dict)
    assert isinstance(graph["nodes"], list) and isinstance(graph["edges"], list)
    keys = set()
    for n in graph["nodes"]:
        assert _NODE_KEYS <= set(n), f"节点缺字段：{_NODE_KEYS - set(n)}"
        assert n["stage"] in STAGE_13, f"stage {n['stage']!r} 不是合法 13-stage 键"
        assert isinstance(n["input_artifact_ids"], list)
        keys.add(n["node_key"])
    assert len(keys) == len(graph["nodes"]), "node_key 必须图内唯一"
    for e in graph["edges"]:
        assert _EDGE_KEYS <= set(e), f"边缺字段：{_EDGE_KEYS - set(e)}"
        assert e["from"] in keys, f"边 from={e['from']!r} 引用了不存在的节点"
        assert e["to"] in keys, f"边 to={e['to']!r} 引用了不存在的节点"


def _assert_acyclic(graph: dict) -> None:
    """复用 dag._toposort 的环检测：把图转 deps[from]=[to] 喂拓扑排序，有环则 raise。"""
    class _N:
        def __init__(self, code: str):
            self.code = code

    tasks = [_N(n["node_key"]) for n in graph["nodes"]]
    deps: dict[str, list[str]] = {}
    for e in graph["edges"]:
        deps.setdefault(e["from"], []).append(e["to"])
    sched = DagScheduler(db=None, runner=None)
    layers = sched._toposort(tasks, deps)  # 有环会 raise ValueError("DAG has a cycle")
    flat = [c for layer in layers for c in layer]
    assert len(flat) == len(graph["nodes"]), "拓扑排序应覆盖全部节点（无环 + 无孤立丢失）"


def test_stub_plan_deterministic():
    """stub 双跑结构完全一致（确定性，无随机/无时间/无外网）。"""
    g1 = _stub_plan("requirement", goal="生成三件套")
    g2 = _stub_plan("requirement", goal="生成三件套")
    assert g1 == g2
    assert _fingerprint(g1) == _fingerprint(g2)


def test_stub_plan_contract_shape():
    """stub 返回满足契约形状（字段齐全 / 合法 stage / 边引用存在）。"""
    g = _stub_plan("requirement", goal="生成三件套")
    _assert_contract(g)
    # requirement 阶段按 ord→crd→prd 线性链产 3 节点 2 边
    assert [n["node_key"] for n in g["nodes"]] == ["req-ord", "req-crd", "req-prd"]
    assert all(n["stage"] == "requirement" for n in g["nodes"])
    assert all(n["agent_role"] == "agent:requirement" for n in g["nodes"])
    # 首节点无上游输入，下游节点输入串联上游 node_key
    assert g["nodes"][0]["input_artifact_ids"] == []
    assert g["nodes"][1]["input_artifact_ids"] == ["req-ord"]
    assert g["nodes"][2]["input_artifact_ids"] == ["req-crd"]
    # 边方向：from=下游依赖者、to=上游被依赖
    assert {"from": "req-crd", "to": "req-ord", "relation": "depends_on"} in g["edges"]
    assert {"from": "req-prd", "to": "req-crd", "relation": "depends_on"} in g["edges"]


def test_stub_plan_acyclic_linear():
    """stub 图无环（线性链）。"""
    g = _stub_plan("requirement", goal="生成三件套")
    _assert_acyclic(g)


def test_stub_plan_non_requirement_empty():
    """P1b 只对 requirement 开图；其余阶段返回空图（占位）。"""
    g = _stub_plan("material", goal="解析资料")
    assert g == {"nodes": [], "edges": []}
    _assert_contract(g)  # 空图也满足契约


def test_plan_taskgraph_falls_back_to_stub():
    """默认 stub provider（无 key、无会话级模型）→ plan_taskgraph 回落 _stub_plan，
    且结果与直接调 _stub_plan 一致（确定性贯穿公开入口）。"""
    g = asyncio.run(plan_taskgraph("requirement", goal="生成三件套", context={"pid": "x"}))
    _assert_contract(g)
    _assert_acyclic(g)
    assert g == _stub_plan("requirement", goal="生成三件套")


def test_plan_taskgraph_double_run_equal():
    """公开入口双跑结构一致（CI 零依赖确定性铁律）。"""
    g1 = asyncio.run(plan_taskgraph("requirement", goal="g", context=None))
    g2 = asyncio.run(plan_taskgraph("requirement", goal="g", context=None))
    assert _fingerprint(g1) == _fingerprint(g2)


def test_parse_plan_json_tolerates_fences():
    """_parse_plan_json 容忍 ```json 围栏 + 前后说明文字。"""
    raw = (
        "这是规划结果：\n```json\n"
        '{"nodes":[{"node_key":"a","stage":"requirement","agent_role":"r",'
        '"title":"t","input_artifact_ids":[]}],"edges":[]}\n```\n完成。'
    )
    obj = _parse_plan_json(raw)
    assert obj["nodes"][0]["node_key"] == "a"
    assert obj["edges"] == []
