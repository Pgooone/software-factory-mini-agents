// 极简 YAML frontmatter 解析（零依赖）。
// 仅支持 SKILL.md 所需的标量键：name / description / disable-model-invocation。
// 对齐 pi-coding-agent 的 parseFrontmatter 语义子集，避免引入 yaml 依赖。

export interface Frontmatter {
  data: Record<string, string | boolean>;
  body: string;
}

/** 解析 `---\n<head>\n---\n<body>` 结构；无 frontmatter 时 data 为空、body 为原文。 */
export function parseFrontmatter(raw: string): Frontmatter {
  const data: Record<string, string | boolean> = {};
  const text = String(raw ?? "").replace(/\r\n/g, "\n");
  const m = text.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/);
  if (!m) return { data, body: text };
  const head = m[1] ?? "";
  const body = m[2] ?? "";
  for (const line of head.split("\n")) {
    const t = line.trim();
    if (!t || t.startsWith("#")) continue;
    const idx = t.indexOf(":");
    if (idx < 0) continue;
    const key = t.slice(0, idx).trim();
    let val = t.slice(idx + 1).trim();
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1);
    }
    if (val === "true" || val === "false") data[key] = val === "true";
    else data[key] = val;
  }
  return { data, body };
}

/** 由结构化字段生成标准 SKILL.md frontmatter + 正文（skill_apply 写盘用）。 */
export function buildSkillMarkdown(input: {
  name: string;
  description: string;
  body: string;
  disableModelInvocation?: boolean;
  version?: string;
}): string {
  const lines = ["---", `name: ${input.name}`, `description: ${input.description}`];
  if (input.disableModelInvocation) lines.push("disable-model-invocation: true");
  if (input.version) lines.push(`version: ${input.version}`);
  lines.push("---", "", input.body.trim(), "");
  return lines.join("\n");
}
