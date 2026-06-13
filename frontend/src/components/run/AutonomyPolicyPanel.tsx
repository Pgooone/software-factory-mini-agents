"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Segmented } from "@/components/ui/segmented";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  AUTONOMY_LEVELS,
  AUTONOMY_LABEL,
  AUTONOMY_TOOLTIP,
  type AutonomyLevel,
} from "@/lib/autonomy";

// 自治度策略面板（P1b⑬）
// 最小实现：项目级（scope=project）四档分段选择器即满足 DoD。
// 缺省档 medium（对齐后端 services/autonomy.py DEFAULT_LEVEL，无 project 行命中时回退）。
// TODO（P1b 后续/最小化范围外）：逐阶段（scope=stage）/逐 Agent（scope=agent）细粒度表单。

const DEFAULT_LEVEL: AutonomyLevel = "medium";

export function AutonomyPolicyPanel({ pid }: { pid: string }) {
  const qc = useQueryClient();
  const { data: policies, isLoading } = useQuery({
    queryKey: ["autonomy-policy", pid],
    queryFn: () => api.autonomyPolicy(pid),
    enabled: !!pid,
  });

  // 项目级当前档位：取 scope=project 行的 level，无则回退缺省 medium。
  const projectRow = (policies ?? []).find((p) => p.scope === "project");
  const current = (projectRow?.level as AutonomyLevel) ?? DEFAULT_LEVEL;

  const set = useMutation({
    mutationFn: (level: AutonomyLevel) =>
      api.setAutonomyPolicy(pid, { scope: "project", level }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["autonomy-policy", pid] }),
  });

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <span className="text-sm text-text-secondary">项目级自治度</span>
        {isLoading ? (
          <span className="text-xs text-text-muted">加载…</span>
        ) : (
          <Segmented<AutonomyLevel>
            value={current}
            onChange={(v) => set.mutate(v)}
            options={AUTONOMY_LEVELS.map((lv) => ({
              value: lv,
              label: AUTONOMY_LABEL[lv],
            }))}
          />
        )}
        {!projectRow && !isLoading && (
          <span className="text-xs text-text-muted">（默认 中）</span>
        )}
      </div>
      <Tooltip>
        <TooltipTrigger asChild>
          <p className="inline-block cursor-help text-xs text-text-muted">
            {AUTONOMY_TOOLTIP[current]}
          </p>
        </TooltipTrigger>
        <TooltipContent>
          <div className="space-y-1 text-xs">
            {AUTONOMY_LEVELS.map((lv) => (
              <div key={lv}>
                <span className="font-semibold">{AUTONOMY_LABEL[lv]}</span>：
                {AUTONOMY_TOOLTIP[lv]}
              </div>
            ))}
          </div>
        </TooltipContent>
      </Tooltip>
    </div>
  );
}
