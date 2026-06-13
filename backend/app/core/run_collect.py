"""单次 Agent 运行期间的旁路收集通道（P1b⑨：tool_calls / prompt_snapshot）。

仿 ``prompt_ctx`` / ``model_ctx`` 的 contextvar 范式：``record_agent_run``
（services/agent_run.py）在 ``yield`` 前 ``start_collect()`` 开一个收集器并
入栈 ContextVar；core/llm 的真实 provider 路径在 tool.call 发布点 /
system prompt 拼接点旁路调 ``record_tool_call`` / ``record_prompt`` 推入；
``record_agent_run`` 收尾时把收集结果写入 AgentRun，并 ``reset(token)`` 恢复上层。

设计要点：
- 纯内存、无 IO；记录失败绝不阻断主流程（与 record_agent_run 旁路精神一致）。
- 无活跃收集器时调 record_* 静默跳过（非收集上下文不报错），故 stub 路径
  （不经真实 provider）自然收集为空 —— tool_calls=[] / prompt_snapshot=None，
  与 P1a 语义一致（零回归）。
- contextvar 随 asyncio 任务上下文自然传递；并发 task 各自隔离，逐次执行不残留。
"""
import contextvars


class RunCollector:
    """单次运行的收集容器：工具调用列表 + 最新一次真实 system prompt 快照。"""

    def __init__(self) -> None:
        self.tool_calls: list[dict] = []
        self.prompt_snapshot: str | None = None


_collector: contextvars.ContextVar[RunCollector | None] = contextvars.ContextVar(
    "active_run_collector", default=None
)


def start_collect() -> tuple[RunCollector, contextvars.Token]:
    """新建收集器并入栈当前 ContextVar，返回 (collector, token)。

    token 供收尾时 ``reset`` 恢复上层收集器（支持嵌套，逐节点隔离）。
    """
    c = RunCollector()
    token = _collector.set(c)
    return c, token


def record_tool_call(call: dict) -> None:
    """把一次工具调用 dict 追加到当前活跃收集器（无活跃收集器则静默跳过）。"""
    c = _collector.get()
    if c is not None:
        c.tool_calls.append(call)


def record_prompt(snapshot: str) -> None:
    """记录当前真实 system prompt 快照（latest 覆盖；空串忽略；无收集器跳过）。"""
    if not snapshot or not snapshot.strip():
        return
    c = _collector.get()
    if c is not None:
        c.prompt_snapshot = snapshot


def reset(token: contextvars.Token) -> None:
    """ContextVar.reset，恢复上层收集器。"""
    _collector.reset(token)
