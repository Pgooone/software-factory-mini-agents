// 子步骤⑨ · coding 内核真实「出字」冒烟（G1 结构化断言）。
//
// 按 LLM_API_KEY 门控：无 key 自动 skip（保 CI 与本地零依赖跑通，不发真请求）；
// 有 key（DeepSeek 联调）才真调 createAgentSession 走真模型，验证：
//  - runRequirement('crd') 真实产出：schema 格式 + CR- 编号 + 上溯到真实上游 R-（G1 结构化断言，替代 sha256 严判）；
//  - runStructure(material) 真实产出：schema 格式（material 阶段真出字，落 {_raw}）；
//  - 流式 message.delta + 整轮 message.end 事件语义（P0.0a 边界）。
//
// 跑法（手动联调，留空 LLM_MODEL 即用内置 deepseek-v4-pro）：
//   LLM_API_KEY=<deepseek-key> \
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
    // (a) schema/格式：Markdown 分节标题 + 列表项
    assert.match(md, /^#{1,2}\s/m, "CRD 应有 #/## 分节标题（schema 格式）");
    assert.match(md, /^[-*]\s/m, "CRD 应为 Markdown 列表项");
    // (b) 编号 + 上溯链：CR- 编号 + 上溯到真实上游 R- 编号（非仅「上溯」字样）
    assert.match(md, /CR-\d+/, "CRD 应含 CR- 编号");
    assert.match(md, /上溯[：:]\s*R-\d+/, "CRD 条目应上溯到真实上游 R- 编号");
    // —— SSE 事件语义（P0.0a 边界）——
    assert.ok(events.includes("message.delta"), "应有流式 message.delta");
    assert.ok(events.includes("message.end"), "应有整轮 message.end");
    await s.interrupt();
  },
);

test(
  "coding 内核真实出字：runStructure(material) 真出字 + schema 格式（G1 结构化断言）",
  { skip: KEY ? false : "需 LLM_API_KEY（DeepSeek）联调", timeout: 120000 },
  async () => {
    const s = buildCodingAgent("smoke-structure");
    const events: string[] = [];
    s.subscribe((ev) => events.push(ev.type));
    const material =
      "# 项目资料\n本系统需支持用户上传 PDF/Word 资料，自动提取关键信息生成结构化摘要，并支持导出 Excel。预期用户为产品经理，需在 3 秒内完成解析。";
    const sys =
      "你是资料结构化分析师。把给定资料提炼为结构化摘要：用 Markdown #/## 分节，列出关键要点（功能/用户/约束/非功能）。仅输出文档正文。";
    const result = await s.runStructure(material, sys);
    // runStructure 无结构化工具回填时落到 {_raw: 文本}（与 core 一致）
    const raw = typeof result._raw === "string" ? result._raw : JSON.stringify(result);
    // —— G1 结构化断言：material 阶段真出字 + schema 格式 ——
    assert.ok(raw.trim().length > 0, "structure 应真实出字（非空）");
    assert.match(raw, /^#{1,2}\s/m, "structure 应有 #/## 分节标题（schema 格式）");
    assert.match(raw, /^[-*]\s/m, "structure 应为 Markdown 列表项");
    // —— SSE 事件语义（P0.0a 边界）——
    assert.ok(events.includes("message.delta"), "应有流式 message.delta");
    assert.ok(events.includes("message.end"), "应有整轮 message.end");
    await s.interrupt();
  },
);
