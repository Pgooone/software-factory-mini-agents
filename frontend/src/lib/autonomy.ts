// 软件工厂缩小版 · 四档自治度定义（P1b⑬ 前端）
// 规范值（canon）与后端 services/autonomy.py + api/v1/autonomy.py 一致：
//   manual / low / medium / high；前端档位标签为中文。
// 注意：四档与 HITL 三档（lib/hitl.ts）语义不同（D4=B 并存翻译），故独立不复用。

export type AutonomyLevel = "manual" | "low" | "medium" | "high";

/** 档位循环顺序（与后端枚举顺序一致）。 */
export const AUTONOMY_LEVELS: AutonomyLevel[] = ["manual", "low", "medium", "high"];

/** 规范值 → 中文标签。 */
export const AUTONOMY_LABEL: Record<AutonomyLevel, string> = {
  manual: "全手动",
  low: "低",
  medium: "中",
  high: "高",
};

/** 档位说明（tooltip 文案，来自后端 services/autonomy.py 真值表语义）。 */
export const AUTONOMY_TOOLTIP: Record<AutonomyLevel, string> = {
  manual: "全手动：每步都要人工批准",
  low: "低：阶段内自治，仅阶段跳转 + 敏感工具需审批",
  medium: "中：护栏内自治，仅门禁不绿 + Critic 报警需介入（默认）",
  high: "高：等价 Auto，跳过一切审批",
};

/** 作用域：与后端 _SCOPES 一致（project/stage/agent）。本期前端仅用 project 级。 */
export type AutonomyScope = "project" | "stage" | "agent";
