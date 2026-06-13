// CodingAgentSession：基于 @earendil-works/pi-coding-agent 的 createAgentSession 真实现，
// 实现与 core 内核 AgentSession 相同的 IAgentSession 接口（P0 主体迁移子步骤②-⑧）。
//
// 关键决策（依据 doc/P0-内核API实现指南.md 的 B1-B5 + 综合裁决）：
//  - 同步壳 + 异步 ready：createAgentSession 是 async，构造同步返回，方法先 await this.ready。
//  - 整轮边界 = await session.prompt() 返回（P0.0a）：message.end 在其后发，不在 agent_end 事件回调。
//  - 每轮禁工具：session.agent.state.tools=[] + 恢复（prompt() 不触碰 state.tools）。
//  - systemPrompt 每轮覆写：经 before_agent_start extension 返回 {systemPrompt}（内核每轮重置 _baseSystemPrompt）。
//  - 4 钩子 + 该 extension 经 DefaultResourceLoader({extensionFactories}) 注入；8 工具走 customTools；
//    noTools:'builtin' 禁内置 read/bash/edit/write 而保留自定义工具。
//  - DeepSeek key 仅内存：authStorage.setRuntimeApiKey('deepseek', key)；不再向内核传 streamFn/getApiKey。
//
// 跨包类型边界（pi-coding-agent 内嵌 pi-agent-core 与顶层 pi-agent-core 为两份声明）处用受控 cast，
// 运行期同构已由调研逐行核对（doc/P0-内核API实现指南.md）。
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import {
  createAgentSession,
  AuthStorage,
  ModelRegistry,
  SessionManager,
  DefaultResourceLoader,
  type AgentSession as PiAgentSession,
  type ToolDefinition,
  type ExtensionFactory,
} from "@earendil-works/pi-coding-agent";
import { getModel, type Model } from "@earendil-works/pi-ai";
import { getApiKey } from "../model.js";
import { allTools } from "../tools/index.js";
import { pathGuard } from "../hooks/pathGuard.js";
import { redact } from "../hooks/redact.js";
import { postAudit } from "../hooks/audit.js";
import { customCompaction } from "../hooks/compaction.js";
import { loadSkills, renderSkillsForPrompt, type Skill } from "../skills/resourceLoader.js";
import type { IAgentSession, WsEvent, Listener } from "../agent.js";

const PROJECT = join(process.cwd(), "project");
const AGENT_DIR = join(PROJECT, ".pi");
const SKILL_ROOTS = [join(PROJECT, ".pi", "skills")];

function readProject(p: string): string {
  try {
    return readFileSync(join(PROJECT, p), "utf8");
  } catch {
    return "";
  }
}

/** 命令 → prompt 模板展开（/ord /crd /prd 读 .pi/prompts/<kind>.md 拼上游输入）。复刻 agent.ts。 */
const PROMPT_KINDS = new Set(["ord", "crd", "prd", "selfcheck", "structure"]);
function expandCommand(content: string): string {
  const m = content.match(/^\/(\w+)\s*([\s\S]*)$/);
  if (!m) return content;
  const kind = m[1].toLowerCase();
  const rest = m[2] ?? "";
  if (!PROMPT_KINDS.has(kind)) return content;
  const tpl = readProject(`.pi/prompts/${kind}.md`);
  if (!tpl) return content;
  return `${tpl}\n${rest}`;
}

/** 最小格式约束（复刻 agent.ts）：附在用户自定义提示词末尾，保证后端 RTM 正则可解析。 */
const FORMAT_HINT =
  "\n\n---\n[输出格式约束]\n" +
  "需求项请用 Markdown 列表，每条带编号（CRD 用 CR-001、PRD 用 PRD-F-001/PRD-NFR-001）；" +
  "下游条目以「（上溯：<上游编号 或 资料>）」标注来源；用 #/## 分节。仅输出文档正文。";

const BEAUTIFY_PERSONA =
  "你是提示词工程师。把用户给出的草稿整理为结构清晰、表述规范的【系统提示词】，" +
  "用于指导需求文档生成 Agent。保留草稿的全部意图与约束，补全结构（角色/职责/输出格式/约束），" +
  "但不要臆造与草稿无关的新规则。只输出整理后的提示词正文，不要解释。";

/** 敏感工具：非 Auto 档需人工确认（复刻 agent.ts SENSITIVE）。 */
const SENSITIVE = new Set(["bash", "write", "edit", "delegate", "skill_propose", "skill_apply"]);

/** B5：取内置 DeepSeek 模型（自带正确 compat/thinkingLevelMap/reasoning）再按 env 覆盖 baseUrl/id。 */
function buildCodingModel(): Model<"openai-completions"> {
  const base = getModel("deepseek", "deepseek-v4-pro") as Model<"openai-completions"> | undefined;
  if (!base) {
    // 回落手写（官方域名可用；自定义 LLM_BASE_URL 下缺 compat，见 B5 注）。
    return {
      id: process.env.LLM_MODEL ?? "deepseek-v4-pro",
      name: "DeepSeek",
      api: "openai-completions",
      provider: "deepseek",
      baseUrl: process.env.LLM_BASE_URL ?? "https://api.deepseek.com",
      reasoning: false,
      input: ["text"],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      contextWindow: 65536,
      maxTokens: 8192,
    };
  }
  return { ...base, id: process.env.LLM_MODEL ?? base.id, baseUrl: process.env.LLM_BASE_URL ?? base.baseUrl };
}

export class CodingAgentSession implements IAgentSession {
  private listeners = new Set<Listener>();
  private hitl = new Map<string, (allow: boolean) => void>();
  hitlMode: "Auto" | "Semi" | "Manual" = "Semi";
  private lastText = "";
  /** 结构化结果回填（替代 lastStructured/setStructured；customTools 经闭包 ref 写、runStructure 读）。 */
  private structRef: { value: Record<string, unknown> | null } = { value: null };
  /** 本轮 systemPrompt 覆写（before_agent_start extension 读）；undefined = 用内核 base。 */
  private sysOverrideRef: { value: string | undefined } = { value: undefined };
  private defaultSystemPrompt: string;
  skills: Skill[] = [];
  private session: PiAgentSession | null = null;
  /** 异步初始化句柄：所有方法先 await 它。 */
  private ready: Promise<void>;

  constructor(public id: string) {
    this.skills = loadSkills(SKILL_ROOTS);
    this.defaultSystemPrompt =
      (readProject("SYSTEM.md") || "你是软件工厂的需求工程 Agent。") + renderSkillsForPrompt(this.skills);
    this.ready = this.init();
  }

  private async init(): Promise<void> {
    // 1) 鉴权：纯内存 + 运行期注入 DeepSeek key（不落盘/不打日志）。
    const authStorage = AuthStorage.inMemory();
    authStorage.setRuntimeApiKey("deepseek", getApiKey());
    // 2) 模型注册表：纯内存（模型按值直传，无需 models.json）。
    const modelRegistry = ModelRegistry.inMemory(authStorage);
    // 3) 资源加载器：systemPrompt 用我们计算的 base（已含技能渲染）；noSkills 关原生技能注入避免重复；
    //    extensionFactories 注入 4 钩子 + before_agent_start 提示词覆写。
    const loader = new DefaultResourceLoader({
      cwd: PROJECT,
      agentDir: AGENT_DIR,
      systemPrompt: this.defaultSystemPrompt,
      noSkills: true,
      extensionFactories: [this.makeHooksFactory()],
    } as ConstructorParameters<typeof DefaultResourceLoader>[0]);
    await loader.reload();
    // 4) 装配会话。
    const { session } = await createAgentSession({
      cwd: PROJECT,
      agentDir: AGENT_DIR,
      model: buildCodingModel(),
      authStorage,
      modelRegistry,
      resourceLoader: loader,
      sessionManager: SessionManager.inMemory(PROJECT),
      noTools: "builtin",
      customTools: allTools as unknown as ToolDefinition[],
    });
    this.session = session;
    // 5) 事件流 → WS 事件（注意 message.end 不在此发，见 P0.0a）。
    session.subscribe((ev: unknown) => this.onKernelEvent(ev));
  }

  /** 取就绪会话（未就绪即抛，由调用方 await this.ready 后再调）。 */
  private get s(): PiAgentSession {
    if (!this.session) throw new Error("coding session not ready");
    return this.session;
  }

  /** 4 钩子 + before_agent_start 提示词覆写工厂（经 resourceLoader.extensionFactories 注入）。 */
  private makeHooksFactory(): ExtensionFactory {
    const sessionId = this.id;
    const hitlMode = () => this.hitlMode;
    const requestHitl = (tool: string, input: unknown) => this.requestHitl(tool, input);
    const sysOverrideRef = this.sysOverrideRef;
    return (pi) => {
      // before_agent_start：本轮 systemPrompt 覆写（内核保证仅本轮、下轮自动复原）。
      pi.on("before_agent_start", () => {
        if (sysOverrideRef.value === undefined) return undefined;
        return { systemPrompt: sysOverrideRef.value };
      });
      // tool_call：pathGuard 阻断 + HITL await（返回 {block} 干净阻止，勿 throw）。
      pi.on("tool_call", async (event: { toolName: string; input: unknown }) => {
        const guard = pathGuard({ name: event.toolName, input: event.input });
        if (guard.block) return { block: true, reason: guard.reason };
        if (hitlMode() !== "Auto" && SENSITIVE.has(event.toolName)) {
          const allow = await requestHitl(event.toolName, redact(event.input));
          if (!allow) return { block: true, reason: "HITL denied" };
        }
        return undefined;
      });
      // tool_result：审计（只读，返回 undefined 不改结果）。
      pi.on("tool_result", async (event: { toolName: string; input: unknown }) => {
        await postAudit({ session: sessionId, tool: event.toolName, input: event.input }).catch(() => {});
        return undefined;
      });
      // context：上下文压缩（= 旧 transformContext 等价位，返回 {messages}）。
      pi.on("context", async (event: { messages: unknown }) => {
        const messages = await customCompaction(event.messages as never);
        return { messages: messages as never };
      });
    };
  }

  /** 内核事件 → WS 事件。message.delta（仅 text_delta）/ tool.call；message.end 由 prompt() 返回后发。 */
  private onKernelEvent(ev: unknown): void {
    const e = ev as { type?: string; assistantMessageEvent?: { type?: string; delta?: unknown }; toolName?: string; isError?: boolean };
    switch (e.type) {
      case "message_update": {
        const ame = e.assistantMessageEvent;
        if (ame && ame.type === "text_delta" && typeof ame.delta === "string" && ame.delta) {
          this.lastText += ame.delta;
          this.emit({ type: "message.delta", text: ame.delta });
        }
        break;
      }
      case "tool_execution_start":
        this.emit({ type: "tool.call", tool: e.toolName ?? "", status: "running" });
        break;
      case "tool_execution_end":
        this.emit({ type: "tool.call", tool: e.toolName ?? "", status: e.isError ? "error" : "ok" });
        break;
      default:
        break;
    }
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }
  private emit(ev: WsEvent): void {
    for (const l of this.listeners) l(ev);
  }

  private requestHitl(tool: string, input: unknown): Promise<boolean> {
    const reqId = randomUUID();
    this.emit({ type: "hitl.request", reqId, tool, input });
    return new Promise((res) => this.hitl.set(reqId, res));
  }
  resolveHitl(d: { reqId: string; decision: "allow" | "rewrite" | "deny" }): void {
    const r = this.hitl.get(d.reqId);
    if (r) {
      r(d.decision === "allow" || d.decision === "rewrite");
      this.hitl.delete(d.reqId);
    }
  }

  private assertNoError(): void {
    const errMsg = (this.s.state as { errorMessage?: string }).errorMessage;
    if (errMsg) throw new Error(`agent error: ${errMsg}`);
  }

  /** 临时清空工具 + 设置本轮 systemPrompt 覆写，返回恢复闭包（run 与 post 方法共用）。 */
  private beginOverride(systemPrompt: string | undefined, withFormatHint: boolean): () => void {
    const agentState = this.s.agent.state as { tools: unknown };
    const savedTools = agentState.tools;
    agentState.tools = [];
    this.sysOverrideRef.value =
      systemPrompt && systemPrompt.trim() ? systemPrompt + (withFormatHint ? FORMAT_HINT : "") : undefined;
    return () => {
      agentState.tools = savedTools;
      this.sysOverrideRef.value = undefined;
    };
  }

  async runStructure(text: string, promptOverride?: string): Promise<Record<string, unknown>> {
    await this.ready;
    this.lastText = "";
    this.structRef.value = null;
    const restore = this.beginOverride(promptOverride, false);
    try {
      await this.s.prompt(`/structure\n${text}`);
      this.emit({ type: "message.end" });
      this.assertNoError();
      if (!this.structRef.value && !this.lastText.trim()) {
        throw new Error("agent produced empty structure");
      }
      return this.structRef.value ?? { _raw: this.lastText };
    } finally {
      restore();
    }
  }

  async runRequirement(kind: string, upstream: string, promptOverride?: string): Promise<string> {
    await this.ready;
    this.lastText = "";
    const restore = this.beginOverride(promptOverride, false);
    try {
      await this.s.prompt(expandCommand(`/${kind}\n${upstream}`));
      this.emit({ type: "message.end" });
      this.assertNoError();
      if (!this.lastText.trim()) throw new Error("agent produced empty requirement");
      return this.lastText;
    } finally {
      restore();
    }
  }

  /** 普通消息（WS 路径，不等待，事件实时推）。整轮结束后发 message.end。 */
  post(content: string): void {
    void this.ready.then(() => {
      this.s.prompt(expandCommand(content)).then(
        () => this.emit({ type: "message.end" }),
        () => {},
      );
    });
  }

  postGenerate(kind: string, upstream: string, systemPrompt?: string): void {
    void this.ready.then(() => {
      const restore = this.beginOverride(systemPrompt, true);
      const text = systemPrompt && systemPrompt.trim() ? upstream : expandCommand(`/${kind}\n${upstream}`);
      this.s.prompt(text).then(
        () => {
          this.emit({ type: "message.end" });
          restore();
        },
        () => restore(),
      );
    });
  }

  postEdit(currentDoc: string, instruction: string, systemPrompt?: string): void {
    const editorPersona =
      "你是需求文档编辑器。下面给出【当前完整文档】与【修改指令】。" +
      "请只按指令修改对应条目，保持其它所有内容逐字不变，输出**完整的修改后文档**（Markdown，含未改动部分）。" +
      "不要解释、不要只输出片段。保留原有编号与「（上溯：…）」标注样式。";
    const sys =
      systemPrompt && systemPrompt.trim() ? `${editorPersona}\n\n（领域提示词）\n${systemPrompt}` : editorPersona;
    void this.ready.then(() => {
      const restore = this.beginOverride(sys, true);
      this.s.prompt(`【当前完整文档】\n${currentDoc}\n\n【修改指令】\n${instruction}`).then(
        () => {
          this.emit({ type: "message.end" });
          restore();
        },
        () => restore(),
      );
    });
  }

  postBeautify(draft: string): void {
    void this.ready.then(() => {
      const restore = this.beginOverride(BEAUTIFY_PERSONA, false);
      this.s.prompt(draft).then(
        () => {
          this.emit({ type: "message.end" });
          restore();
        },
        () => restore(),
      );
    });
  }

  async runBeautify(draft: string): Promise<string> {
    await this.ready;
    this.lastText = "";
    const restore = this.beginOverride(BEAUTIFY_PERSONA, false);
    try {
      await this.s.prompt(draft);
      this.emit({ type: "message.end" });
      this.assertNoError();
      if (!this.lastText.trim()) throw new Error("agent produced empty beautify result");
      return this.lastText;
    } finally {
      restore();
    }
  }

  setStructured(s: Record<string, unknown>): void {
    this.structRef.value = s;
  }

  listSkills(): Skill[] {
    return this.skills;
  }

  /** 技能热重载（skill_apply 写盘后）：刷新技能 + 重算 systemPrompt + 重建会话（dispose 旧的防泄漏）。 */
  reloadSkills(): void {
    this.skills = loadSkills(SKILL_ROOTS);
    this.defaultSystemPrompt =
      (readProject("SYSTEM.md") || "你是软件工厂的需求工程 Agent。") + renderSkillsForPrompt(this.skills);
    const old = this.session;
    this.session = null;
    this.ready = this.init();
    old?.dispose();
  }

  async interrupt(): Promise<void> {
    await this.ready;
    await this.s.abort();
  }
}

export function buildCodingAgent(id: string): IAgentSession {
  return new CodingAgentSession(id);
}
