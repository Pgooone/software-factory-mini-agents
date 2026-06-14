"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { CriticReviewDto } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";

// Critic 评审轨迹（P2 只读）：某 AgentRun 的多轮评审记录。
// REST + TanStack Query 轮询（refetchInterval 2s，沿用 P1a 基线，不订阅 SSE）。
// 嵌入 RunDetailDrawer，作为时间线之后的新区块。

// 问题严重度色（对齐 Badge tone 语义）。
const SEVERITY_TONE: Record<string, "error" | "warning" | "neutral"> = {
  high: "error",
  critical: "error",
  medium: "warning",
  low: "neutral",
};

function fmtScore(score: number | null): string {
  if (score == null) return "-";
  return score.toFixed(2);
}

export function ReviewTrail({ runId }: { runId: string }) {
  const { data: reviews, isLoading } = useQuery({
    queryKey: ["run-reviews", runId],
    queryFn: () => api.runReviews(runId),
    enabled: !!runId,
    refetchInterval: 2000,
  });

  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
        Critic 评审轨迹
      </div>
      {isLoading ? (
        <p className="text-xs text-text-muted">加载评审记录…</p>
      ) : (reviews ?? []).length === 0 ? (
        <p className="text-xs text-text-muted">暂无评审记录。</p>
      ) : (
        <div className="space-y-2">
          {(reviews ?? []).map((rv) => (
            <ReviewCard key={rv.id} review={rv} />
          ))}
        </div>
      )}
    </div>
  );
}

function ReviewCard({ review }: { review: CriticReviewDto }) {
  return (
    <div className="rounded-md border border-border bg-bg-subtle px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-mono text-text-muted">第 {review.round} 轮</span>
          <span className="text-text-muted">·</span>
          <span className="text-text-secondary">评分 {fmtScore(review.score)}</span>
        </div>
        <Badge tone={review.passed ? "success" : "error"}>
          {review.passed ? "通过" : "未通过"}
        </Badge>
      </div>

      {review.issues.length > 0 && (
        <ul className="mt-2 space-y-1">
          {review.issues.map((issue, i) => (
            <li key={i} className="flex items-start gap-1.5 text-xs">
              <Badge
                tone={SEVERITY_TONE[issue.severity] ?? "neutral"}
                className={cn("shrink-0 px-1.5 py-0")}
              >
                {issue.severity}
              </Badge>
              <span className="text-text-secondary">{issue.message}</span>
            </li>
          ))}
        </ul>
      )}

      {review.suggestions.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-4">
          {review.suggestions.map((s, i) => (
            <li key={i} className="text-xs text-text-muted">
              {s}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
