// frontmatter 解析单测（node:test，tsx 运行；零外部依赖）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseFrontmatter, buildSkillMarkdown } from "./frontmatter.js";

test("parses name/description/disable-model-invocation", () => {
  const raw = [
    "---",
    "name: rtm-audit",
    'description: "校验 RTM 覆盖率并补全上溯"',
    "disable-model-invocation: true",
    "---",
    "正文第一行",
    "正文第二行",
  ].join("\n");
  const { data, body } = parseFrontmatter(raw);
  assert.equal(data.name, "rtm-audit");
  assert.equal(data.description, "校验 RTM 覆盖率并补全上溯");
  assert.equal(data["disable-model-invocation"], true);
  assert.match(body, /正文第一行/);
});

test("no frontmatter -> empty data, body is original", () => {
  const { data, body } = parseFrontmatter("# 纯正文\n内容");
  assert.deepEqual(data, {});
  assert.match(body, /纯正文/);
});

test("handles CRLF and quoted/unquoted values", () => {
  const raw = "---\r\nname: a\r\ndescription: b c\r\n---\r\nbody";
  const { data } = parseFrontmatter(raw);
  assert.equal(data.name, "a");
  assert.equal(data.description, "b c");
});

test("buildSkillMarkdown round-trips through parseFrontmatter", () => {
  const md = buildSkillMarkdown({
    name: "demo",
    description: "演示技能",
    body: "步骤一\n步骤二",
    disableModelInvocation: true,
    version: "v1",
  });
  const { data, body } = parseFrontmatter(md);
  assert.equal(data.name, "demo");
  assert.equal(data.description, "演示技能");
  assert.equal(data["disable-model-invocation"], true);
  assert.equal(data.version, "v1");
  assert.match(body, /步骤一/);
});
