// 子步骤⑨ · coding 内核真实「出字」冒烟（G1 结构化断言）。
//
// 按 LLM_API_KEY 门控：无 key 自动 skip（保 CI 与本地零依赖跑通，不发真请求）；
// 有 key（DeepSeek 联调）才真调 createAgentSession 走真模型，验证：
//  - runRequirement('crd') 真实产出含 CR- 编号 + 「上溯」标注（G1 结构化断言，替代 sha256 严判）；
//  - 流式 message.delta + 整轮 message.end 事件语义（P0.0a 边界）。
//
// 跑法（手动联调）：
//   LLM_API_KEY=<deepseek-key> LLM_MODEL=deepseek-chat \
//     node_modules/.bin/tsx --test src/kernel/coding-kernel.smoke.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildCodingAgent } from "./codingSession.js";

const KEY = process.env.LLM_API_KEY;

test(
  "coding 内核真实出字：runRequirement('crd') 产出含 CR- 编号 + 上溯（G1 结构化断言）",
  { skip: KEY ? false : "需 LLM_API_KEY（DeepSeek）联调", timeout: 120000 },
  async () => {
    const s = buildCodingAgent("smoke-crd");
    const events: string[] = [];
    s.subscribe((ev) => events.push(ev.type));
    const upstream =
      "# 原始需求 ORD\n- R-001 用户可上传资料文件\n- R-002 系统自动解析资料生成摘要\n- R-003 支持需求三件套生成";
    const sys =
      "你是客户需求分析师。基于给定 ORD（含 R-* 编号）逐条派生客户需求：每条用 Markdown 列表，" +
      "编号 CR-001 起，并以「（上溯：R-00x）」标注来源。用 #/## 分节，仅输出文档正文。";
    const md = await s.runRequirement("crd", upstream, sys);
    // —— G1 结构化断言（替代 core 的 sha256 双跑严判）——
    assert.match(md, /CR-\d+/, "CRD 应含 CR- 编号");
    assert.match(md, /上溯/, "CRD 下游条目应含「上溯」标注");
    // —— SSE 事件语义（P0.0a 边界）——
    assert.ok(events.includes("message.delta"), "应有流式 message.delta");
    assert.ok(events.includes("message.end"), "应有整轮 message.end");
    await s.interrupt();
  },
);
