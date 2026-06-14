# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

软件工厂缩小版（Software Factory Mini）：S3 系列（M1–M3 + M-SET）的可运行实现。技术基线＝方案甲（Pi 多 target 抽象 + Next.js 14 前端 + FastAPI 后端）。

**核心设计：同一套业务代码，本地零依赖 / 云端真实组件，靠环境变量切换，不改业务逻辑。**

| 维度 | 本地默认 | 云端切换（环境变量） |
|---|---|---|
| 数据库 | SQLite (aiosqlite)，首启自动建表 | `DATABASE_URL=postgresql+asyncpg://…` |
| 事件总线 | 进程内 pub/sub（带 Last-Event-ID 回放） | `EVENT_BACKEND=redis` + `REDIS_URL` |
| LLM | `stub`（离线确定性，双跑 sha256 一致） | `LLM_PROVIDER=anthropic\|pi` + `LLM_API_KEY` |
| 部署 | 直接起进程 | `docker compose up -d` + nginx 反代 |

## 端口（单一配置源）

根目录 **`ports.env`** 是唯一端口来源：后端 `8001`、前端 `3001`、agent-service `9100`。所有启动脚本（`start.sh/start.bat/stop.sh/scripts/*`）都读它。改端口只改这一个文件。Docker 用 `docker-compose.yml` 里的同名变量（`.env` 可覆盖，改后须同步 `nginx/nginx.conf`）。

## 常用命令

### 后端（Python 3.11+，目录 `backend/`）
```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv/Scripts/pip
.venv/bin/python -m uvicorn app.main:app --port 8001 --reload
```
验证：http://localhost:8001/docs ，健康检查 `GET /api/v1/health`。SQLite 文件落在 `backend/sfmini.db`。

### 前端（目录 `frontend/`）
```bash
npm install
cp .env.example .env.local
npm run dev          # 开发
npm run build        # 构建
npm run lint         # ESLint
npm run typecheck    # tsc --noEmit
```
前端经 `next.config.mjs` 的 rewrites 把 `/api/v1/*` 代理到后端（`BACKEND_ORIGIN`，默认 8001），SSE 直通。

### agent-service（Node + TypeScript，目录 `agent-service/`）
```bash
npm run dev          # tsx watch
npm run build        # tsc
npm test             # tsx --test src/**/*.test.ts
```

### 测试（目录 `backend/`，用 venv 的 python）
```bash
python -m tests.poc1_material_parse                       # POC-1 资料解析
python -m tests.poc2_delegate                             # POC-2 委派环路
python -m pytest tests/test_integration.py -q             # 集成测试（约 12 项）
python -m pytest tests/test_integration.py::测试名 -q      # 跑单个测试
python -m tests.smoke_e2e                                 # 端到端冒烟
python -m tests.verify_20260603                           # 20260603 变更验收
bash scripts/test_all.sh                                  # 一键全跑
```
注意 POC / smoke / verify 是 `python -m tests.xxx` 形式（独立可执行脚本），只有 `test_integration.py` 走 pytest。

## 架构大图

三个互相协作的服务，请求/响应统一信封：成功 `{data, meta}`，错误 `{error:{code,message,details,requestId}}`。鉴权为单工作区 `Authorization: Bearer <token>`，无 RBAC。

### 后端分层（`backend/app/`）
- `core/` — 横切基础设施：`errors`（AppError + 全局 handler）、`events`（内存事件总线，SSE 的发布订阅源）、`crypto`（AES-256-GCM 密钥加密）、`blob`（工件二进制存储）、`llm`（**Provider 抽象**：stub/anthropic/openai 兼容流式）、`observability`、`prompt_ctx`/`model_ctx`（会话级 active prompt/model 的 contextvar）。
- `models/` — SQLAlchemy 实体，SQLite/PG 通用。
- `schemas/` — pydantic I/O 契约。
- `api/v1/` — 全部 REST 路由，在 `__init__.py` 聚合挂载（projects/sessions/messages/materials/artifacts/tasks/pending_changes/stage_gates/rtm/settings/delegate/selfcheck/files/capability/agent_prompts/skills/notifications/internal）。
- `agents/` — 业务智能体：`material/`（资料解析管线 detect→extract→structure→consistency→readiness）、`requirement/`（三件套生成 + RTM 节点/边抽取）、`orchestrator/`（**状态机** + DAG 调度 + policy 策略 + gates 阶段门）。
- `services/` — 领域服务：rtm、selfcheck/triple_check（三检：完备/一致/可测）、finalize（定稿门禁）、settings/settings_io、prompt_resolve/prompt_seed。
- `delegate/` — 方案 C 委派：`base`(抽象) + 适配器(`pi_native`/`claude_code`/`generic_http` mock) + `redact`(脱敏) + `fallback`(降级链) + `service`(编排) + `registry`(target 注册)。
- `sse.py` — SSE 通道；`main.py` — 应用装配 + lifespan 建表 + 临时文件清理后台任务；`db_init.py` — `create_all` + 增量列幂等 `ALTER`（本地无 alembic）。

### 关键贯穿契约
- **SSE 十二事件**（前后端契约，不可随意改名）：`message.delta` / `message.end` / `task.update` / `artifact.created` / `hitl.request` / `stage.gate` / `tool.call` / `agentrun.created` / `agentrun.updated` / `critic.review.created` / `rework.started` / `rework.exhausted`。两个等价端点：`/sessions/{sid}/stream` 与 `/sessions/{sid}/messages/stream`。（2026-06-13 G9 回补七事件；2026-06-14 P1a 增 `agentrun.*` 两类；P2 增 `critic.review.created`/`rework.*` 三类，以 `core/events.py` 白名单为准。）
- **HITL 三档**：`Auto`/`Semi`/`Manual`。Semi/Manual 下 Agent 的变更先入 `pending_change`（待定区）+ 发 `hitl.request`，经人工确认才落库；Manual 还会阻断直接返回 `pending_approval`。
- **RTM 边方向**：`from=下游/子, to=上游/父, relation=derives`；覆盖率门限 **0.85**。
- **三件套上游链**：`ord → crd → prd`（`UPSTREAM`/`LAYER` 定义在 orchestrator 状态机）。
- **委派降级铁律**：`agent-service`/Pi 不可达时自动回落 `stub`（保证 CI 与本地零依赖跑通）；LLM API Key 仅注入内存，不落盘、不进镜像层。
- **密钥安全**：端点 API Key 经 AES-256-GCM 加密落库，前端只见 `••••末4位` 与 `hasKey`。

### 前端（`frontend/src/`，Next.js 14 App Router）
- 状态：Zustand（`stores/`：artifact/session/hitl/stage/task/setting/trace/toolcall/editTarget）+ TanStack Query；UI 用 Radix + Tailwind。
- `lib/api.ts` 是后端调用唯一入口；`lib/` 还含 hitl/stages/export/utils 等共享逻辑。
- 主工作台是五区栅格外壳（`components/shell`、`main`、`chat`、`requirement`、`artifact`、`ui`），路由 `app/p/[pid]`。

### agent-service（`agent-service/src/`，Node + Pi agent core）
内嵌 `@earendil-works/pi-agent-core`，fastify + WebSocket 暴露 `/v1/*`，鉴权复用同一 Bearer。`tools/`（parseMaterial/artifactWrite/delegate/stageGate/skill…）、`hooks/`（pathGuard/redact/audit/compaction）、`skills/`（frontmatter + resourceLoader 加载技能）。错误统一 502 便于 Python 侧 `raise_for_status` 回落 stub。

## 改动约定（来自仓库现状）
- 后端给数据库加列：在 `db_init.py` 的 `_INCREMENTAL_COLUMNS` 登记幂等 `ALTER`，并改对应 `models/entities.py`（本地无 alembic）。
- ORD 接口在后端保留、仅前端隐藏（见 `PLAN-20260603.md` 第七节）；改前端标签不要删后端 ORD 路由。
- 端口、SSE 事件名、RTM 边方向、HITL 档位是前后端硬契约，改任一侧都要同步另一侧。

## 参考文档
- `README.md` — 功能覆盖矩阵、本地/云端启动、设计取舍表。
- `PLAN-20260603.md` — 20260603 需求变更的后端/前端任务清单与流程。
- `PROGRESS.md` / `PROGRESS-pi.md` — 实现进度与契约（断点续传用）。
- `AI-DELIVERY-DOCS/` — 工作总结与方案甲影响评估。
