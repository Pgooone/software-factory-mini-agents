// resourceLoader 技能发现单测（node:test，tsx 运行；仅用 node 内置 + 临时目录）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { loadSkills, discoverSkillsIn, renderSkillsForPrompt } from "./resourceLoader.js";

function writeSkill(root: string, dir: string, content: string): void {
  mkdirSync(join(root, dir), { recursive: true });
  writeFileSync(join(root, dir, "SKILL.md"), content, "utf8");
}

test("discovers skills with frontmatter under <root>/<name>/SKILL.md", () => {
  const root = mkdtempSync(join(tmpdir(), "skills-"));
  try {
    writeSkill(root, "alpha", "---\nname: alpha\ndescription: 第一个技能\n---\n正文A");
    writeSkill(root, "beta", "---\nname: beta\ndescription: 第二个技能\ndisable-model-invocation: true\n---\n正文B");
    const skills = loadSkills([root]);
    assert.equal(skills.length, 2);
    assert.equal(skills[0].name, "alpha");
    assert.equal(skills[1].disableModelInvocation, true);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("missing root returns empty (no throw)", () => {
  assert.deepEqual(discoverSkillsIn(join(tmpdir(), "does-not-exist-xyz")), []);
});

test("later source overrides same-named skill", () => {
  const r1 = mkdtempSync(join(tmpdir(), "s1-"));
  const r2 = mkdtempSync(join(tmpdir(), "s2-"));
  try {
    writeSkill(r1, "dup", "---\nname: dup\ndescription: old\n---\nx");
    writeSkill(r2, "dup", "---\nname: dup\ndescription: new\n---\ny");
    const skills = loadSkills([r1, r2]);
    assert.equal(skills.length, 1);
    assert.equal(skills[0].description, "new");
  } finally {
    rmSync(r1, { recursive: true, force: true });
    rmSync(r2, { recursive: true, force: true });
  }
});

test("renderSkillsForPrompt excludes disable-model-invocation and empty description", () => {
  const txt = renderSkillsForPrompt([
    { name: "a", description: "用A", disableModelInvocation: false, path: "", source: "", body: "" },
    { name: "b", description: "用B", disableModelInvocation: true, path: "", source: "", body: "" },
    { name: "c", description: "", disableModelInvocation: false, path: "", source: "", body: "" },
  ]);
  assert.match(txt, /- a: 用A/);
  assert.doesNotMatch(txt, /- b:/);
  assert.doesNotMatch(txt, /- c:/);
});

test("renderSkillsForPrompt returns empty string when nothing usable", () => {
  assert.equal(renderSkillsForPrompt([]), "");
});
