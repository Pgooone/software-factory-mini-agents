"use client";

import { useState } from "react";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { RunDetailDrawer } from "@/components/run/RunDetailDrawer";
import { TaskGraphView } from "@/components/run/TaskGraphView";
import { AutonomyPolicyPanel } from "@/components/run/AutonomyPolicyPanel";
import { BlackboardView } from "@/components/run/BlackboardView";

// AgentRun 观测台列表页（P1a 只读）
// REST + TanStack Query 轮询（不订阅 SSE，实时消费推 P6）。

const DOT: Record<string, string> = {
  succeeded: "text-success",
  failed: "text-error",
  running: "text-primary",
  pending: "text-text-muted",
  cancelled: "text-text-muted",
};

const STAGE_LABEL: Record<string, string> = {
  material: "资料",
  requirement: "需求",
};

function fmtDuration(ms?: number): string {
  if (ms == null) return "-";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export default function RunsPage() {
  const { pid } = useParams<{ pid: string }>();
  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  const { data: runs, isLoading } = useQuery({
    queryKey: ["agent-runs", pid],
    queryFn: () => api.agentRuns(pid),
    enabled: !!pid,
    refetchInterval: 2000,
  });

  return (
    <div className="space-y-6 p-4">
      {/* P1b⑬：自治度配置 + 任务图执行控制（分区罗列，不动五区栅格 layout）。 */}
      <section>
        <h2 className="mb-3 text-lg font-semibold text-text">自治度配置</h2>
        <AutonomyPolicyPanel pid={pid} />
      </section>

      <section>
        <h2 className="mb-3 text-lg font-semibold text-text">任务图</h2>
        <TaskGraphView pid={pid} />
      </section>

      <section>
      <h2 className="mb-3 text-lg font-semibold text-text">AgentRun 观测台</h2>
      {isLoading ? (
        <p className="text-sm text-text-muted">加载 AgentRun…</p>
      ) : (runs ?? []).length === 0 ? (
        <p className="text-sm text-text-muted">暂无 AgentRun 记录。</p>
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-text-muted">
            <tr>
              <th className="py-1">阶段</th>
              <th>角色</th>
              <th>状态</th>
              <th>产出工件</th>
              <th>耗时</th>
              <th>创建时间</th>
            </tr>
          </thead>
          <tbody>
            {(runs ?? []).map((r) => (
              <tr
                key={r.id}
                onClick={() => setActiveRunId(r.id)}
                className="cursor-pointer border-t border-border hover:bg-bg-subtle"
              >
                <td className="py-1.5 text-text">{STAGE_LABEL[r.stage] ?? r.stage}</td>
                <td className="text-text-secondary">{r.agentRole}</td>
                <td>
                  <span className={cn("inline-flex items-center gap-1", DOT[r.status] ?? "text-text-secondary")}>
                    ● {r.status}
                  </span>
                </td>
                <td className="font-mono text-xs text-text-secondary">
                  {r.outputArtifactId ?? "-"}
                </td>
                <td className="text-text-secondary">
                  {fmtDuration(r.timing?.durationMs)}
                </td>
                <td className="text-xs text-text-muted">
                  {r.createdAt ? new Date(r.createdAt).toLocaleString() : "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      </section>

      <section>
        <h2 className="mb-3 text-lg font-semibold text-text">黑板消息流</h2>
        <BlackboardView pid={pid} />
      </section>

      <RunDetailDrawer runId={activeRunId} onClose={() => setActiveRunId(null)} />
    </div>
  );
}
