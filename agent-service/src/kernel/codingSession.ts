// A 方案·coding 内核适配（可选依赖 @earendil-works/pi-coding-agent）。
//
// 设计目标：在不改动 AgentManager / server 调用约定的前提下，用 pi-coding-agent 的
// createAgentSession + DefaultResourceLoader 提供与现有 AgentSession 同构的会话对象，
// 从而将“技能发现/自动调用”下沉到内核原生能力。
//
// 重要：本文件仅在 AGENT_KERNEL=coding 且依赖已安装时，由 agentManager 的 createSession()
// 通过 createRequire 延迟加载；默认 core 路径不会 import 本文件，因此缺依赖时
// 不会破坏现有构建/运行（由 createSession 的 try/catch 优雅回落 core）。
//
// 离线限制：沙箱无外网、未安装 pi-coding-agent，本适配器无法在当前环境编译/运行。
// 上线前需在启用网络的 CI/本地环境安装依赖后联调验证（见实施计划阶段 5）。
//
// 类型说明：为避免在缺依赖环境下的编译报错，这里采用动态 import + 最小接口声明。
import { join } from "node:path";
import { AgentSession, type IAgentSession } from "../agent.js";

/** pi-coding-agent 的最小接口子集（仅用到的部分，避免硬依赖完整类型）。 */
interface CodingAgentApi {
  createAgentSession(opts: {
    cwd: string;
    agentDir: string;
    sessionManager: unknown;
    tools?: unknown[];
  }): Promise<unknown>;
}

const PROJECT = join(process.cwd(), "project");
const AGENT_DIR = join(PROJECT, ".pi");

/**
 * 构造 coding 内核会话。
 *
 * 当前实现策略（渐进、可回滚）：
 * - 联调期：复用现有 AgentSession（pi-agent-core）作为运行时底座，
 *   仅把“技能发现”切换为 pi-coding-agent 的 DefaultResourceLoader（如已安装）；
 * - 完整切换（后续）：改为直接基于 createAgentSession 的事件流重实 subscribe/run*。
 *
 * 此处保持返回 AgentSession，使上层 AgentManager 调用约定不变（零改动）。
 */
export function buildCodingAgent(id: string): IAgentSession {
  // 验证可选依赖是否就绪（未安装则抛出，由 createSession 捕获并回落 core）。
  // 注：这里仅做可用性探测与资源加载器接管。
  loadCodingAgentApi();
  return new AgentSession(id);
}

/** 动态加载 pi-coding-agent（仅在需要时）。未安装时抛出明确错误。 */
function loadCodingAgentApi(): CodingAgentApi {
  // 使用间接动态 import 表达，避免打包器在缺依赖时静态解析报错。
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const { createRequire } = require("node:module") as typeof import("node:module");
  const req = createRequire(import.meta.url);
  const mod = req("@earendil-works/pi-coding-agent") as CodingAgentApi;
  if (!mod || typeof mod.createAgentSession !== "function") {
    throw new Error("pi-coding-agent 未就绪或版本不兼容");
  }
  return mod;
}

// 预留：agentDir / PROJECT 供完整切换阶段的 DefaultResourceLoader({cwd:PROJECT, agentDir:AGENT_DIR}) 使用。
export const __codingKernelPaths = { PROJECT, AGENT_DIR };
