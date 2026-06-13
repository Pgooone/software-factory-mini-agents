// 按 sessionId 持有多个 AgentSession（in-process 多会话宿主）。
import { randomUUID } from "node:crypto";
import { createRequire } from "node:module";
import { buildAgent, type IAgentSession } from "./agent.js";
import type { Skill } from "./skills/resourceLoader.js";

/** A 方案·内核选择：AGENT_KERNEL=core（默认，pi-agent-core）| coding（pi-coding-agent）。
 *  coding 内核为可选依赖；未安装时优雅回落 core，保证零回归与可回滚。 */
function createSession(id: string): IAgentSession {
  const kernel = (process.env.AGENT_KERNEL ?? "core").toLowerCase();
  if (kernel === "coding") {
    try {
      const require = createRequire(import.meta.url);
      // 延迟、可选加载：仅在显式启用 coding 内核且依赖就绪时引入。
      const mod = require("./kernel/codingSession.js") as {
        buildCodingAgent: (id: string) => IAgentSession;
      };
      return mod.buildCodingAgent(id);
    } catch (e) {
      // 依赖缺失/加载失败：回落 core，并记录告警（不抛出，避免影响在线服务）。
      console.warn(
        `[agentManager] AGENT_KERNEL=coding 不可用，回落 core 内核：${(e as Error).message}`,
      );
    }
  }
  return buildAgent(id);
}

export class AgentManager {
  private sessions = new Map<string, IAgentSession>();

  /** 确保会话存在，返回其 id。 */
  ensure(sessionId?: string): string {
    const id = sessionId ?? randomUUID();
    if (!this.sessions.has(id)) this.sessions.set(id, createSession(id));
    return id;
  }

  ensureSession(sessionId?: string): IAgentSession {
    return this.sessions.get(this.ensure(sessionId))!;
  }

  /** 重建会话（Phase 3.5 skill_apply 后 /reload 用）。 */
  reload(sessionId: string): void {
    this.sessions.set(sessionId, createSession(sessionId));
  }

  /** 列出某会话发现的技能（无 sessionId 时用一临时会话发现，避免新建长驻会话）。 */
  listSkills(sessionId?: string): Skill[] {
    if (sessionId && this.sessions.has(sessionId)) {
      return this.sessions.get(sessionId)!.listSkills();
    }
    return createSession("__skills_probe__").listSkills();
  }

  /** 全量刷新所有在线会话的技能（skill_apply 写盘后 __sfReload 调用）。 */
  reloadAllSkills(): void {
    for (const s of this.sessions.values()) s.reloadSkills();
  }

  async runStructure(
    text: string,
    sessionId?: string,
    promptOverride?: string,
  ): Promise<Record<string, unknown>> {
    return this.ensureSession(this.ensure(sessionId)).runStructure(text, promptOverride);
  }
  async runRequirement(
    kind: string,
    upstream: string,
    sessionId?: string,
    promptOverride?: string,
  ): Promise<string> {
    return this.ensureSession(this.ensure(sessionId)).runRequirement(
      kind,
      upstream,
      promptOverride,
    );
  }
  postMessage(id: string, content: string): void {
    this.ensureSession(id).post(content);
  }
  async runBeautify(draft: string, sessionId?: string): Promise<string> {
    return this.ensureSession(this.ensure(sessionId)).runBeautify(draft);
  }
  resolveHitl(id: string, decision: { reqId: string; decision: "allow" | "rewrite" | "deny" }): void {
    this.ensureSession(id).resolveHitl(decision);
  }
  async interrupt(id: string): Promise<void> {
    await this.ensureSession(id).interrupt();
  }
}
