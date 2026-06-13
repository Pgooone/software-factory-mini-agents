# AI 工作总结（software-factory-mini 改进 / A 方案落地）

> 本目录供其他 coding agent 快速读取并继续部署。源码已应用 A 方案全部改动。

## 一、本次完成的工作

1. **系统化改进计划书 v1**（见 `01-系统化改进计划书-v1.md`）：基于全量源码通读 + `ci.yml` 权威测试定义，给出 6 项可落地改进点。改进点 1（强制）为「向 pi-coding-agent 升级」并含 A/B 两套独立方案；改进点 2–6 为自拟（llm.py 拆分、编排拆分、安全加固、事件总线/可观测、前端体验与可测性）。
2. **新增功能影响评估与 A 方案落地实施 v1**（见 `02-影响评估与A方案落地实施-v1.md`）：对改进点 1-A 做全维度影响范围梳理 + 事无巨细实施计划 + 全流程核验报告。
3. **A 方案代码落地**：在 agent-service / backend / frontend 三层完成 6 新增 + 9 改动文件（清单见下），并通过离线可执行的核验。

## 二、A 方案改动文件清单（已应用到本源码树）

### 新增（6）
- `agent-service/src/skills/frontmatter.ts` — 零依赖 YAML frontmatter 解析/序列化（`parseFrontmatter` / `buildSkillMarkdown`）。
- `agent-service/src/skills/resourceLoader.ts` — 技能发现器（最小 `DefaultResourceLoader`），`renderSkillsForPrompt` 注入系统提示词。
- `agent-service/src/skills/frontmatter.test.ts` — 单测 4 例。
- `agent-service/src/skills/resourceLoader.test.ts` — 单测 5 例。
- `agent-service/src/kernel/codingSession.ts` — pi-coding-agent 内核适配脚手架（动态懒加载，离线不可验证已标注）。
- `backend/app/api/v1/skills.py` — `GET /api/v1/skills` 代理端点（失败降级 `degraded:true`）。

### 改动（9）
- `agent-service/src/agent.ts` — `SKILL_ROOTS` + `skills` 字段 + 提示词注入 + `listSkills()/reloadSkills()`。
- `agent-service/src/agentManager.ts` — `AGENT_KERNEL` 内核选择 + 优雅回退 + `listSkills()/reloadAllSkills()`。
- `agent-service/src/tools/skill.ts` — `skill_apply` 写 `.pi/skills/<name>/SKILL.md`（带 frontmatter）。
- `agent-service/src/server.ts` — `GET /v1/skills` + `globalThis.__sfReload` 热重载钩子。
- `agent-service/package.json` — `@earendil-works/pi-coding-agent` 移入 `optionalDependencies`。
- `agent-service/.env.example` — 新增 `AGENT_KERNEL=core` 开关。
- `backend/app/api/v1/__init__.py` — 注册 `skills` 路由。
- `frontend/src/lib/api.ts` — `SkillDto` + `api.skills(sessionId?)`。
- `frontend/src/app/p/[pid]/settings/page.tsx` — 新增「技能」标签页 + `SkillsTab` 组件。

**不涉及数据库迁移、不新增数据模型**（复用 `Artifact / ArtifactVersion / PendingChange / HitlDecision` 与 capability 双环审批）。

## 三、核验结论（离线沙盒）
- ✅ 真实通过：`npx tsx --test src/skills/*.test.ts src/hooks/pathGuard.test.ts` → **18/18**；`python3 -m py_compile backend/app/api/v1/skills.py __init__.py` → 通过；改动清单逐项落地无遗漏。
- ⛔ 网络受限（需联网或部署环境）：`tsc -p` 全量类型检查、`npm run build`、Next 构建、`pytest` 集成、前后端联调、UI 自动化、压力测试 —— 均需先安装依赖（`node_modules` 不在源码包内）。

## 四、其他 coding agent 快速部署指引
1. 解压后进入项目根目录。
2. 后端：`cd backend && pip install -r requirements.txt`，按 `.env.example` 配置，`LLM_PROVIDER=stub` 可离线起。
3. agent-service：`cd agent-service && npm install && npm run build`；可选 `AGENT_KERNEL=coding` 启用 pi-coding-agent（需安装可选依赖 `@earendil-works/pi-coding-agent@0.78.0`），默认 `core` 即可运行。
4. frontend：`cd frontend && npm install && npm run dev`（:3001）。
5. 一键：参考根目录 `start.sh` / `docker-compose.yml` / `scripts/test_all.sh`。
6. 全量测试矩阵以 `.github/workflows/ci.yml` 为准：backend-stub（poc1 + test_integration 12 项 + smoke_e2e）、agent-service（npm build + pathGuard 单测，已含新增技能单测可加入）、pi-smoke（需 DeepSeek Key）。

## 五、文档索引
- `01-系统化改进计划书-v1.md`
- `02-影响评估与A方案落地实施-v1.md`
- 本文：`00-AI-WORK-SUMMARY.md`
