"""AgentRun 观测记录（P1a · 旁路埋点）。

在执行处用 async 上下文管理器把单次 Agent 运行记录为 AgentRun，仿
``core/observability.span`` 范式。**记录失败一律不阻断主流程**（观测是旁路）。
``tool_calls`` 留空、``prompt_snapshot`` 降级（P1a D3，真实收集留 P1b）。

注意（async commit expire 坑）：AsyncSession 默认 expire_on_commit=True，
commit 后再读 ORM 属性会触发同步 IO 报错。故收尾时只对 run **写**属性、
用局部变量（run_id/started_iso）做读，不在 commit 后读 run 的字段。
"""
import asyncio
import logging
import time
import contextlib
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ..models.entities import AgentRun
from ..core.events import publish
from ..core.run_collect import start_collect, reset as _reset_collect

log = logging.getLogger("factory")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunHandle:
    """记录句柄：业务侧执行完用 ``.output_artifact_id = <id>`` 回填产出工件。"""

    def __init__(self, run: AgentRun | None):
        self.run = run
        self.run_id: str | None = None  # 创建后缓存（commit 前算出），供调用方安全读取
        self.output_artifact_id: str | None = None


@contextlib.asynccontextmanager
async def record_agent_run(
    db: AsyncSession,
    pid: str | None,
    stage: str,
    agent_role: str,
    *,
    input_artifact_ids: list[str] | None = None,
    autonomy_level: str = "semi",
):
    """旁路记录一次 Agent 执行为 AgentRun。

    用法::

        async with record_agent_run(db, pid, "material", "agent:material") as run:
            ...执行...
            run.output_artifact_id = art_id

    - pid 为空：不记录，产出空句柄，业务照常执行。
    - 创建/收尾失败：吞掉，不阻断主流程。
    - 业务抛错（含 CancelledError）：记 failed/cancelled 后原样重抛。
    """
    if not pid:
        yield RunHandle(None)
        return

    t0 = time.monotonic()
    started_iso = _now_iso()
    run = AgentRun(
        project_id=pid,
        stage=stage,
        agent_role=agent_role,
        input_artifact_ids=input_artifact_ids or [],
        tool_calls=[],  # P1a 降级留空（D3）
        status="running",
        autonomy_level=autonomy_level,
        timing={"startedAt": started_iso},
    )
    handle = RunHandle(run)
    run_id: str | None = None
    try:
        db.add(run)
        await db.flush()  # 生成 PK；flush 不 expire，可安全取 id
        run_id = str(run.id)
        handle.run_id = run_id  # 缓存到句柄：commit 后 run 属性失效，调用方读 handle.run_id 而非 run.id
        await db.commit()
        with contextlib.suppress(Exception):
            await publish(
                str(pid),
                "agentrun.created",
                {
                    "run_id": run_id,
                    "project_id": str(pid),
                    "agent": agent_role,
                    "stage": stage,
                    "status": "running",
                    "started_at": started_iso,
                },
            )
    except Exception:
        log.warning("agentrun.create failed", exc_info=True)
        with contextlib.suppress(Exception):
            await db.rollback()
        run_id = None  # 创建失败则不收尾

    # P1b⑨：run 创建成功后开旁路收集通道（contextvar）。真实 provider 路径
    # （core/llm anthropic/openai）会调 record_tool_call/record_prompt 推入；
    # stub 路径不经这些点 → 收集为空（与 P1a 一致，零回归）。
    collector = None
    collect_token = None
    if run_id:
        collector, collect_token = start_collect()

    status, err = "succeeded", None
    try:
        yield handle
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    except Exception as e:  # noqa: BLE001 - 记录后重抛
        status, err = "failed", str(e)
        raise
    finally:
        if run_id:
            with contextlib.suppress(Exception):
                timing = {
                    "startedAt": started_iso,
                    "endedAt": _now_iso(),
                    "durationMs": round((time.monotonic() - t0) * 1000),
                }
                run.status = status  # 仅写，不读 expired 属性
                run.output_artifact_id = handle.output_artifact_id
                run.timing = timing
                # P1b⑨：把旁路收集结果写入（仅写不读 ORM，expire 安全）。
                # 读收集器单独 suppress，收集失败不阻断收尾。
                with contextlib.suppress(Exception):
                    if collector is not None:
                        run.tool_calls = collector.tool_calls
                        run.prompt_snapshot = collector.prompt_snapshot
                await db.commit()
                await publish(
                    str(pid),
                    "agentrun.updated",
                    {
                        "run_id": run_id,
                        "status": status,
                        "ended_at": timing["endedAt"],
                        "error": err,
                    },
                )
        # P1b⑨：恢复上层收集器（放 finally 末尾确保即使收尾失败也复位，逐节点隔离）。
        if collect_token is not None:
            with contextlib.suppress(Exception):
                _reset_collect(collect_token)
