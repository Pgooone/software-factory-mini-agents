"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { BlackboardMsgDto } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { findStage } from "@/lib/stages";

// 黑板消息流（P2 只读）：项目级 AgentMessage 列表（来源角色/主题/payload/时间）。
// REST + TanStack Query 轮询（refetchInterval 2s，沿用 P1a 基线，不订阅 SSE）。
// 嵌入 runs 观测台页面，作为一个新区块。

export function BlackboardView({ pid }: { pid: string }) {
  const { data: msgs, isLoading } = useQuery({
    queryKey: ["blackboard", pid],
    queryFn: () => api.blackboard(pid),
    enabled: !!pid,
    refetchInterval: 2000,
  });

  if (isLoading) {
    return <p className="text-sm text-text-muted">加载黑板消息…</p>;
  }
  if ((msgs ?? []).length === 0) {
    return <p className="text-sm text-text-muted">暂无黑板消息。</p>;
  }

  return (
    <div className="space-y-2">
      {(msgs ?? []).map((m) => (
        <MessageCard key={m.id} msg={m} />
      ))}
    </div>
  );
}

function MessageCard({ msg }: { msg: BlackboardMsgDto }) {
  const stageLabel = msg.stage ? findStage(msg.stage)?.name ?? msg.stage : null;
  // payload 紧凑预览：对象 JSON 化（容忍任意结构）。
  const payloadText = JSON.stringify(msg.payload ?? {});

  return (
    <div className="rounded-md border border-border bg-bg-subtle px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2 text-xs">
          <span className="font-medium text-text-secondary">{msg.fromRole}</span>
          <span className="text-text-muted">→</span>
          <span className="text-text-secondary">{msg.toRole ?? "广播"}</span>
          <Badge tone="primary" className="shrink-0 px-1.5 py-0">
            {msg.topic}
          </Badge>
          {stageLabel && (
            <span className="shrink-0 text-text-muted">{stageLabel}</span>
          )}
        </div>
        <span className="shrink-0 text-xs text-text-muted">
          {msg.createdAt ? new Date(msg.createdAt).toLocaleString() : "-"}
        </span>
      </div>
      <pre className="mt-1.5 max-h-32 overflow-auto whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed text-text-muted">
        {payloadText}
      </pre>
    </div>
  );
}
