// 技能发现（DefaultResourceLoader 的最小自实现，零外部依赖）。
// 约定：每个技能一个目录，内含 SKILL.md（带 frontmatter）。
// 设计对齐 pi-coding-agent 的 DefaultResourceLoader().reload().getSkills()：
//   多发现源合并（后者覆盖前者同名），按 name 稳定排序。
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { parseFrontmatter } from "./frontmatter.js";

export interface Skill {
  name: string;
  description: string;
  /** true 时仅可显式调用，不参与模型自动调用（对齐 pi 的 disable-model-invocation）。 */
  disableModelInvocation: boolean;
  /** SKILL.md 绝对路径。 */
  path: string;
  /** 发现源根目录。 */
  source: string;
  /** SKILL.md 正文（frontmatter 之后）。 */
  body: string;
}

/** 在某个根目录下发现技能（<root>/<skillName>/SKILL.md）。健壮：任何 IO 异常都跳过。 */
export function discoverSkillsIn(root: string): Skill[] {
  const skills: Skill[] = [];
  if (!root || !existsSync(root)) return skills;
  let entries: string[];
  try {
    entries = readdirSync(root);
  } catch {
    return skills;
  }
  for (const entry of entries) {
    const dir = join(root, entry);
    let isDir = false;
    try {
      isDir = statSync(dir).isDirectory();
    } catch {
      continue;
    }
    if (!isDir) continue;
    const file = join(dir, "SKILL.md");
    if (!existsSync(file)) continue;
    let raw: string;
    try {
      raw = readFileSync(file, "utf8");
    } catch {
      continue;
    }
    const { data, body } = parseFrontmatter(raw);
    const name = typeof data.name === "string" && data.name ? data.name : entry;
    const description = typeof data.description === "string" ? data.description : "";
    const disableModelInvocation = data["disable-model-invocation"] === true;
    skills.push({ name, description, disableModelInvocation, path: file, source: root, body });
  }
  return skills;
}

/** 合并多个发现源（后者覆盖前者同名技能），返回按 name 稳定排序的技能清单。 */
export function loadSkills(roots: string[]): Skill[] {
  const byName = new Map<string, Skill>();
  for (const root of roots) {
    for (const s of discoverSkillsIn(root)) byName.set(s.name, s);
  }
  return [...byName.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** 把可自动调用的技能渲染为注入 systemPrompt 的清单文本（对齐 pi 的技能提示注入）。
 *  disableModelInvocation 或无 description 的技能不注入（不参与模型自动调用）。 */
export function renderSkillsForPrompt(skills: Skill[]): string {
  const usable = skills.filter((s) => !s.disableModelInvocation && s.description);
  if (usable.length === 0) return "";
  const lines = usable.map((s) => `- ${s.name}: ${s.description}`);
  return ["", "", "## 可用技能（Skills）", "当满足触发条件时，自动运用以下技能：", ...lines].join(
    "\n",
  );
}
