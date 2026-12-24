"use client";

import type { WaterfallStage } from "@/lib/types";

interface WaterfallBarProps {
  title: string;
  stages: WaterfallStage[];
  baselineMs: number;
  measuredMs: number;
  modeledMs: number;
  totalMs: number;
}

const STAGE_COLOR: Record<WaterfallStage["stage"], string> = {
  exact: "#22C55E",
  embed: "#38BDF8",
  vector: "#2DD4BF",
  guard: "#E3B341",
  rewrite: "#94A3B8",
  rerank: "#60A5FA",
  ttft: "#F97316",
  tpot: "#A78BFA",
};

function formatMs(ms: number): string {
  if (ms === 0) return "0 ms";
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 100) return `${ms.toFixed(1)} ms`;
  return `${Math.round(ms)} ms`;
}

export function WaterfallBar({
  title,
  stages,
  baselineMs,
  measuredMs,
  modeledMs,
  totalMs,
}: WaterfallBarProps) {
  const scaleMax = Math.max(baselineMs, totalMs, 100);
  const activeStages = stages.filter((s) => s.duration_ms > 0);
  const barWidthPct = (ms: number) => Math.max(1.2, (ms / scaleMax) * 100);

  return (
    <div className="panel-surface rounded-lg p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-display text-sm font-semibold text-[#E6EDF3]">
          {title}
        </h3>
        <div className="font-mono-num flex flex-wrap items-center gap-3 text-xs text-[#9BA3AF]">
          <span>Measured {formatMs(measuredMs)}</span>
          <span>Modeled {formatMs(modeledMs)}</span>
          <span className="font-semibold text-[#E6EDF3]">
            Total {formatMs(totalMs)}
          </span>
        </div>
      </div>

      {/* Horizontal proportional stacked bar */}
      <div
        role="img"
        aria-label={`${title}: total ${formatMs(totalMs)} out of ${formatMs(scaleMax)} baseline`}
        className="flex h-7 w-full overflow-hidden rounded border border-[#30363D] bg-[#0D1117]"
      >
        {activeStages.length === 0 ? (
          <div className="flex h-full items-center px-2 text-xs text-[#9BA3AF]">
            Zero stage duration recorded
          </div>
        ) : (
          activeStages.map((stage) => (
            <div
              key={`${stage.stage}-${stage.label}`}
              title={`${stage.label}: ${formatMs(stage.duration_ms)} (${stage.source})`}
              style={{
                width: `${barWidthPct(stage.duration_ms)}%`,
                backgroundColor:
                  stage.status === "blocked"
                    ? "#F85149"
                    : STAGE_COLOR[stage.stage] || "#38BDF8",
              }}
              className="h-full border-r border-[#0D1117]/60 last:border-r-0 transition-all duration-200"
            />
          ))
        )}
      </div>

      <div className="mt-1 flex justify-between font-mono-num text-[11px] text-[#7D8590]">
        <span>0 ms</span>
        <span>Baseline {formatMs(scaleMax)}</span>
      </div>

      {/* Stage breakdown list */}
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[460px] text-left text-xs">
          <thead>
            <tr className="border-b border-[#21262D] text-[#9BA3AF]">
              <th className="py-1.5 pr-3 font-medium">Stage</th>
              <th className="py-1.5 pr-3 font-medium">Source</th>
              <th className="py-1.5 pr-3 font-medium">Status</th>
              <th className="py-1.5 text-right font-medium">Duration</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#21262D]">
            {stages.map((stage) => {
              const color =
                stage.status === "blocked"
                  ? "#F85149"
                  : STAGE_COLOR[stage.stage] || "#38BDF8";
              return (
                <tr key={`${stage.stage}-${stage.label}`}>
                  <td className="py-1.5 pr-3 text-[#E6EDF3]">
                    <span className="inline-flex items-center gap-2">
                      <span
                        aria-hidden="true"
                        className="h-2.5 w-2.5 shrink-0 rounded-sm"
                        style={{
                          backgroundColor:
                            stage.status === "skipped" ? "#30363D" : color,
                        }}
                      />
                      <span>{stage.label}</span>
                    </span>
                  </td>
                  <td className="py-1.5 pr-3">
                    <span className="btn-nowrap inline-block rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5 font-mono-num text-[10px] uppercase text-[#9BA3AF]">
                      {stage.source}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 font-mono-num text-[11px] uppercase text-[#9BA3AF]">
                    <span
                      className={
                        stage.status === "hit"
                          ? "text-[#22C55E]"
                          : stage.status === "blocked"
                            ? "text-[#F85149]"
                            : stage.status === "miss"
                              ? "text-[#E3B341]"
                              : "text-[#9BA3AF]"
                      }
                    >
                      {stage.status}
                    </span>
                  </td>
                  <td className="py-1.5 text-right font-mono-num text-[#E6EDF3]">
                    {formatMs(stage.duration_ms)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
