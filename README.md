# Software Factory Mini · 多 Agent 软件工厂

把「资料 → 需求三件套(ORD/CRD/PRD) → 追溯矩阵(RTM) → 自检 → 定稿」全流程做成**可运行的 AI 软件工厂流水线**,并正从「确定性流水线引擎」演进为「**多 Agent 协作软件工厂**」——角色化专家 Agent 端到端协作产出 `资料 → CRD → PRD → 设计 → 原型UI → 代码`。

**核心设计哲学**:同一套业务代码,**本地零依赖 / 云端真实组件,靠环境变量切换,不改业务逻辑**。本地默认 SQLite + 进程内事件总线 + 离线确定性 LLM stub,无需 Docker/Postgres/Redis/API Key 即可完整跑通全流程;云端切换 Postgres/Redis/真实 LLM(Anthropic / DeepSeek 等 OpenAI 兼容端点)零改码。

## 技术栈

| 服务 | 目录 | 技术 | 默认端口 |
|---|---|---|---|
| 后端 | `backend/` | FastAPI · Python 3.11+ · SQLAlchemy 异步 | 8001 |
| 前端 | `frontend/` | Next.js 14 · React 18 · Zustand · TanStack Query · Tailwind | 3001 |
| Agent 服务 | `agent-service/` | Node · TypeScript · Fastify · Pi agent 内核 | 9100 |

端口集中在仓库根 `ports.env`(单一配置源,改端口只改这一处)。

## 多 Agent 重构进展(P0–P2.1)

在母体「确定性流水线」(M1–M3 + M-SET,见下)之上,按 P0–P6 路线图演进为多 Agent 协作:

| 阶段 | 内容 | 状态 |
|---|---|---|
| **P0** 内核迁移 | agent-service 内核 `pi-agent-core → pi-coding-agent`,真 DeepSeek 端到端出字 | ✅ |
| **P1a** AgentRun 观测 | 单次 Agent 运行旁路记录 + 只读观测台(列表 / 详情 / 时间线) | ✅ |
| **P1b** Planner + 任务图 + 四档自治 | PlannerService + TaskGraph + 可恢复执行器(挂起 / 单步 / 改输入重跑) + 四档自治度(全手动 / 低 / 中 / 高) | ✅ |
| **P2** Critic 评审 + 返工环 + 黑板 A2A | LLM Critic 评审产物 → 不达标带反馈自动返工 → 超轮次升级人工;黑板让 Agent 异步协同 | ✅ |
| **P2.1** 真流式接 Critic | OpenAI 兼容端点(DeepSeek)真流式生成也接评审返工 | ✅ |
| P3–P6 | 设计 / 开发 / 审查 / 单测 / 后置阶段真 Agent 化 + 协作看板 | 规划中 |

**MVP v1(P0–P2)已达成**,经 stub 离线 + 真 DeepSeek + 浏览器三重端到端验收。真 DeepSeek 实测完整 `fail → 返工 → 通过`:首轮评分 0.85 未达标 → 注入评审反馈重做 → 次轮 0.95 通过。

新能力默认旁路(`critic_enabled` / `planner_enabled` 默认关),开关关闭即字节级退回 P1 行为,**全量 162 测试零回归**。

## 系统能力(母体 M1–M3 + M-SET)

| 里程碑 | 内容 |
|---|---|
| M1 | 资料解析管线(detect→extract→structure→consistency→readiness) · 三件套生成 + RTM 抽取 · 编排状态机 · 自检 · 五区栅格前端 |
| M2 | 委派(pi / claude_code / generic_http)+ 脱敏 + 降级链 + 审计 · DAG 调度 · 重试超时 · 阶段门 |
| M3 | 三检(完备 / 一致 / 可测)+ 自检报告 + 定稿门禁 + HITL 联动 |
| M-SET | 设置 6 分类 + 端点 CRUD + 连通性测试 + 会话覆盖 + AES-256-GCM 密钥加密 |

## 快速开始(本地零依赖,无需 Docker)

前置:Node ≥ 18、Python ≥ 3.11。端口默认后端 8001 / 前端 3001(改 `ports.env`)。

一键启停:
```bash
bash start.sh [--stub|--pi]   # --stub 纯离线不起 agent-service;--pi 起
bash stop.sh
```

或手动:

**后端**
```bash
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8001 --reload
# http://localhost:8001/docs · 健康检查 GET /api/v1/health · 首启自动建表 backend/sfmini.db
```

**前端**
```bash
cd frontend && npm install && cp .env.example .env.local
npm run dev    # http://localhost:3001
```
新建项目 → 发送资料触发解析 → 生成 ORD/CRD/PRD → 矩阵中心看 RTM 覆盖率 → 运行自检并定稿。AgentRun 观测台在项目内 `/runs`(Critic 评审轨迹 / 黑板消息流 / 任务图 / 自治度)。

**测试**
```bash
cd backend
python -m pytest tests/ -q          # 全量(集成 + P0–P2 单测,162 项)
python -m tests.smoke_e2e           # 端到端冒烟
python -m tests.verify_p2_mvp       # P2 MVP 验收(零回归 / 评审 / 返工耗尽三对照)
```

## 接入真实 LLM(可选)

默认 stub 离线确定性。接 Anthropic:`LLM_PROVIDER=anthropic LLM_API_KEY=...`。接 DeepSeek 等 OpenAI 兼容端点:在设置页配置端点(base_url `https://api.deepseek.com` + model `deepseek-chat` + key),key 经 AES-256-GCM 加密落库,前端只见 `••••末4位`。开启 Critic 评审与返工:`CRITIC_ENABLED=1 REWORK_ENABLED=1`(返工通过阈值 `CRITIC_PASS_SCORE`,默认 0.7,独立于 RTM 覆盖率门限 0.85)。

## 关键贯穿契约

- **SSE 十二事件**:`message.delta / message.end / task.update / artifact.created / hitl.request / stage.gate / tool.call / agentrun.created / agentrun.updated / critic.review.created / rework.started / rework.exhausted`。
- **HITL 三档**:`Auto / Semi / Manual`;Semi/Manual 下 Agent 变更先入待定区(pending_change)+ 发 hitl.request,经人工确认才落库。
- **RTM 边方向**:`from=下游/子, to=上游/父, relation=derives`;覆盖率门限 **0.85**(规则型、可复现,与 LLM Critic 评分阈值 `critic_pass_score` 并存独立)。
- **委派降级铁律**:agent-service / Pi 不可达自动回落 stub(保 CI 与本地零依赖跑通)。
- **密钥安全**:LLM API Key 仅注入内存、不落盘;端点 Key AES-256-GCM 加密落库。

## 本地 / 云端切换(同一套代码)

| 维度 | 本地默认 | 云端切换 |
|---|---|---|
| 数据库 | SQLite (aiosqlite) | `DATABASE_URL=postgresql+asyncpg://…` |
| 事件总线 | 进程内 pub/sub + Last-Event-ID 回放 | `EVENT_BACKEND=redis` + `REDIS_URL` |
| LLM | stub(离线确定性) | `LLM_PROVIDER=anthropic\|pi` + key,或会话级 OpenAI 兼容端点 |
| 部署 | 直接起进程 | `docker compose up -d` + nginx 反代 |

```bash
cp .env.example .env   # 改 POSTGRES_PASSWORD / SECRETS_MASTER_KEY / LLM_API_KEY
docker compose up -d --build
```

## 文档导航

- **`CLAUDE.md`** — 代码级架构、命令、贯穿契约、改动约定(主入口)。
- **`tasks/progress.md`** — 重构总进度看板 + 快速恢复;`tasks/P0–P6.md` 各阶段细化。
- `doc/决策记录.md` — 跨阶段承重决策(G1–G9)。
- `PROGRESS.md` — 母体实现进度与契约。

## 安全提示

- 生产务必替换 `SECRETS_MASTER_KEY`(新生成的 32 字节 base64)与 `AUTH_BEARER_TOKEN`(仓库内为开发默认值)。
- 默认单工作区 Bearer 鉴权,无 RBAC。
