"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { TaskGraphNodeDto } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { findStage } from "@/lib/stages";

// TaskGraph 任务图可视化（P1b⑬）
// REST + TanStack Query 轮询（refetchInterval 2s，沿用 P1a，不订阅 SSE）。
// 线性+单层并行最小可视化：按后端 node_key 顺序竖排节点卡片。
// 写操作以 TaskGraphNode 为单元：paused→续跑 / pending|running→暂停 / succeeded|failed→重跑。

// 节点状态色（对齐 P1a runs/page.tsx DOT 语义，补 paused=warning）。
const STATUS_DOT: Record<string, string> = {
  succeeded: "text-success",
  failed: "text-error",
  running: "text-primary",
  paused: "text-warning",
  pending: "text-text-muted",
  cancelled: "text-text-muted",
};

export function TaskGraphView({ pid }: { pid: string }) {
  const qc = useQueryClient();
  const { data: graph, isLoading } = useQuery({
    queryKey: ["task-graph", pid],
    queryFn: () => api.taskGraph(pid),
    enabled: !!pid,
    refetchInterval: 2000,
  });

  // 任一写操作成功后失效图查询，触发立即重拉刷新。
  const onMut = () => qc.invalidateQueries({ queryKey: ["task-graph", pid] });
  const pause = useMutation({
    mutationFn: (nodeId: string) => api.pauseNode(pid, nodeId),
    onSuccess: onMut,
  });
  const resume = useMutation({
    mutationFn: (nodeId: string) => api.resumeNode(pid, nodeId),
    onSuccess: onMut,
  });
  const rerun = useMutation({
    mutationFn: (v: { nodeId: string; inputSnapshot?: any }) =>
      api.rerunNode(pid, v.nodeId, v.inputSnapshot),
    onSuccess: onMut,
  });

  const busy = pause.isPending || resume.isPending || rerun.isPending;

  if (isLoading) {
    return <p className="text-sm text-text-muted">加载任务图…</p>;
  }
  const nodes = graph?.nodes ?? [];
  if (nodes.length === 0) {
    return (
      <p className="text-sm text-text-muted">
        当前项目暂无任务图，开启 Planner 后生成。
      </p>
    );
  }

  return (
    <div className="space-y-2">
      {nodes.map((n) => (
        <NodeCard
          key={n.id}
          node={n}
          busy={busy}
          onPause={() => pause.mutate(n.id)}
          onResume={() => resume.mutate(n.id)}
          onRerun={(snap) => rerun.mutate({ nodeId: n.id, inputSnapshot: snap })}
        />
      ))}
    </div>
  );
}

function NodeCard({
  node,
  busy,
  onPause,
  onResume,
  onRerun,
}: {
  node: TaskGraphNodeDto;
  busy: boolean;
  onPause: () => void;
  onResume: () => void;
  onRerun: (inputSnapshot?: any) => void;
}) {
  // 重跑时可展开小 textarea 编辑 inputSnapshot JSON。
  const [editing, setEditing] = useState(false);
  const [snapText, setSnapText] = useState(() =>
    node.inputSnapshot != null ? JSON.stringify(node.inputSnapshot, null, 2) : ""
  );
  const [jsonError, setJsonError] = useState<string | null>(null);

  const stageLabel = findStage(node.stage)?.name ?? node.stage;
  const isTerminal = node.status === "succeeded" || node.status === "failed";
  const canPause = node.status === "pending" || node.status === "running";

  function submitRerun() {
    let snapshot: any = undefined;
    if (snapText.trim()) {
      try {
        snapshot = JSON.parse(snapText);
      } catch {
        setJsonError("inputSnapshot 不是合法 JSON");
        return;
      }
    }
    setJsonError(null);
    setEditing(false);
    onRerun(snapshot);
  }

  return (
    <div className="rounded-md border border-border bg-bg-subtle px-3 py-2">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-0.5">
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-text-muted">{node.nodeKey}</span>
            <span className="truncate text-sm font-medium text-text">{node.title}</span>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-text-secondary">{stageLabel}</span>
            <span className="text-text-muted">·</span>
            <span className="text-text-secondary">{node.agentRole}</span>
            <span className="text-text-muted">·</span>
            <span className={cn("inline-flex items-center gap-1", STATUS_DOT[node.status] ?? "text-text-secondary")}>
              ● {node.status}
            </span>
            {node.attempt > 1 && (
              <span className="text-text-muted">第 {node.attempt} 次</span>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {canPause && (
            <Button size="sm" variant="outline" disabled={busy} onClick={onPause}>
              暂停
            </Button>
          )}
          {node.status === "paused" && (
            <Button size="sm" variant="primary" disabled={busy} onClick={onResume}>
              续跑
            </Button>
          )}
          {isTerminal && (
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => setEditing((e) => !e)}
            >
              重跑
            </Button>
          )}
        </div>
      </div>

      {isTerminal && editing && (
        <div className="mt-2 space-y-1.5">
          <textarea
            value={snapText}
            onChange={(e) => setSnapText(e.target.value)}
            placeholder="（可选）编辑 inputSnapshot JSON，留空则按原输入重跑"
            rows={4}
            className="w-full rounded-md border border-border bg-bg p-2 font-mono text-xs text-text-secondary"
          />
          {jsonError && <p className="text-xs text-error">{jsonError}</p>}
          <div className="flex justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" disabled={busy} onClick={submitRerun}>
              确认重跑
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
