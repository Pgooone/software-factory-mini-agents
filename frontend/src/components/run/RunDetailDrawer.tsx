"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { RunTimeline } from "./RunTimeline";
import { ReviewTrail } from "./ReviewTrail";

// AgentRun 详情抽屉（P1a 只读）：受控 Dialog，按 runId 拉详情后渲染时间线。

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

export function RunDetailDrawer({
  runId,
  onClose,
}: {
  runId: string | null;
  onClose: () => void;
}) {
  const open = !!runId;
  const { data: run, isLoading, isError } = useQuery({
    queryKey: ["agent-run", runId],
    queryFn: () => api.agentRun(runId!),
    enabled: open,
  });

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-hidden p-0">
        <div className="flex max-h-[85vh] flex-col">
          <div className="border-b border-border px-4 py-3">
            <DialogTitle className="text-base font-semibold text-text">
              AgentRun 详情
            </DialogTitle>
            <DialogDescription className="mt-0.5 text-xs text-text-muted">
              {run ? (
                <span className="flex items-center gap-2">
                  <span>{STAGE_LABEL[run.stage] ?? run.stage}</span>
                  <span>·</span>
                  <span>{run.agentRole}</span>
                  <span>·</span>
                  <span className={cn(DOT[run.status] ?? "text-text-secondary")}>
                    ● {run.status}
                  </span>
                </span>
              ) : (
                <span className="font-mono">{runId}</span>
              )}
            </DialogDescription>
          </div>

          <div className="sf-scroll flex-1 overflow-y-auto px-4 py-4">
            {isLoading ? (
              <p className="text-sm text-text-muted">加载详情…</p>
            ) : isError || !run ? (
              <p className="text-sm text-error">未找到该 AgentRun 或加载失败。</p>
            ) : (
              <div className="space-y-4">
                <RunTimeline run={run} />
                <ReviewTrail runId={run.id} />
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
