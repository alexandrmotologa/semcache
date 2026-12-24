"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ThresholdMetrics } from "@/lib/types";

interface SweepChartProps {
  naivePoints: ThresholdMetrics[];
  guardedPoints: ThresholdMetrics[];
}

export function SweepChart({ naivePoints, guardedPoints }: SweepChartProps) {
  const chartData = naivePoints.map((np, idx) => {
    const gp = guardedPoints[idx];
    return {
      threshold: np.threshold.toFixed(2),
      naiveHit: np.true_hit_rate_pct,
      naivePoison: np.poison_rate_pct,
      guardedHit: gp ? gp.true_hit_rate_pct : 0,
      guardedPoison: gp ? gp.poison_rate_pct : 0,
    };
  });

  return (
    <div className="panel-surface rounded-lg p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-base font-semibold text-[#E6EDF3]">
          True Hit Rate vs Poison Rate (0.80 to 0.99)
        </h2>
        <div className="flex flex-wrap items-center gap-3 text-xs text-[#9BA3AF]">
          <span className="btn-nowrap inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-[#22C55E]" aria-hidden="true" />
            Guarded Hit %
          </span>
          <span className="btn-nowrap inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-[#38BDF8]" aria-hidden="true" />
            Naive Hit %
          </span>
          <span className="btn-nowrap inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-[#F85149]" aria-hidden="true" />
            Naive Poison %
          </span>
          <span className="btn-nowrap inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-[#E3B341]" aria-hidden="true" />
            Guarded Poison %
          </span>
        </div>
      </div>

      <div className="h-[300px] w-full min-w-0">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={chartData}
            margin={{ top: 10, right: 16, left: -8, bottom: 4 }}
          >
            <CartesianGrid stroke="#21262D" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="threshold"
              stroke="#7D8590"
              tick={{ fill: "#9BA3AF", fontSize: 11, fontFamily: "var(--font-jetbrains-mono)" }}
              tickLine={false}
              axisLine={{ stroke: "#30363D" }}
            />
            <YAxis
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
              stroke="#7D8590"
              tick={{ fill: "#9BA3AF", fontSize: 11, fontFamily: "var(--font-jetbrains-mono)" }}
              tickLine={false}
              axisLine={false}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: "#0D1117",
                border: "1px solid #30363D",
                borderRadius: "6px",
                fontSize: "12px",
                fontFamily: "var(--font-jetbrains-mono)",
                color: "#E6EDF3",
              }}
              formatter={(value: number, name: string) => {
                const labels: Record<string, string> = {
                  guardedHit: "Guarded True Hit",
                  naiveHit: "Naive True Hit",
                  naivePoison: "Naive Poison Rate",
                  guardedPoison: "Guarded Poison Rate",
                };
                return [`${value.toFixed(1)}%`, labels[name] || name];
              }}
            />
            <Line
              type="monotone"
              dataKey="guardedHit"
              stroke="#22C55E"
              strokeWidth={2.5}
              dot={{ r: 3, fill: "#22C55E" }}
              activeDot={{ r: 5 }}
            />
            <Line
              type="monotone"
              dataKey="naiveHit"
              stroke="#38BDF8"
              strokeWidth={2}
              strokeDasharray="4 3"
              dot={{ r: 2.5, fill: "#38BDF8" }}
            />
            <Line
              type="monotone"
              dataKey="naivePoison"
              stroke="#F85149"
              strokeWidth={2.5}
              dot={{ r: 3, fill: "#F85149" }}
              activeDot={{ r: 5 }}
            />
            <Line
              type="monotone"
              dataKey="guardedPoison"
              stroke="#E3B341"
              strokeWidth={2}
              dot={{ r: 2.5, fill: "#E3B341" }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
