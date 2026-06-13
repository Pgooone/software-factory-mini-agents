"use client";

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import type { AgentRunDto } from "@/lib/api";
import { cn } from "@/lib/utils";

// AgentRun 只读时间线（P1a）
// 顺序：输入工件 → prompt 快照 → 工具调用 → 产出工件
// 各段为空时显示降级占位（toolCalls/promptSnapshot 可能未采集，D3）。

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
        {title}
      </div>
      {children}
    </div>
  );
}

function Placeholder() {
  return (
    <p className="text-xs text-text-muted">（P1a 降级：暂未采集）</p>
  );
}

/** 工具调用节点：复用 ToolCallCard 的橙边/橙底视觉，但只读且容忍原始结构。 */
function ToolCallNode({ call }: { call: any }) {
  const [open, setOpen] = useState(false);
  const name = call?.name ?? call?.tool ?? "tool";
  const inputPreview =
    call?.input_preview ??
    (call?.input != null ? JSON.stringify(call.input) : null) ??
    (call?.arguments != null ? JSON.stringify(call.arguments) : null);

  return (
    <div className="overflow-hidden rounded-md border border-[#EA580C] bg-bg">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-2 bg-[#FFF7ED] px-2.5 py-2 dark:bg-[#2A1A0E]"
      >
        <span className="text-xs font-semibold text-[#9A3412] dark:text-[#FDBA74]">
          {name}
        </span>
        <ChevronRight
          className={cn(
            "h-3 w-3 text-[#C2410C] transition-transform dark:text-[#FB923C]",
            open && "rotate-90"
          )}
        />
      </button>
      {open && (
        <div className="px-2.5 py-2 text-[11px] leading-relaxed text-text-secondary">
          {inputPreview ? (
            <pre className="whitespace-pre-wrap break-all font-mono">{inputPreview}</pre>
          ) : (
            <span className="text-text-muted">无入参信息</span>
          )}
        </div>
      )}
    </div>
  );
}

export function RunTimeline({ run }: { run: AgentRunDto }) {
  const inputs = run.inputArtifactIds ?? [];
  const tools = run.toolCalls ?? [];

  return (
    <div className="space-y-4">
      <Section title="输入工件">
        {inputs.length === 0 ? (
          <Placeholder />
        ) : (
          <ul className="space-y-1">
            {inputs.map((id) => (
              <li
                key={id}
                className="rounded-md border border-border bg-bg-subtle px-2 py-1 font-mono text-xs text-text-secondary"
              >
                {id}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Prompt 快照">
        {run.promptSnapshot ? (
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-bg-subtle p-2 text-xs leading-relaxed text-text-secondary">
            {run.promptSnapshot}
          </pre>
        ) : (
          <Placeholder />
        )}
      </Section>

      <Section title="工具调用">
        {tools.length === 0 ? (
          <Placeholder />
        ) : (
          <div className="space-y-1.5">
            {tools.map((call, i) => (
              <ToolCallNode key={call?.id ?? i} call={call} />
            ))}
          </div>
        )}
      </Section>

      <Section title="产出工件">
        {run.outputArtifactId ? (
          <div className="rounded-md border border-border bg-bg-subtle px-2 py-1 font-mono text-xs text-text-secondary">
            {run.outputArtifactId}
          </div>
        ) : (
          <Placeholder />
        )}
      </Section>
    </div>
  );
}
