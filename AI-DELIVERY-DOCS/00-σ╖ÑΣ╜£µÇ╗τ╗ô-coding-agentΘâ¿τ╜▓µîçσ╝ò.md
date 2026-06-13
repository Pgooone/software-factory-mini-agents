# 工作总结 · 面向 Coding Agent 的快速读取与部署指引

> 本文件随源码包一并提供。另一 coding agent 可先读本文，再读同目录下两份详细文档，即可快速理解「已做了什么、改了哪些文件、如何部署、验证到什么程度」。

## 0. 本目录包含什么

| 文件 | 内容 |
| --- | --- |
| `00-工作总结-coding-agent部署指引.md` | 本文：总览 + 部署/验证速查 |
| `01-系统化改进计划书-v1.md` | 6 项改进点（改进点1=向 pi-coding-agent 升级，含 A/B 双方案；2–6 自拟），含路线图与可追溯矩阵 |
| `02-A方案影响评估与落地实施-v1.md` | 针对「改进点1·A方案」的全维度影响清单 + 事无巨细实施计划 + 全流程核验报告 |

源码树本身**已落地改进点1·A方案的全部代码改动**（见 §3）。

## 1. 项目速览

- **software-factory-mini**：资料上传 → 解析管线 → 需求三件套(ORD/CRD/PRD) → 追溯矩阵(RTM) → 三检自检 → 阶段门定稿，全程经 SSE 六事件推送，HITL 三档(Auto/Semi/Manual)控制写入。
- **三子系统 / 端口**：
  - backend (FastAPI)  `:8001`  — `backend/app`
  - agent-service (Node20 + fastify + pi 内核)  `:9100`  — `agent-service/src`
  - frontend (Next.js 14)  `:3001`  — `frontend`
  - 编排：`docker-compose.yml` · `nginx/` · `ports.env` · `scripts/`

## 2. A 方案做了什么（一句话）

为 `agent-service` 现有 **core 内核**补齐「技能发现 / SKILL.md frontmatter / 注入系统提示词」能力，并以**可选开关 `AGENT_KERNEL=core|coding`** 适配 `@earendil-works/pi-coding-agent` 内核；后端新增 `GET /api/v1/skills` 只读代理，前端「设置」页新增「技能」标签页可视化。**纯增量、无数据库迁移、无新数据模型。**

## 3. 已落地的代码改动清单

### 新增文件（6）

- `agent-service/src/skills/frontmatter.ts` — 零依赖 YAML frontmatter 解析/序列化（`parseFrontmatter` / `buildSkillMarkdown`）
- `agent-service/src/skills/resourceLoader.ts` — 技能发现器（扫描 `<root>/<name>/SKILL.md`，多来源覆盖，`renderSkillsForPrompt`）
- `agent-service/src/skills/frontmatter.test.ts` — 单测 4 例
- `agent-service/src/skills/resourceLoader.test.ts` — 单测 5 例
- `agent-service/src/kernel/codingSession.ts` — pi-coding-agent 内核适配脚手架（动态懒加载，离线不可验证已标注）
- `backend/app/api/v1/skills.py` — `GET /api/v1/skills` 代理端点（失败降级 `degraded:true`）

### 改动文件（9）

- `agent-service/src/agent.ts` — `SKILL_ROOTS` + `skills` 字段；注入 `renderSkillsForPrompt`；`listSkills()` / `reloadSkills()`
- `agent-service/src/agentManager.ts` — `createSession(id)` 按 `AGENT_KERNEL` 选内核 + 失败优雅回退 core；`reloadAllSkills()`
- `agent-service/src/tools/skill.ts` — `skill_apply` 改写 `.pi/skills/<name>/SKILL.md`（带 frontmatter）
- `agent-service/src/server.ts` — 新增 `GET /v1/skills`；挂载 `globalThis.__sfReload` 热重载钩子
- `agent-service/package.json` — `@earendil-works/pi-coding-agent@0.78.0` 移入 `optionalDependencies`
- `agent-service/.env.example` — 新增 `AGENT_KERNEL=core` 开关
- `backend/app/api/v1/__init__.py` — 注册 `skills` 路由
- `frontend/src/lib/api.ts` — `SkillDto` 接口 + `api.skills(sessionId?)`
- `frontend/src/app/p/[pid]/settings/page.tsx` — 「技能」tab + `SkillsTab` 组件（刷新按钮 / 徽章 / degraded 警告 / 三态）

### 不涉及

- 无数据库表 / 迁移脚本（复用 `Artifact / ArtifactVersion / PendingChange / HitlDecision`）
- 无新 Zustand store（前端用 `@tanstack/react-query` `useQuery`）
- 无 Next.js 新路由文件（复用 settings tab 路由）

## 4. 新增 API 契约

| 端点 | 返回 |
| --- | --- |
| agent-service `GET /v1/skills?session_id=` | `ok({skills:[{name,description,disableModelInvocation,path,source}]})` |
| backend `GET /api/v1/skills` | `ok({skills, degraded})`（代理 + 降级） |
| frontend `api.skills(sessionId?)` | `SkillDto[]` |

- 技能写盘路径：`.pi/skills/<name>/SKILL.md`，frontmatter 字段 `name` / `description` / `disable-model-invocation` / `version`
- 热重载：`globalThis.__sfReload = () => manager.reloadAllSkills()`
- 鉴权：Bearer `dev-single-workspace-token`（沿用现有 `require_auth`）

## 5. 部署 / 运行

```bash
# 1) 依赖安装（需联网）
cd agent-service && npm install        # core 内核无需 pi-coding-agent
cd ../frontend && npm install
cd ../backend && pip install -r requirements.txt

# 2) 配置内核开关
# agent-service/.env
AGENT_KERNEL=core      # 默认；改为 coding 可启用 pi-coding-agent 内核（需安装可选依赖）

# 3) 启动（或用根目录 docker-compose / start.sh）
# backend :8001 / agent-service :9100 / frontend :3001
```

- 启用 pi-coding-agent 内核：`npm install @earendil-works/pi-coding-agent@0.78.0` 后置 `AGENT_KERNEL=coding`；加载失败会自动回退 core 并告警。
- 回滚：置 `AGENT_KERNEL=core` 重启即可，无需回退依赖。

## 6. 验证状态（如实）

**已离线真实通过：**

- 单元测试：`cd agent-service && npx tsx --test src/skills/*.test.ts src/hooks/pathGuard.test.ts` → **18/18 通过**（技能发现 9 + pathGuard 回归 9）
- Python 语法编译：`python3 -m py_compile backend/app/api/v1/skills.py backend/app/api/v1/__init__.py` → 通过

**需在联网/部署环境补跑（沙盒离线不可执行）：**

- `tsc -p tsconfig.json` 全量类型检查、`npm run build`、Next 构建（需 `node_modules`）
- backend 集成测试 `pytest tests/test_integration.py`、`smoke_e2e`
- 前后端联调、UI 自动化、压力测试
- CI 的 `agent-service` job 已含 `npm install && npm run build && npx tsx --test`，联网即可覆盖

## 7. 后续路线（详见 01 计划书）

改进点1-A（已实现） → 改进点1-B（重构对齐 pi-web，蓝绿）；改进点2 `llm.py` 拆分+真流式；改进点3 编排拆分；改进点4 安全加固；改进点5 事件总线/可观测；改进点6 前端测试+技能管理 UI。所有改进均以 feature flag 灰度（`AGENT_KERNEL` / `LLM_REFACTOR` / `ORCH_V2` / `SECURITY_ENFORCE` / `EVENT_BACKEND`）。
