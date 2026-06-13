// P0.0a 设计前置 · 「整轮结束边界」内核假设锁定 + 行为表征（node --test / tsx）。
//
// 目的：固化 P0 内核迁移所依赖的「整轮结束边界 = await session.prompt()」关键假设，
// 使未来 pi-coding-agent 升级若改动该假设时 CI 立即失败。详见 doc/P0.0a-整轮结束边界-定案.md。
//
// 本测试不伪造 pi-ai 的流式协议（避免猜 API / 假信心）；「带模型 + 阈值压缩真续写」
// 的端到端验证属 P0 集成测试，需真实/受控模型，列为后续。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Agent } from "@earendil-works/pi-agent-core";

// —— 1. API 形状锁定：迁移依赖的工厂与核心方法必须存在 ——
test("API 形状：createAgentSession 是函数", async () => {
  const mod = await import("@earendil-works/pi-coding-agent");
  assert.equal(typeof mod.createAgentSession, "function");
});

test("API 形状：核心 Agent 暴露 prompt/continue/waitForIdle/subscribe", () => {
  for (const m of ["prompt", "continue", "waitForIdle", "subscribe"]) {
    assert.equal(
      typeof (Agent.prototype as unknown as Record<string, unknown>)[m],
      "function",
      `Agent.${m} 缺失`,
    );
  }
});

// —— 2. 行为表征（真内核）：agent_end 是 per run-call，不是 per-turn ——
// 抛错的 streamFn 走失败路径：runWithLifecycle 捕获错误并 emit 恰好一个 agent_end
// （pi-agent-core/dist/agent.js handleRunFailure），prompt() 仍 resolve。
// handleRunFailure 读 state.model，故 initialState 给一个最小 model。
const fakeModel = { api: "openai-completions", provider: "fake", id: "fake-model" } as never;
const throwingStreamFn = (() => {
  throw new Error("fake stream (test)");
}) as never;

test("行为：每个 prompt() 各发一个 agent_end（故 session 的 prompt+continue* 一轮会多发）", async () => {
  const agent = new Agent({ streamFn: throwingStreamFn, initialState: { model: fakeModel } });
  const ends: unknown[] = [];
  agent.subscribe((ev) => {
    if (ev.type === "agent_end") ends.push(ev);
  });
  await agent.prompt("第一次");
  assert.equal(ends.length, 1, "单次 prompt 应恰好一个 agent_end");
  await agent.prompt("第二次");
  assert.equal(ends.length, 2, "两次 run-call 应两个 agent_end → agent_end 是 per-call");
  await agent.waitForIdle(); // 不应挂起
});

// —— 3. 源码假设锁定：awaiting session.prompt() 跨越整条续写循环 ——
// pi-coding-agent 是纯 ESM 包（exports 无 require 条件），故不用 require.resolve，
// 直接按本仓库布局从 import.meta.url 定位已安装的内核源码。
const here = dirname(fileURLToPath(import.meta.url)); // .../agent-service/src/kernel
const sessionSrc = readFileSync(
  join(here, "../../node_modules/@earendil-works/pi-coding-agent/dist/core/agent-session.js"),
  "utf8",
);

test("源码锁定：_runAgentPrompt 含 while(_handlePostAgentRun()) 续写循环", () => {
  assert.match(sessionSrc, /while \(await this\._handlePostAgentRun\(\)\)/);
});

test("源码锁定：公开 prompt() 末尾 await _runAgentPrompt（故 await prompt() 即整轮边界）", () => {
  assert.match(sessionSrc, /await this\._runAgentPrompt\(/);
});

test("源码锁定：会话层对 agent_end 包 willRetry（compaction 续写 willRetry=false，不能作 once 守卫）", () => {
  assert.match(sessionSrc, /agent_end"\s*\?\s*\{\s*\.\.\.event,\s*willRetry:/);
});
